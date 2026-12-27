"""
bioRxiv and medRxiv client for literature search.

The API at ``api.biorxiv.org`` has no keyword search. It lists the preprints
posted or revised in a date interval (30 per page, oldest first) and looks one
up by DOI. A keyword query is therefore answered by reading a bounded date
window, newest page first, and filtering title and abstract on the client. It
is a filter over recent preprints, not a search of the whole server.

References
----------
- https://api.biorxiv.org/
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import logging
import re
from typing import Any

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


class BioRxivClient(BaseLiteratureClient):
    """
    Client for bioRxiv preprints.

    Examples
    --------
    >>> client = BioRxivClient()
    >>> recent = client.search("single cell atlas", limit=10)
    >>> paper = client.get_paper("10.1101/339747")
    """

    BASE_URL = "https://api.biorxiv.org"
    SERVER = "biorxiv"
    SERVER_NAME = "bioRxiv"
    #: Length of the window that ``search`` reads when no ``date_from`` is given.
    DEFAULT_WINDOW_DAYS = 30
    #: Most requests one keyword search makes (30 records each).
    MAX_PAGES = 20

    def __init__(
        self,
        rate_limit_delay: float = 1.0,
        timeout: int = 60,
        cache_config: CacheConfig | None = None,
    ) -> None:
        super().__init__(
            base_url=self.BASE_URL,
            rate_limit_delay=rate_limit_delay,
            timeout=timeout,
            cache_config=cache_config,
        )

    def search(
        self,
        query: str,
        limit: int = 25,
        sort: str | None = None,
        **kwargs: Any,
    ) -> list[LiteratureResult]:
        """
        Filter recently posted preprints by keyword, or look up a DOI.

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
            ``date_from``, ``date_to``: window as ``YYYY-MM-DD``. ``date_to``
            defaults to today, ``date_from`` to 30 days before ``date_to``.

        Returns
        -------
        list[LiteratureResult]
            Matches among at most ``MAX_PAGES`` pages of the window, one per DOI
            (the newest version in the window). A DOI query ignores the window.

        Raises
        ------
        ValueError
            For a date that is not ``YYYY-MM-DD`` or a window that ends before
            it starts.
        APIClientError
            If a request fails.
        ParsingError
            If the response does not have the documented shape.
        """
        query = query.strip()
        if not query or limit <= 0:
            return []
        if _DOI_QUERY.fullmatch(query):
            paper = self.get_paper(query)
            return [paper] if paper else []

        words = [w.strip("\"'()[],.;:") for w in query.split()]
        patterns = [re.compile(rf"(?<!\w){re.escape(w)}", re.IGNORECASE) for w in words if w]
        if not patterns:
            return []
        return self._scan_window(patterns, limit, *self._window(kwargs))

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
        end = date.fromisoformat(date_to) if date_to else datetime.now(timezone.utc).date()
        date_from = kwargs.get("date_from")
        start = (
            date.fromisoformat(date_from)
            if date_from
            else end - timedelta(days=cls.DEFAULT_WINDOW_DAYS)
        )
        if start > end:
            raise ValueError(f"date_from {start} is after date_to {end}")
        return start, end

    def _scan_window(
        self, patterns: list[re.Pattern[str]], limit: int, start: date, end: date
    ) -> list[LiteratureResult]:
        endpoint = f"details/{self.SERVER}/{start}/{end}"
        first_page, total = self._fetch(f"{endpoint}/0/json")
        results: list[LiteratureResult] = []
        seen: set[str] = set()
        pages = 1
        # Records [0, unread) are still to be filtered; the API lists oldest first.
        unread = max(total, len(first_page))
        while unread > 0 and len(results) < limit:
            if unread <= len(first_page):
                records, unread = first_page[:unread], 0
            elif pages < self.MAX_PAGES:
                cursor = max(unread - _PAGE_SIZE, len(first_page))
                records, _ = self._fetch(f"{endpoint}/{cursor}/json")
                unread = cursor
                pages += 1
            else:
                logger.warning(
                    "%s: page cap of %d reached, %d older records between %s and %s not searched",
                    self.SERVER_NAME,
                    self.MAX_PAGES,
                    unread - len(first_page),
                    start,
                    end,
                )
                # The first page is already here, so filter it too.
                records, unread = first_page, 0

            for record in reversed(records):
                doi = str(record.get("doi", "")).lower()
                if doi in seen:
                    continue
                seen.add(doi)
                text = f"{record.get('title', '')} {record.get('abstract', '')}"
                if all(p.search(text) for p in patterns):
                    results.append(self._normalize_result(record))
        return results[:limit]

    def _fetch(self, endpoint: str) -> tuple[list[dict[str, Any]], int]:
        """One API page as ``(records, total records in the interval)``."""
        data = self._make_request(endpoint)
        if data is None:  # 404, or a body that is not JSON (kept in last_error)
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
