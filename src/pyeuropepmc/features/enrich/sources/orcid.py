"""
ORCID API client for author metadata enrichment.

ORCID (Open Researcher and Contributor ID) provides a persistent digital
identifier for researchers. This client allows looking up researcher
profiles, their works, and affiliations.

The public API requires no authentication for public records. A token with the
``/read-public`` scope is sent when ``ORCID_ACCESS_TOKEN`` is set.

References
----------
- ORCID Public API: https://pub.orcid.org/v3.0/
- ORCID API documentation: https://info.orcid.org/documentation/
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
import logging
import os
import re
from typing import Any

from pyeuropepmc.cache.cache import CacheConfig
from pyeuropepmc.core.error_codes import ErrorCodes
from pyeuropepmc.core.exceptions import ParsingError, ValidationError
from pyeuropepmc.features.enrich.base import BaseEnrichmentClient
from pyeuropepmc.features.literature.normalization import normalize_doi

logger = logging.getLogger(__name__)

__all__ = ["OrcidAuthor", "OrcidClient"]

# Normalize ORCID iD to bare format (0000-0002-1825-0097)
_ORCID_PATTERN = re.compile(r"(\d{4}-\d{4}-\d{4}-\d{3}[0-9X])")
# A whole bare iD or orcid.org URL, for validate_orcid()
_ORCID_STRICT_PATTERN = re.compile(
    r"(?:(?:https?://)?(?:www\.)?orcid\.org/)?([0-9]{4}-[0-9]{4}-[0-9]{4}-[0-9]{3}[0-9X])/?",
    re.IGNORECASE,
)


def _check_digit(digits: str) -> str:
    """ISO 7064 mod 11-2 check character for the first 15 digits of an iD."""
    total = 0
    for digit in digits:
        total = (total + int(digit)) * 2
    result = (12 - total % 11) % 11
    return "X" if result == 10 else str(result)


def _get(obj: Any, *keys: str) -> Any:
    """Follow *keys* through nested dicts; ``None`` once a level is missing.

    The v3.0 JSON writes an absent value as ``null`` (``"biography": null``,
    ``"end-date": null`` for a current position), so ``d.get(key, {})`` is not
    enough: the key exists and holds ``None``.
    """
    for key in keys:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


def _list(obj: Any, *keys: str) -> list[Any]:
    """Like :func:`_get` for a list value, with ``[]`` for anything else."""
    value = _get(obj, *keys)
    return value if isinstance(value, list) else []


@dataclass(frozen=True)
class OrcidAuthor:
    """
    A public ORCID profile, as returned by :meth:`OrcidClient.get_author`.

    Values the record leaves empty are ``None``, ``""`` or empty containers.

    Attributes
    ----------
    orcid : str
        Bare iD, e.g. ``"0000-0002-1825-0097"``.
    name, given_name, family_name : str
        ``name`` is the given and family names joined.
    credit_name : str or None
        Published name.
    biography : str or None
    other_names, keywords : list[str]
    urls : dict[str, str]
        Link name to URL.
    employments, educations : list[dict]
        Keys ``organization``, ``department``, ``role``, ``start``, ``end``.
    works : list[dict]
        Work summaries as from :meth:`OrcidClient.get_works`, repeated DOIs dropped.
    """

    orcid: str
    name: str
    given_name: str
    family_name: str
    credit_name: str | None
    biography: str | None
    other_names: list[str]
    keywords: list[str]
    urls: dict[str, str]
    employments: list[dict[str, Any]]
    educations: list[dict[str, Any]]
    works: list[dict[str, Any]]


class OrcidClient(BaseEnrichmentClient):
    """
    Client for ORCID API enrichment.

    Provides researcher profile data, publications lists, and
    affiliation information from the ORCID registry.

    The ORCID Public API (pub.orcid.org) is free and does not require
    authentication for reading public data.

    :meth:`get_author` and :meth:`iter_work_pages` raise ``ValidationError``
    for a bad iD; :meth:`get_profile`, :meth:`get_works` and :meth:`enrich`
    return ``None`` or ``[]`` instead.

    Examples
    --------
    >>> client = OrcidClient()
    >>> profile = client.enrich("0000-0002-1825-0097")
    >>> if profile:
    ...     print(f"Name: {profile.get('name')}")
    ...     print(f"Works: {len(profile.get('works', []))}")
    """

    BASE_URL = "https://pub.orcid.org/v3.0"

    def __init__(
        self,
        rate_limit_delay: float = 1.0,
        timeout: int = 15,
        cache_config: CacheConfig | None = None,
        access_token: str | None = None,
    ) -> None:
        """
        Initialize ORCID client.

        Parameters
        ----------
        rate_limit_delay : float, optional
            Delay between requests in seconds (default: 1.0).
        timeout : int, optional
            Request timeout in seconds (default: 15).
        cache_config : CacheConfig, optional
            Cache configuration.
        access_token : str, optional
            ORCID ``/read-public`` access token, sent as a bearer token.
            Defaults to the ``ORCID_ACCESS_TOKEN`` environment variable;
            without either, requests are anonymous.
        """
        super().__init__(
            base_url=self.BASE_URL,
            rate_limit_delay=rate_limit_delay,
            timeout=timeout,
            cache_config=cache_config,
        )
        # ORCID API expects application/json
        self.session.headers.update({"Accept": "application/json"})
        token = access_token or os.environ.get("ORCID_ACCESS_TOKEN")
        if token:
            self.session.headers["Authorization"] = f"Bearer {token}"

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def enrich(
        self,
        identifier: str | None = None,
        use_cache: bool = True,
        **kwargs: Any,
    ) -> dict[str, Any] | None:
        """
        Enrich metadata by ORCID iD.

        Parameters
        ----------
        identifier : str
            ORCID iD (e.g. ``"0000-0002-1825-0097"``); may also be passed as
            ``orcid=``. Accepts bare iDs, URLs, and https://orcid.org/ prefixes.
        **kwargs
            Additional parameters (unused).

        Returns
        -------
        dict or None
            Profile data with keys: name, works, affiliations, etc.
        """
        identifier = self._identifier_or_alias(identifier, kwargs, "orcid")
        if identifier is None:
            logger.warning("ORCID enrichment requires an identifier")
            return None
        orcid = self._normalize_orcid(identifier)
        if not orcid:
            logger.warning("Invalid ORCID identifier: %s", identifier)
            return None

        return self._get_profile(orcid)

    @staticmethod
    def validate_orcid(identifier: str) -> str:
        """
        Check an ORCID iD and return it in bare form.

        Parameters
        ----------
        identifier : str
            A bare iD (``"0000-0002-1825-0097"``) or an ``orcid.org`` URL.
            Surrounding whitespace and a trailing slash are ignored.

        Returns
        -------
        str
            The bare iD, with an upper-case ``X`` check character.

        Raises
        ------
        ValidationError
            If the format or the ISO 7064 mod 11-2 check digit is wrong.
        """
        match = (
            _ORCID_STRICT_PATTERN.fullmatch(identifier.strip())
            if isinstance(identifier, str)
            else None
        )
        if match:
            orcid = match.group(1).upper()
            if _check_digit(orcid.replace("-", "")[:-1]) == orcid[-1]:
                return orcid
        raise ValidationError(
            ErrorCodes.VALID002,
            message=f"Invalid ORCID iD: {identifier!r} (wrong format or check digit)",
            field_name="orcid",
            actual_value=identifier,
        )

    def get_author(self, orcid: str) -> OrcidAuthor | None:
        """
        Get a researcher's public profile as a typed record.

        Parameters
        ----------
        orcid : str
            Bare iD or ``orcid.org`` URL.

        Returns
        -------
        OrcidAuthor or None
            ``None`` if ORCID has no such record or the response is not JSON.

        Raises
        ------
        ValidationError
            If the iD is invalid; no request is made.
        ParsingError
            If the response is JSON but not an ORCID record.
        APIClientError
            On network errors, timeouts and HTTP errors other than 404.
        """
        normalized = self.validate_orcid(orcid)
        data = self._make_request(normalized)
        if data is None:
            return None
        if not isinstance(_get(data, "person"), dict):
            raise ParsingError(
                ErrorCodes.PARSE004,
                message=f"ORCID response for {normalized} has no 'person' object",
            )
        return OrcidAuthor(orcid=normalized, **self._parse_profile(data))

    def iter_work_pages(self, orcid: str, page_size: int = 20) -> Iterator[list[dict[str, Any]]]:
        """
        Iterate over a researcher's works in lists of at most *page_size*.

        The ORCID v3.0 ``/works`` endpoint has no paging parameters and returns
        every work summary at once, so this makes one request, when iteration
        starts, and splits the result.

        Parameters
        ----------
        orcid : str
            Bare iD or ``orcid.org`` URL.
        page_size : int, optional
            Maximum works per page (default: 20).

        Returns
        -------
        Iterator[list[dict]]
            Pages of works as from :meth:`get_works`. Empty if ORCID has no
            such record, the response is not JSON or there are no works.

        Raises
        ------
        ValidationError
            If the iD or *page_size* is invalid, raised by this call.
        ParsingError
            While iterating, if the response is not a works list.
        APIClientError
            While iterating, on network errors, timeouts and HTTP errors other
            than 404.
        """
        normalized = self.validate_orcid(orcid)
        if page_size < 1:
            raise ValidationError(
                ErrorCodes.VALID002,
                message="page_size must be at least 1",
                field_name="page_size",
                actual_value=page_size,
            )
        return self._iter_work_pages(normalized, page_size)

    def get_profile(self, orcid: str) -> dict[str, Any] | None:
        """
        Get full researcher profile by ORCID iD.

        Parameters
        ----------
        orcid : str
            Normalized ORCID iD (e.g. ``"0000-0002-1825-0097"``).

        Returns
        -------
        dict or None
            Researcher profile with personal details, works, and affiliations.
        """
        normalized = self._normalize_orcid(orcid)
        if not normalized:
            return None
        return self._get_profile(normalized)

    def get_works(self, orcid: str) -> list[dict[str, Any]]:
        """
        Get list of works for a researcher.

        Parameters
        ----------
        orcid : str
            Normalized ORCID iD.

        Returns
        -------
        list[dict]
            List of work summaries.
        """
        normalized = self._normalize_orcid(orcid)
        if not normalized:
            return []

        # GET /{orcid}/works
        data = self._make_request(f"{normalized}/works")
        if not data:
            return []

        return self._parse_works(data)

    # ------------------------------------------------------------------
    # Internal methods
    # ------------------------------------------------------------------

    def _iter_work_pages(self, orcid: str, page_size: int) -> Iterator[list[dict[str, Any]]]:
        data = self._make_request(f"{orcid}/works")
        if data is not None and not isinstance(_get(data, "group"), list):
            raise ParsingError(
                ErrorCodes.PARSE004,
                message=f"ORCID works response for {orcid} has no 'group' list",
            )
        # _parse_works() gives [] for None, so there are then no pages
        works = self._parse_works(data)
        for start in range(0, len(works), page_size):
            yield works[start : start + page_size]

    @staticmethod
    def _parse_works(data: dict[str, Any] | None) -> list[dict[str, Any]]:
        """Parse every work summary of a ``/works`` response."""
        works: list[dict[str, Any]] = []
        for group in _list(data, "group"):
            for summary in _list(group, "work-summary"):
                work = OrcidClient._parse_work_summary(summary)
                if work:
                    works.append(work)
        return works

    def _get_profile(self, orcid: str) -> dict[str, Any] | None:
        """Fetch and parse a full ORCID profile."""
        # GET /{orcid} (person + activities)
        data = self._make_request(orcid)
        if not data:
            return None

        return self._parse_profile(data)

    @staticmethod
    def _normalize_orcid(identifier: str) -> str | None:
        """
        Normalize ORCID iD to bare format.

        Accepts:
        - ``0000-0002-1825-0097``
        - ``https://orcid.org/0000-0002-1825-0097``
        - ``orcid.org/0000-0002-1825-0097``
        """
        match = _ORCID_PATTERN.search(identifier.strip())
        return match.group(1) if match else None

    @staticmethod
    def _parse_profile(data: dict[str, Any]) -> dict[str, Any]:
        """Parse an ORCID API v3.0 record into a clean dict."""
        profile: dict[str, Any] = {}
        person = _get(data, "person")

        # Name
        given = _get(person, "name", "given-names", "value") or ""
        family = _get(person, "name", "family-name", "value") or ""
        profile["name"] = f"{given} {family}".strip()
        profile["given_name"] = given
        profile["family_name"] = family
        profile["credit_name"] = _get(person, "name", "credit-name", "value")

        # Other names
        profile["other_names"] = [
            n["content"] for n in _list(person, "other-names", "other-name") if _get(n, "content")
        ]

        # Biography
        profile["biography"] = _get(person, "biography", "content")

        # Keywords
        profile["keywords"] = [
            k["content"] for k in _list(person, "keywords", "keyword") if _get(k, "content")
        ]

        # Researcher URLs
        profile["urls"] = {
            (_get(u, "url-name") or ""): _get(u, "url", "value")
            for u in _list(person, "researcher-urls", "researcher-url")
            if _get(u, "url", "value")
        }

        activities = _get(data, "activities-summary")
        profile["employments"] = OrcidClient._parse_affiliations(activities, "employment")
        profile["educations"] = OrcidClient._parse_affiliations(activities, "education")

        # Works summary
        profile["works"] = []
        seen_dois: set[str] = set()
        for group in _list(activities, "works", "group"):
            for summary in _list(group, "work-summary"):
                work = OrcidClient._parse_work_summary(summary)
                if work:
                    doi = work.get("doi", "")
                    if doi:
                        if doi in seen_dois:
                            continue
                        seen_dois.add(doi)
                    profile["works"].append(work)

        return profile

    @staticmethod
    def _parse_affiliations(activities: Any, kind: str) -> list[dict[str, Any]]:
        """Read the employments (*kind* ``"employment"``) or educations of a record.

        API v3.0 groups these entries::

            "employments": {"affiliation-group": [
                {"summaries": [{"employment-summary": {...}}]}
            ]}
        """
        entries: list[dict[str, Any]] = []
        for group in _list(activities, f"{kind}s", "affiliation-group"):
            for item in _list(group, "summaries"):
                summary = _get(item, f"{kind}-summary")
                if not isinstance(summary, dict):
                    continue
                entries.append(
                    {
                        "organization": _get(summary, "organization", "name"),
                        "department": summary.get("department-name"),
                        "role": summary.get("role-title"),
                        "start": _get(summary, "start-date", "year", "value") or "",
                        "end": _get(summary, "end-date", "year", "value") or "",
                    }
                )
        return entries

    @staticmethod
    def _parse_work_summary(summary: dict[str, Any]) -> dict[str, Any] | None:
        """Parse a single work summary entry."""
        title = _get(summary, "title", "title", "value")
        if not title:
            return None

        # Extract DOI from external IDs
        doi = None
        for eid in _list(summary, "external-ids", "external-id"):
            if _get(eid, "external-id-type") == "doi":
                doi = normalize_doi(_get(eid, "external-id-value") or "")
                break

        year = _get(summary, "publication-date", "year", "value")
        try:
            year_int = int(year) if year else None
        except (TypeError, ValueError):
            year_int = None

        # v3.0 wraps the journal title in a value object: {"value": "..."}
        journal_title = summary.get("journal-title")
        if isinstance(journal_title, dict):
            journal_title = journal_title.get("value")

        return {
            "title": title,
            "doi": doi or None,
            "year": year_int,
            "type": summary.get("type"),
            "journal_title": journal_title,
            "visibility": summary.get("visibility"),
            "path": summary.get("path"),
        }
