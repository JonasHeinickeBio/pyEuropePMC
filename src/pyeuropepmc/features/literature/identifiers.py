"""
Resolve a DOI, PMID, PMCID or arXiv identifier to the record behind it.

DOIs, PMIDs and PMCIDs are looked up in Europe PMC, arXiv identifiers (also in their
``10.48550/arXiv.`` DOI form) in arXiv. There is no fallback from one source to the other.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import TYPE_CHECKING, Any, Literal

from pyeuropepmc.core.error_codes import ErrorCodes
from pyeuropepmc.core.exceptions import PyEuropePMCError, SearchError
from pyeuropepmc.features.literature.normalization import normalize_doi, normalize_pmid

if TYPE_CHECKING:
    from pyeuropepmc.features.literature.search import SearchClient
    from pyeuropepmc.features.search.sources.arxiv import ArxivClient

__all__ = ["IdentifierMatch", "IdentifierResolution", "IdentifierResolver"]

IdentifierKind = Literal["doi", "pmid", "pmcid", "arxiv", "unknown"]

_ARXIV_RE = re.compile(
    r"(?:arxiv:\s*|https?://arxiv\.org/(?:abs|pdf)/|(?:doi:\s*|https?://(?:dx\.)?doi\.org/)?"
    r"10\.48550/arxiv\.)?"
    r"(\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z]{2})?/\d{7})(v\d+)?(?:\.pdf)?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class IdentifierMatch:
    """
    One record that carries the identifier.

    ``source`` is the service that answered (``"europepmc"`` or ``"arxiv"``) and
    ``source_id`` the record's id there. ``epmc_source`` is the Europe PMC source code
    (``"MED"``, ``"PMC"``, ``"PPR"``, ...), so that ``(epmc_source, source_id)`` can be
    passed to ``ArticleClient``; it is None for arXiv. The identifiers are those the
    record reports, None where it has none.
    """

    source: str
    source_id: str
    epmc_source: str | None = None
    doi: str | None = None
    pmid: str | None = None
    pmcid: str | None = None
    arxiv_id: str | None = None
    title: str | None = None


@dataclass(frozen=True)
class IdentifierResolution:
    """
    The outcome of resolving one identifier.

    ``status`` is ``"resolved"`` (one record), ``"ambiguous"`` (several records carry the
    identifier; none is picked), ``"unresolved"`` (the source has no record, or the text is
    not a supported identifier and nothing was sent) or ``"failed"`` (the source could not be
    asked, so it is unknown whether a record exists). ``error`` says why there is no record
    when the source did not simply answer with nothing.
    """

    identifier: str
    kind: IdentifierKind
    status: Literal["resolved", "ambiguous", "unresolved", "failed"]
    matches: tuple[IdentifierMatch, ...] = ()
    error: str | None = None

    @property
    def match(self) -> IdentifierMatch | None:
        """The record when the status is ``"resolved"``, otherwise None."""
        return self.matches[0] if self.status == "resolved" else None


def classify_identifier(identifier: str) -> tuple[IdentifierKind, str]:
    """
    Return the kind of ``identifier`` and its normal form (``""`` when unknown).

    Checked in this order: PMCID (``PMC`` and digits), arXiv id, PMID (bare digits are
    read as a PMID), DOI. An old-style arXiv id loses its subject class
    (``math.GT/0309136`` becomes ``math/0309136``); an arXiv version suffix is kept.
    """
    # Imported here: the fulltext package imports FullTextClient, which imports this module.
    from pyeuropepmc.features.fulltext.utils.asset_urls import normalise_pmcid

    text = identifier.strip()
    pmcid = normalise_pmcid(text)
    if pmcid:
        return "pmcid", pmcid
    arxiv = _ARXIV_RE.fullmatch(text)
    if arxiv:
        base = re.sub(r"\.[a-z]{2}(?=/)", "", arxiv.group(1).lower())
        return "arxiv", base + (arxiv.group(2) or "").lower()
    pmid = normalize_pmid(text)
    if pmid:
        return "pmid", pmid
    doi = normalize_doi(re.sub(r"^doi:\s*", "", text, flags=re.IGNORECASE))
    if doi:
        return "doi", doi
    return "unknown", ""


def _without_version(arxiv_id: str) -> str:
    return re.sub(r"v\d+$", "", arxiv_id)


class IdentifierResolver:
    """
    Resolve DOIs, PMIDs, PMCIDs and arXiv ids through one call.

    Parameters
    ----------
    search_client : SearchClient, optional
        Europe PMC client to use. Created on first need when left out.
    arxiv_client : ArxivClient, optional
        arXiv client to use. Created on first need when left out.
    rate_limit_delay : float, optional
        Delay between requests of a Europe PMC client created here (default: 1.0 s).
        An arXiv client created here keeps its own 3 s.

    Examples
    --------
    >>> with IdentifierResolver() as resolver:
    ...     result = resolver.resolve("PMC3258128")
    ...     if result.match:
    ...         print(result.match.pmid, result.match.doi)
    """

    def __init__(
        self,
        search_client: SearchClient | None = None,
        arxiv_client: ArxivClient | None = None,
        rate_limit_delay: float = 1.0,
    ) -> None:
        self._search_client = search_client
        self._arxiv_client = arxiv_client
        self._rate_limit_delay = rate_limit_delay
        self._created: list[Any] = []

    def resolve(self, identifier: str) -> IdentifierResolution:
        """
        Resolve one identifier.

        Parameters
        ----------
        identifier : str
            A DOI, PMID, PMCID or arXiv id, bare or with its usual prefix or URL.

        Returns
        -------
        IdentifierResolution
            A failed request is reported as status ``"failed"``, not raised.
        """
        kind, value = classify_identifier(identifier)
        if kind == "unknown":
            return IdentifierResolution(
                identifier, kind, "unresolved", error="not a DOI, PMID, PMCID or arXiv id"
            )
        try:
            if kind == "arxiv":
                matches = self._from_arxiv(value)
            else:
                matches = self._from_europepmc(kind, value)
        except PyEuropePMCError as e:
            return IdentifierResolution(identifier, kind, "failed", error=str(e))
        if not matches:
            return IdentifierResolution(identifier, kind, "unresolved")
        status: Literal["resolved", "ambiguous"] = "resolved" if len(matches) == 1 else "ambiguous"
        return IdentifierResolution(identifier, kind, status, matches)

    def _from_europepmc(self, kind: str, value: str) -> tuple[IdentifierMatch, ...]:
        if self._search_client is None:
            from pyeuropepmc.features.literature.search import SearchClient

            self._search_client = SearchClient(rate_limit_delay=self._rate_limit_delay)
            self._created.append(self._search_client)
        query = {
            "doi": f'DOI:"{value}"',
            "pmid": f"EXT_ID:{value} AND SRC:MED",
            "pmcid": f"PMCID:{value}",
        }[kind]
        response: Any = self._search_client.search(query, resultType="lite", format="json")
        try:
            records = response["resultList"]["result"]
        except (KeyError, TypeError) as e:
            raise SearchError(
                ErrorCodes.SEARCH003, message="Europe PMC answered without a result list"
            ) from e
        # The search is only the lookup: keep the records that really carry the identifier.
        return tuple(
            IdentifierMatch(
                source="europepmc",
                source_id=str(record.get("id", "")),
                epmc_source=record.get("source"),
                doi=normalize_doi(record.get("doi")),
                pmid=record.get("pmid"),
                pmcid=record.get("pmcid"),
                title=record.get("title"),
            )
            for record in records
            if str(record.get(kind, "")).lower() == value.lower()
        )

    def _from_arxiv(self, value: str) -> tuple[IdentifierMatch, ...]:
        if self._arxiv_client is None:
            from pyeuropepmc.features.search.sources.arxiv import ArxivClient

            self._arxiv_client = ArxivClient()
            self._created.append(self._arxiv_client)
        record = self._arxiv_client.get_paper(value)
        if record is None:
            return ()
        wanted = _without_version(value)
        # get_paper falls back to a text search for some ids, which can return another paper.
        kind, found = classify_identifier(record.source_id or "")
        if kind != "arxiv" or _without_version(found) != wanted:
            return ()
        return (
            IdentifierMatch(
                source="arxiv",
                source_id=wanted,
                doi=record.doi,
                arxiv_id=wanted,
                title=record.title,
            ),
        )

    def close(self) -> None:
        """Close the clients this resolver created; clients passed in stay open."""
        for client in self._created:
            client.close()
            if client is self._search_client:
                self._search_client = None
            else:
                self._arxiv_client = None
        self._created.clear()

    def __enter__(self) -> IdentifierResolver:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
