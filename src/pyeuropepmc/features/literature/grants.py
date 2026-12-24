"""
GrantsClient for the Europe PMC Grants (GRIST) API.

Looks up award records (funder, title, investigators, dates, amount) and the
publications that acknowledge an award.
"""

from dataclasses import dataclass, field
from typing import Any, NoReturn
from urllib.parse import quote

from pyeuropepmc.cache.cache import CacheBackend, CacheConfig
from pyeuropepmc.core.base import BaseAPIClient
from pyeuropepmc.core.error_codes import ErrorCodes
from pyeuropepmc.core.exceptions import ParsingError, ValidationError
from pyeuropepmc.features.literature.search import SearchClient

logger = BaseAPIClient.logger

__all__ = ["GrantsClient", "Grant", "Investigator", "GrantSearchResult"]

# The API has no page size parameter.
_PAGE_SIZE = 25


@dataclass
class Investigator:
    """A person named on a grant. ``institution`` and ``orcid`` may be missing."""

    family_name: str | None = None
    given_name: str | None = None
    initials: str | None = None
    title: str | None = None
    orcid: str | None = None
    institution: str | None = None


@dataclass
class Grant:
    """
    One award.

    Attributes:
        grant_id: Identifier used by the funder.
        funder: Funder name as the Grants API spells it; this is what ``agency`` filters on.
        funder_search_name: Name article search uses for ``GRANT_AGENCY``.
        title, doi: Title and grant DOI, if any.
        investigators: People named on the award.
        aliases: Other forms of the identifier (``result_type="core"`` only).
        abstract, grant_type, stream, start_date, end_date, amount, currency:
            Returned with ``result_type="core"`` only. Dates are ``YYYY-MM-DD`` strings.
    """

    grant_id: str
    funder: str | None = None
    funder_search_name: str | None = None
    title: str | None = None
    doi: str | None = None
    investigators: list[Investigator] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)
    abstract: str | None = None
    grant_type: str | None = None
    stream: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    amount: float | None = None
    currency: str | None = None


@dataclass
class GrantSearchResult:
    """
    One page of a grant search.

    ``hit_count`` counts the API's records, one per investigator and grant, so it
    can be larger than the number of distinct grants.
    """

    hit_count: int
    page: int
    grants: list[Grant]


def _as_list(value: Any) -> list[Any]:
    """The API sends a single item as an object and several as a list."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _quoted(name: str, value: str) -> str:
    """Return ``value`` as a quoted phrase; the API has no escape for a quote inside one."""
    text = value.strip()
    if not text or '"' in text:
        raise ValidationError(ErrorCodes.VALID002, field_name=name, actual_value=value)
    return f'"{text}"'


def _build_query(
    query: str | None, grant_id: str | None, agency: str | None, pi: str | None
) -> str:
    """Join the free query and the structured filters; the API ANDs space-separated terms."""
    parts = [query.strip()] if query and query.strip() else []
    for name, prefix, value in (
        ("grant_id", "gid", grant_id),
        ("agency", "ga", agency),
        ("pi", "pi", pi),
    ):
        if value is not None:
            parts.append(f"{prefix}:{_quoted(name, value)}")
    if not parts:
        raise ValidationError(ErrorCodes.VALID003, field_name="query", actual_value=query)
    return " ".join(parts)


def _malformed(reason: str) -> NoReturn:
    raise ParsingError(
        ErrorCodes.PARSE004,
        message=f"Unexpected Grants API response: {reason}",
        data_type="json",
    )


def _parse_record(record: Any) -> Grant:
    """Turn one API record (one investigator on one grant) into a Grant."""
    try:
        data = record["Grant"]
        grant_id = data["Id"]
        funder = data.get("Funder") or {}
        person = record.get("Person") or {}
        institution = record.get("Institution") or {}
        amount = data.get("Amount") or {}
        abstracts = _as_list(data.get("Abstract"))
        orcid = next(
            (a["value"] for a in _as_list(person.get("Alias")) if a.get("Source") == "ORCID"),
            None,
        )
        investigator = Investigator(
            family_name=person.get("FamilyName"),
            given_name=person.get("GivenName"),
            initials=person.get("Initials"),
            title=person.get("Title"),
            orcid=orcid,
            institution=institution.get("Name"),
        )
        return Grant(
            grant_id=str(grant_id),
            funder=funder.get("Name"),
            funder_search_name=funder.get("pubMedSearchTerm"),
            title=data.get("Title"),
            doi=data.get("Doi"),
            investigators=[investigator] if person else [],
            aliases=[str(alias) for alias in _as_list(data.get("Alias"))],
            abstract=abstracts[0].get("value") if abstracts else None,
            grant_type=data.get("Type"),
            stream=data.get("Stream"),
            start_date=data.get("StartDate"),
            end_date=data.get("EndDate"),
            amount=float(amount["value"]) if amount else None,
            currency=amount.get("Currency"),
        )
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        _malformed(f"bad record ({type(e).__name__}: {e})")


def _merge(grants: list[Grant]) -> list[Grant]:
    """Combine the per-investigator records of the same funder and grant ID."""
    merged: dict[tuple[str | None, str], Grant] = {}
    for grant in grants:
        first = merged.setdefault((grant.funder, grant.grant_id), grant)
        if first is not grant:
            first.investigators += [
                person for person in grant.investigators if person not in first.investigators
            ]
    return list(merged.values())


class GrantsClient(BaseAPIClient):
    """
    Client for the Europe PMC Grants (GRIST) API.

    The API covers awards from the Europe PMC funders, not every grant
    acknowledged in an article.

    Examples:
        >>> with GrantsClient() as client:
        ...     grant = client.get_grant("081052", agency="Wellcome Trust")
        ...     papers = client.get_publications(grant, max_results=10)
    """

    BASE_URL: str = "https://www.ebi.ac.uk/europepmc/GristAPI/rest/get/"
    DEFAULT_TIMEOUT: int = 60

    def __init__(
        self,
        rate_limit_delay: float = 1.0,
        cache_config: CacheConfig | None = None,
    ) -> None:
        """
        Initialize the GrantsClient.

        Args:
            rate_limit_delay: Delay between requests in seconds (default: 1.0)
            cache_config: Optional cache configuration. If None, caching is disabled.
        """
        super().__init__(rate_limit_delay=rate_limit_delay)
        self._cache = CacheBackend(cache_config or CacheConfig(enabled=False))

    def __enter__(self) -> "GrantsClient":
        """Enter the runtime context related to this object."""
        return self

    def close(self) -> None:
        """Close the client and release resources including cache."""
        if self._cache:
            self._cache.close()
        return super().close()

    def _fetch_page(self, query: str, result_type: str, page: int) -> tuple[int, list[Grant]]:
        """Request one page and return the record count and the unmerged records."""
        # The parameters are part of the path, not a query string.
        endpoint = (
            f"query={quote(query, safe=':/')}&format=json&resultType={result_type}&page={page}"
        )
        cache_key = self._cache._normalize_key("grants", endpoint=endpoint)
        try:
            cached = self._cache.get(cache_key)
        except Exception as e:
            logger.warning(f"Cache lookup failed: {e}. Proceeding with API request.")
            cached = None
        response = None if cached is not None else self._get(endpoint)

        try:
            payload = cached if response is None else response.json()
        except ValueError as e:
            raise ParsingError(ErrorCodes.PARSE001, data_type="json") from e
        try:
            hit_count = int(payload["HitCount"])
            records = _as_list(payload["RecordList"].get("Record"))
        except (AttributeError, KeyError, TypeError, ValueError) as e:
            _malformed(f"no HitCount or RecordList ({type(e).__name__}: {e})")
        grants = [_parse_record(record) for record in records]

        if response is not None:
            try:
                self._cache.set(cache_key, payload, tag="grants")
            except Exception as e:
                logger.warning(f"Failed to cache grants: {e}")
        return hit_count, grants

    def search(
        self,
        query: str | None = None,
        *,
        grant_id: str | None = None,
        agency: str | None = None,
        pi: str | None = None,
        page: int = 1,
        result_type: str = "lite",
    ) -> GrantSearchResult:
        """
        Return one page (25 records) of grants.

        Args:
            query: Free-text or fielded query, e.g. ``"malaria"`` or ``"title:malaria"``,
                sent as written.
            grant_id: Grant identifier (``gid``).
            agency: Exact funder name (``ga``), e.g. ``"Wellcome Trust"``.
            pi: Investigator (``pi``): a family name, optionally followed by initials.
            page: Page number, starting at 1.
            result_type: ``"lite"`` (default) or ``"core"`` (adds abstract, dates, amount).

        Returns:
            The page; ``grants`` is empty when nothing matches or ``page`` is past the end.

        Raises:
            ValidationError: If no criterion is given or an argument is invalid.
            APIClientError: If the request fails.
            ParsingError: If the response is not in the expected form.
        """
        if page < 1:
            raise ValidationError(ErrorCodes.VALID002, field_name="page", actual_value=page)
        if result_type not in ("lite", "core"):
            raise ValidationError(
                ErrorCodes.VALID002, field_name="result_type", actual_value=result_type
            )
        full_query = _build_query(query, grant_id, agency, pi)
        hit_count, grants = self._fetch_page(full_query, result_type, page)
        return GrantSearchResult(hit_count=hit_count, page=page, grants=_merge(grants))

    def search_all(
        self,
        query: str | None = None,
        *,
        grant_id: str | None = None,
        agency: str | None = None,
        pi: str | None = None,
        max_results: int | None = None,
        result_type: str = "lite",
    ) -> list[Grant]:
        """
        Page through a search and return distinct grants.

        Takes the same criteria as :meth:`search`. Broad queries match thousands
        of records, so set ``max_results`` (a number of grants) unless you want all.
        """
        if max_results is not None and max_results <= 0:
            return []
        grants: list[Grant] = []
        page = 1
        while True:
            result = self.search(
                query,
                grant_id=grant_id,
                agency=agency,
                pi=pi,
                page=page,
                result_type=result_type,
            )
            grants = _merge(grants + result.grants)
            # One grant beyond the limit means the last kept one has all its records.
            if max_results is not None and len(grants) > max_results:
                break
            if not result.grants or page * _PAGE_SIZE >= result.hit_count:
                break
            page += 1
        return grants[:max_results]

    def get_grant(self, grant_id: str, agency: str | None = None) -> Grant | None:
        """
        Get one grant by its identifier, with the ``core`` fields.

        Args:
            grant_id: Grant identifier or one of its aliases.
            agency: Exact funder name; needed when two funders use the same identifier.

        Returns:
            The grant, or None if the API has no record of it.

        Raises:
            ValidationError: If the identifier matches more than one grant.
        """
        grants = self.search_all(grant_id=grant_id, agency=agency, result_type="core")
        if len(grants) > 1:
            raise ValidationError(
                ErrorCodes.VALID003,
                context={"matches": [(g.funder, g.grant_id) for g in grants]},
                field_name="agency",
                actual_value=agency,
            )
        return grants[0] if grants else None

    def get_publications(
        self,
        grant: Grant | str,
        agency: str | None = None,
        *,
        max_results: int | None = None,
        search_client: SearchClient | None = None,
        **search_kwargs: Any,
    ) -> list[dict[str, Any]]:
        """
        Return the articles that Europe PMC links to an award.

        Runs a ``GRANT_ID`` / ``GRANT_AGENCY`` article search with
        :meth:`SearchClient.search_all`.

        Args:
            grant: A :class:`Grant` (its ID and aliases are searched) or a grant identifier.
            agency: Funder name as article search spells it. Defaults to the grant's
                ``funder_search_name``. Without one, the identifier alone is searched.
            max_results: Maximum number of articles; all if None.
            search_client: Client to search with; a temporary one is used if None.
            **search_kwargs: Passed to ``search_all`` (``resultType``, ``sort``, ...).

        Returns:
            Article records as returned by article search; empty if none are linked.
        """
        if isinstance(grant, Grant):
            ids = list(dict.fromkeys([grant.grant_id, *grant.aliases]))
            agency = agency or grant.funder_search_name or grant.funder
        else:
            ids = [grant]
        query = " OR ".join(f"GRANT_ID:{_quoted('grant', i)}" for i in ids)
        if agency is not None:
            query = f"({query}) AND GRANT_AGENCY:{_quoted('agency', agency)}"

        if search_client is not None:
            return search_client.search_all(query, max_results=max_results, **search_kwargs)
        with SearchClient(rate_limit_delay=self.rate_limit_delay) as client:
            client.DEFAULT_TIMEOUT = self.DEFAULT_TIMEOUT
            return client.search_all(query, max_results=max_results, **search_kwargs)
