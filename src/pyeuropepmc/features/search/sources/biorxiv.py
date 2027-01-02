"""
bioRxiv and medRxiv client for literature search.

The API at ``api.biorxiv.org`` has no keyword search. It lists the preprints
posted or revised in a date interval (30 per page, oldest first) and looks one
up by DOI. A keyword query is therefore answered by reading the requested date
range, newest page first, and filtering title and abstract on the client. Pass
``date_from`` and ``date_to`` to search historical intervals back to each
server's earliest date (2013-11-07 for bioRxiv, 2019-06-06 for medRxiv), and
configure ``max_pages`` (default 20; ``None`` for full-window pagination).

References
----------
- https://api.biorxiv.org/
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import logging
import re
from typing import Any, ClassVar

from pyeuropepmc.cache.cache import CacheConfig
from pyeuropepmc.core.error_codes import ErrorCodes
from pyeuropepmc.core.exceptions import ParsingError
from pyeuropepmc.features.literature.normalization import (
    normalize_author_list,
    normalize_doi,
    normalize_paper_title,
)
from pyeuropepmc.features.search.base import BaseLiteratureClient
from pyeuropepmc.models.literature import LiteratureResult

logger = logging.getLogger(__name__)

__all__ = ["BioRxivClient", "MedRxivClient"]

_PAGE_SIZE = 30
# The whole query is one DOI, bare or behind "doi:" or a resolver URL.
_DOI_QUERY = re.compile(r"\S*?(10\.\d{4,9}/\S+)")
# Prefixes of the two servers, whose landing page URLs append a version ("...v2").
_PREPRINT_PREFIXES = ("10.1101/", "10.64898/")
_VERSION_SUFFIX = re.compile(r"(?<=\d)v\d+$")
_UNSET = object()


def _validate_max_pages(max_pages: Any) -> int | None:
    if max_pages is None:
        return None
    if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 2:
        raise ValueError(f"max_pages must be an integer >= 2 or None, got {max_pages!r}")
    return max_pages


def _parse_date_bound(name: str, value: Any) -> date:
    if isinstance(value, datetime):
        raise ValueError(f"{name} must be a date or YYYY-MM-DD string, got datetime")
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value)
    raise ValueError(f"{name} must be a date or YYYY-MM-DD string, got {type(value).__name__}")


def _normalize_category(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"category must be a string or None, got {type(value).__name__}")
    normalized = value.strip().replace(" ", "_")
    return normalized or None


def _category_key(value: Any) -> str:
    """A category as the API echoes it: spaces for underscores, any case."""
    return str(value).replace("_", " ").strip().casefold()


class BioRxivClient(BaseLiteratureClient):
    """
    Client for bioRxiv preprints.

    Supports both recent windows (default last 30 days) and historical date
    intervals back to :attr:`MIN_DATE` with configurable pagination via
    ``max_pages`` (``None`` scans every page in the interval).

    Examples
    --------
    >>> client = BioRxivClient()
    >>> recent = client.search("single cell atlas", limit=10)
    >>> history = client.search(
    ...     "CRISPR",
    ...     date_from="2014-01-01",
    ...     date_to="2014-01-31",
    ...     max_pages=None,
    ... )
    >>> paper = client.get_paper("10.1101/339747")
    """

    BASE_URL = "https://api.biorxiv.org"
    SERVER = "biorxiv"
    SERVER_NAME = "bioRxiv"
    #: Earliest date with records on this server.
    MIN_DATE: ClassVar[date] = date(2013, 11, 7)
    #: Length of the window that ``search`` reads when no ``date_from`` is given.
    DEFAULT_WINDOW_DAYS = 30
    #: Default maximum requests one keyword search makes (30 records each).
    MAX_PAGES = 20

    def __init__(
        self,
        rate_limit_delay: float = 1.0,
        timeout: int = 60,
        cache_config: CacheConfig | None = None,
        max_pages: Any = _UNSET,
    ) -> None:
        super().__init__(
            base_url=self.BASE_URL,
            rate_limit_delay=rate_limit_delay,
            timeout=timeout,
            cache_config=cache_config,
        )
        self._max_pages: Any = _UNSET
        if max_pages is not _UNSET:
            self.max_pages = max_pages
        self.last_search_info: dict[str, Any] | None = None

    @property
    def max_pages(self) -> int | None:
        """Page cap of a search: the ``max_pages`` given, else ``MAX_PAGES``."""
        return self.MAX_PAGES if self._max_pages is _UNSET else self._max_pages

    @max_pages.setter
    def max_pages(self, value: int | None) -> None:
        self._max_pages = _validate_max_pages(value)

    def search(
        self,
        query: str,
        limit: int = 25,
        sort: str | None = None,
        **kwargs: Any,
    ) -> list[LiteratureResult]:
        """
        Filter preprints in a date range by keyword, or look up a DOI.

        Every word of *query* must start a word in the title or abstract,
        ignoring case. Boolean operators and phrases are not supported.

        Parameters
        ----------
        query : str
            Words to match, or a single DOI.
        limit : int, optional
            Maximum number of results (default: 25).
        sort : str, optional
            Ignored: results are always newest first.
        **kwargs
            ``date_from``, ``date_to``: inclusive window as ``YYYY-MM-DD`` or
            :class:`datetime.date`. ``date_to`` defaults to today (UTC),
            ``date_from`` to 30 days before ``date_to``. Dates earlier than
            :attr:`MIN_DATE` are clamped (or short-circuited without HTTP calls
            when ``date_to < MIN_DATE``).
            ``max_pages``: overrides ``self.max_pages`` for this call. Must be
            an integer ``>= 2`` (one discovery request at cursor ``0`` plus at
            least one newest page; single-page intervals still make only one
            request), or ``None`` to paginate through the entire interval.
            ``category``: optional provider subject category filter (spaces are
            converted to underscores).

        Returns
        -------
        list[LiteratureResult]
            Matches newest first, one per DOI (the newest version in the
            window). Coverage and pagination metadata are recorded on
            ``self.last_search_info``. A DOI query ignores the window.

        Raises
        ------
        ValueError
            For an invalid date, reversed interval, invalid ``max_pages``, or a
            ``category`` that is not a string or that the server does not know.
        APIClientError
            If a request fails.
        ParsingError
            If the response does not have the documented shape.
        """
        self.last_search_info = None
        results, info = self._search_with_info(query, limit=limit, sort=sort, **kwargs)
        self.last_search_info = info
        return results

    def _search_with_info(
        self,
        query: str,
        limit: int = 25,
        sort: str | None = None,
        **kwargs: Any,
    ) -> tuple[list[LiteratureResult], dict[str, Any] | None]:
        """Execute ``search`` and return ``(results, info)`` without shared state."""
        query = query.strip()
        if not query or limit <= 0:
            return [], None
        if _DOI_QUERY.fullmatch(query):
            paper = self.get_paper(query)
            # No window is read, so its dates and record counts stay None.
            info: dict[str, Any] = dict.fromkeys(
                (
                    "requested_date_from",
                    "requested_date_to",
                    "date_from",
                    "date_to",
                    "date_clamped",
                    "before_min_date",
                    "category",
                    "max_pages",
                    "total_records",
                    "records_scanned",
                    "unread_records",
                )
            )
            info.update(
                server=self.SERVER,
                mode="doi",
                min_date=self.MIN_DATE.isoformat(),
                pages_fetched=1,
                truncated=False,
                stop_reason="complete",
            )
            return ([paper] if paper else []), info

        raw_max_pages = kwargs.get("max_pages", _UNSET)
        max_pages = (
            self.max_pages if raw_max_pages is _UNSET else _validate_max_pages(raw_max_pages)
        )
        category = _normalize_category(kwargs.get("category"))
        requested_start, requested_end = self._window(kwargs)

        words = [w.strip("\"'()[],.;:") for w in query.split()]
        patterns = [re.compile(rf"(?<!\w){re.escape(w)}", re.IGNORECASE) for w in words if w]
        if not patterns:
            return [], None

        if requested_end < self.MIN_DATE:
            logger.info(
                "%s: requested window %s..%s ends before earliest date %s; returning no records",
                self.SERVER_NAME,
                requested_start,
                requested_end,
                self.MIN_DATE,
            )
            return [], {
                "server": self.SERVER,
                "min_date": self.MIN_DATE.isoformat(),
                "requested_date_from": requested_start.isoformat(),
                "requested_date_to": requested_end.isoformat(),
                "date_from": None,
                "date_to": None,
                "date_clamped": False,
                "before_min_date": True,
                "category": category,
                "max_pages": max_pages,
                "pages_fetched": 0,
                "total_records": 0,
                "records_scanned": 0,
                "unread_records": 0,
                "truncated": False,
                "stop_reason": "before_min_date",
            }

        effective_start = max(requested_start, self.MIN_DATE)
        date_clamped = effective_start != requested_start
        if date_clamped:
            logger.info(
                "%s: date_from %s clamped to the earliest date %s",
                self.SERVER_NAME,
                requested_start,
                self.MIN_DATE,
            )
        return self._scan_window(
            patterns,
            limit,
            requested_start,
            requested_end,
            effective_start,
            date_clamped=date_clamped,
            max_pages=max_pages,
            category=category,
        )

    def get_paper(self, identifier: str, **kwargs: Any) -> LiteratureResult | None:
        """
        Get the latest version of a preprint by its DOI.

        Returns ``None`` when this server has no preprint with that DOI. A DOI
        of the published journal article is not found.
        """
        match = _DOI_QUERY.fullmatch(identifier.strip())
        if not match:
            return None
        doi = match.group(1).lower()
        if doi.startswith(_PREPRINT_PREFIXES):
            doi = _VERSION_SUFFIX.sub("", doi)
        records, _ = self._fetch(f"details/{self.SERVER}/{doi}/na/json")
        if not records:
            return None
        return self._normalize_result(max(records, key=self._version))

    @classmethod
    def _window(cls, kwargs: dict[str, Any]) -> tuple[date, date]:
        date_to = kwargs.get("date_to")
        end = (
            _parse_date_bound("date_to", date_to)
            if date_to not in (None, "")
            else datetime.now(timezone.utc).date()
        )
        date_from = kwargs.get("date_from")
        start = (
            _parse_date_bound("date_from", date_from)
            if date_from not in (None, "")
            else end - timedelta(days=cls.DEFAULT_WINDOW_DAYS)
        )
        if start > end:
            raise ValueError(f"date_from {start} is after date_to {end}")
        return start, end

    def _scan_window(
        self,
        patterns: list[re.Pattern[str]],
        limit: int,
        requested_start: date,
        end: date,
        start: date,
        *,
        date_clamped: bool,
        max_pages: int | None,
        category: str | None,
    ) -> tuple[list[LiteratureResult], dict[str, Any]]:
        endpoint = f"details/{self.SERVER}/{start}/{end}"
        params = {"category": category} if category else None
        first_page, total = self._fetch(f"{endpoint}/0/json", params=params, allow_none=False)
        results: list[LiteratureResult] = []
        seen: set[str] = set()
        pages = 1
        records_scanned = 0
        skipped_by_cap = 0
        unexamined_in_page = 0
        truncated = False
        # Records [0, unread) are still to be filtered; the API lists oldest first.
        total_records = max(total, len(first_page))
        unread = total_records
        while unread > 0 and len(results) < limit:
            if unread <= len(first_page):
                records, unread = first_page[:unread], 0
            elif max_pages is None or pages < max_pages:
                prev_unread = unread
                cursor = max(unread - _PAGE_SIZE, len(first_page))
                records, _ = self._fetch(
                    f"{endpoint}/{cursor}/json", params=params, allow_none=False
                )
                step = prev_unread - cursor
                if len(records) > step:
                    records = records[:step]
                unread = cursor
                pages += 1
            else:
                skipped_by_cap = unread - len(first_page)
                truncated = True
                logger.warning(
                    "%s: page cap of %d reached, %d older records between %s and %s not searched",
                    self.SERVER_NAME,
                    max_pages,
                    skipped_by_cap,
                    start,
                    end,
                )
                # The first page is already here, so filter it too.
                records, unread = first_page, 0

            scanned_in_page = 0
            for record in reversed(records):
                scanned_in_page += 1
                records_scanned += 1
                raw_date = record.get("date")
                if raw_date:
                    try:
                        posted = date.fromisoformat(str(raw_date))
                    except ValueError:
                        posted = None
                    if posted is not None and not (start <= posted <= end):
                        continue
                doi = str(record.get("doi", "")).lower()
                if doi in seen:
                    continue
                seen.add(doi)
                text = f"{record.get('title', '')} {record.get('abstract', '')}"
                if all(p.search(text) for p in patterns):
                    results.append(self._normalize_result(record))
                    if len(results) >= limit:
                        break
            unexamined_in_page = len(records) - scanned_in_page

        unread_remaining = skipped_by_cap + unread + unexamined_in_page
        if truncated:
            stop_reason = "page_cap"
        elif unread_remaining > 0 and len(results) >= limit:
            stop_reason = "limit_reached"
        else:
            stop_reason = "complete"

        info: dict[str, Any] = {
            "server": self.SERVER,
            "min_date": self.MIN_DATE.isoformat(),
            "requested_date_from": requested_start.isoformat(),
            "requested_date_to": end.isoformat(),
            "date_from": start.isoformat(),
            "date_to": end.isoformat(),
            "date_clamped": date_clamped,
            "before_min_date": False,
            "category": category,
            "max_pages": max_pages,
            "pages_fetched": pages,
            "total_records": total_records,
            "records_scanned": records_scanned,
            "unread_records": unread_remaining,
            "truncated": truncated,
            "stop_reason": stop_reason,
        }
        return results[:limit], info

    def _fetch(
        self,
        endpoint: str,
        params: dict[str, Any] | None = None,
        *,
        allow_none: bool = True,
    ) -> tuple[list[dict[str, Any]], int]:
        """One API page as ``(records, total records in the interval)``."""
        data = self._make_request(endpoint, params=params)
        if data is None:  # 404, or a body that is not JSON (kept in last_error)
            if not allow_none:
                raise self._bad_response(endpoint, "failed to decode JSON or received HTTP 404")
            return [], 0
        try:
            message = data["messages"][0]
            status = message["status"]
            records = data["collection"]
            total = int(message.get("total", len(records)))
        except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
            raise self._bad_response(endpoint, f"{type(exc).__name__}: {exc}") from exc
        if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
            raise self._bad_response(endpoint, "'collection' is not a list of records")
        # The API reports its own errors with HTTP 200 and a status text.
        if status not in ("ok", "no posts found"):
            raise self._bad_response(endpoint, f"status {status!r}")
        # An unknown category is ignored: the answer then covers "all".
        wanted = (params or {}).get("category")
        echoed = message.get("category")
        if wanted and echoed is not None and _category_key(echoed) != _category_key(wanted):
            raise ValueError(
                f"unknown {self.SERVER_NAME} category {wanted!r}: the API answered for "
                f"{echoed!r}. Use a category name as the records report it."
            )
        return records, total

    def _bad_response(self, endpoint: str, reason: str) -> ParsingError:
        return ParsingError(
            ErrorCodes.PARSE004,
            message=f"Unexpected {self.SERVER_NAME} API response for {endpoint}: {reason}",
            endpoint=endpoint,
        )

    @staticmethod
    def _version(record: dict[str, Any]) -> int:
        version = str(record.get("version", ""))
        return int(version) if version.isdigit() else 0

    def _normalize_result(self, raw_result: dict[str, Any]) -> LiteratureResult:
        doi = normalize_doi(raw_result.get("doi"))
        names = str(raw_result.get("authors") or "").split(";")
        authors = [{"name": name.strip()} for name in names if name.strip()]

        posted: date | None = None
        try:
            posted = date.fromisoformat(str(raw_result.get("date", "")))
        except ValueError:
            logger.debug("%s record %s has no usable date", self.SERVER_NAME, doi)

        published = raw_result.get("published")
        return LiteratureResult(
            doi=doi,
            pmid=None,
            pmcid=None,
            title=normalize_paper_title(raw_result.get("title", "")) or None,
            authors=normalize_author_list(authors) if authors else None,
            publication_year=posted.year if posted else None,
            journal=self.SERVER_NAME,
            abstract=raw_result.get("abstract") or None,
            citation_count=None,
            source=self.SERVER,
            source_id=doi or "",
            extra_metadata={
                "preprint_server": self.SERVER_NAME,
                "date": posted.isoformat() if posted else None,
                "version": raw_result.get("version"),
                "category": raw_result.get("category"),
                "license": raw_result.get("license"),
                "published_doi": None if published == "NA" else normalize_doi(published),
            },
        )


class MedRxivClient(BioRxivClient):
    """Client for medRxiv preprints; same API and behaviour as :class:`BioRxivClient`."""

    SERVER = "medrxiv"
    SERVER_NAME = "medRxiv"
    #: Earliest date with records on medRxiv (launch date).
    MIN_DATE: ClassVar[date] = date(2019, 6, 6)
