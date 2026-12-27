"""
Crossref literature client.

Searches the works registered with Crossref through its REST API (free, no key).
This is the search source; ``features.enrich.sources.crossref`` looks up
metadata for a DOI that is already known.

API docs: https://api.crossref.org/swagger-ui/index.html
"""

from __future__ import annotations

import html
import logging
import os
import re
from typing import Any
from urllib.parse import quote

from pyeuropepmc.features.search.base import BaseLiteratureClient
from pyeuropepmc.models.literature import LiteratureResult

logger = logging.getLogger(__name__)

__all__ = ["CrossrefSearchClient"]

_SORT = {"relevance": "relevance", "date": "published", "citations": "is-referenced-by-count"}
_PAGE_SIZE = 100
_MAX_OFFSET = 10_000  # Crossref refuses a larger offset
_DOI_PREFIX = re.compile(r"^\s*(?:https?://(?:dx\.)?doi\.org/|doi:)", re.IGNORECASE)
_TAG = re.compile(r"<[^>]+>")


class CrossrefSearchClient(BaseLiteratureClient):
    """
    Client for searching the Crossref works API.

    Parameters
    ----------
    rate_limit_delay : float, optional
        Delay between requests in seconds (default: 1.0).
    timeout : int, optional
        Request timeout in seconds (default: 30).
    email : str, optional
        Contact address for Crossref's polite pool, sent in the User-Agent header.
        Falls back to the ``CROSSREF_EMAIL`` environment variable.

    Examples
    --------
    >>> client = CrossrefSearchClient(email="you@example.org")
    >>> results = client.search("long covid", limit=10, author="Smith")
    """

    BASE_URL = "https://api.crossref.org"

    def __init__(
        self,
        rate_limit_delay: float = 1.0,
        timeout: int = 30,
        email: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            base_url=self.BASE_URL,
            rate_limit_delay=rate_limit_delay,
            timeout=timeout,
            **kwargs,
        )
        email = email or os.environ.get("CROSSREF_EMAIL")
        if email:
            agent = self.session.headers["User-Agent"]
            self.session.headers["User-Agent"] = f"{agent!s} (mailto:{email})"

    def search(
        self,
        query: str,
        limit: int = 25,
        sort: str | None = None,
        doi: str | None = None,
        title: str | None = None,
        author: str | None = None,
        offset: int = 0,
        **kwargs: Any,
    ) -> list[LiteratureResult]:
        """
        Search Crossref works, requesting pages of up to 100 until ``limit`` is reached.

        Parameters
        ----------
        query : str
            Free-text query; may be empty when a filter is given.
        limit : int, optional
            Maximum number of results (default: 25).
        sort : str, optional
            ``"relevance"``, ``"date"`` or ``"citations"``, newest or largest first;
            another value is sent to Crossref as written.
        doi : str, optional
            Only the work with this DOI.
        title : str, optional
            Words from the title. Sent as ``query.bibliographic``, which also matches
            author names, journal and year.
        author : str, optional
            Words from an author's name (``query.author``).
        offset : int, optional
            Number of results to skip (default: 0, at most 10000).

        Returns
        -------
        list[LiteratureResult]
        """
        params: dict[str, Any] = {}
        if query:
            params["query"] = query
        if doi:
            params["filter"] = f"doi:{_DOI_PREFIX.sub('', doi).strip()}"
        if title:
            params["query.bibliographic"] = title
        if author:
            params["query.author"] = author
        if sort:
            params["sort"] = _SORT.get(sort, sort)
            params["order"] = "desc"

        results: list[LiteratureResult] = []
        while len(results) < limit and offset <= _MAX_OFFSET:
            rows = min(limit - len(results), _PAGE_SIZE)
            data = self._make_request("works", params={**params, "rows": rows, "offset": offset})
            if not data:
                break
            items = data.get("message", {}).get("items", [])
            results.extend(self._normalize_result(item) for item in items)
            if len(items) < rows:
                break
            offset += rows
        return results[:limit]

    def get_paper(self, identifier: str, **kwargs: Any) -> LiteratureResult | None:
        """The work with this DOI, or ``None`` if Crossref does not have it."""
        doi = _DOI_PREFIX.sub("", identifier).strip()
        if not doi:
            return None
        data = self._make_request(f"works/{quote(doi, safe='/')}")
        if not data or not data.get("message"):
            return None
        return self._normalize_result(data["message"])

    def _normalize_result(self, raw: dict[str, Any]) -> LiteratureResult:
        authors = []
        for author in raw.get("author") or []:
            family, given = author.get("family"), author.get("given")
            name = f"{family}, {given}" if family and given else family or author.get("name")
            if not name:
                continue
            entry = {"name": name}
            if author.get("ORCID"):
                entry["orcid"] = author["ORCID"].rsplit("/", 1)[-1]
            authors.append(entry)

        date_parts = (raw.get("issued") or {}).get("date-parts") or [[None]]
        year = date_parts[0][0] if date_parts[0] else None

        abstract = raw.get("abstract")
        if abstract:
            # Crossref abstracts are JATS XML
            abstract = " ".join(html.unescape(_TAG.sub(" ", abstract)).split())

        doi = raw.get("DOI")
        return LiteratureResult(
            doi=doi,
            title=next(iter(raw.get("title") or []), None),
            authors=authors or None,
            publication_year=year,
            journal=next(iter(raw.get("container-title") or []), None),
            abstract=abstract,
            citation_count=raw.get("is-referenced-by-count"),
            source="crossref",
            source_id=doi or "",
            extra_metadata={
                "type": raw.get("type"),
                "publisher": raw.get("publisher"),
                "url": raw.get("URL"),
            },
        )
