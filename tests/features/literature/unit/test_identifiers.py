"""Tests for identifier resolution. Europe PMC and arXiv answers are mocked."""

from unittest.mock import MagicMock, patch

import pytest

from pyeuropepmc import (
    ArticleClient,
    FullTextClient,
    IdentifierResolver,
    SearchClient,
    UnifiedSearch,
)
from pyeuropepmc.core.error_codes import ErrorCodes
from pyeuropepmc.core.exceptions import APIClientError, SearchError
from pyeuropepmc.features.literature.identifiers import classify_identifier
from pyeuropepmc.features.search.sources.arxiv import ArxivClient

RECORD = {
    "id": "22140100",
    "source": "MED",
    "pmid": "22140100",
    "pmcid": "PMC3258128",
    "doi": "10.1093/NAR/gkr1124",
    "title": "A title",
}


def _feed(entry_id: str) -> str:
    return (
        '<feed xmlns="http://www.w3.org/2005/Atom">'
        f"<entry><id>http://arxiv.org/abs/{entry_id}</id><title>A preprint</title>"
        "<published>2017-06-12T00:00:00Z</published></entry></feed>"
    )


def _search_client(*records):
    client = MagicMock(spec=SearchClient)
    client.search.return_value = {"hitCount": len(records), "resultList": {"result": [*records]}}
    return client


def _arxiv_client(xml):
    client = ArxivClient(rate_limit_delay=0)
    client._make_request = MagicMock(return_value=xml)
    return client


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("pmc3258128", ("pmcid", "PMC3258128")),
        ("22140100", ("pmid", "22140100")),
        ("PMID: 22140100", ("pmid", "22140100")),
        ("https://pubmed.ncbi.nlm.nih.gov/22140100/", ("pmid", "22140100")),
        ("10.1093/NAR/gkr1124", ("doi", "10.1093/nar/gkr1124")),
        ("doi:10.1093/nar/gkr1124", ("doi", "10.1093/nar/gkr1124")),
        ("https://doi.org/10.1093/nar/gkr1124", ("doi", "10.1093/nar/gkr1124")),
        ("1706.03762", ("arxiv", "1706.03762")),
        ("arXiv:1706.03762v5", ("arxiv", "1706.03762v5")),
        ("https://arxiv.org/pdf/1706.03762.pdf", ("arxiv", "1706.03762")),
        ("10.48550/arXiv.1706.03762", ("arxiv", "1706.03762")),
        ("math.GT/0309136", ("arxiv", "math/0309136")),
        ("S0140-6736(20)30183-5", ("unknown", "")),
        ("123 OR TITLE:cancer", ("unknown", "")),
        ("", ("unknown", "")),
    ],
)
def test_classify_identifier(text, expected):
    assert classify_identifier(text) == expected


@pytest.mark.parametrize(
    ("identifier", "query"),
    [
        ("22140100", "EXT_ID:22140100 AND SRC:MED"),
        ("PMC3258128", "PMCID:PMC3258128"),
        ("10.1093/nar/GKR1124", 'DOI:"10.1093/nar/gkr1124"'),
    ],
)
def test_resolved_in_europe_pmc(identifier, query):
    client = _search_client(RECORD)

    result = IdentifierResolver(search_client=client).resolve(identifier)

    client.search.assert_called_once_with(query, resultType="lite", format="json")
    assert result.status == "resolved"
    assert result.identifier == identifier
    match = result.match
    assert (match.source, match.epmc_source, match.source_id) == ("europepmc", "MED", "22140100")
    assert (match.doi, match.pmid, match.pmcid) == (
        "10.1093/nar/gkr1124",
        "22140100",
        "PMC3258128",
    )


def test_resolved_in_arxiv():
    client = _arxiv_client(_feed("1706.03762v7"))

    result = IdentifierResolver(arxiv_client=client).resolve("arXiv:1706.03762")

    assert result.status == "resolved"
    assert (result.match.source, result.match.arxiv_id) == ("arxiv", "1706.03762")
    assert result.match.title == "A preprint"
    assert result.match.epmc_source is None


def test_arxiv_answer_for_another_paper_is_not_accepted():
    client = _arxiv_client(_feed("2001.00001v1"))

    result = IdentifierResolver(arxiv_client=client).resolve("1706.03762")

    assert (result.status, result.matches) == ("unresolved", ())


def test_several_records_are_ambiguous_and_none_is_picked():
    preprint = {**RECORD, "id": "PPR1", "source": "PPR", "pmid": None, "pmcid": None}

    result = IdentifierResolver(search_client=_search_client(RECORD, preprint)).resolve(
        "10.1093/nar/gkr1124"
    )

    assert result.status == "ambiguous"
    assert result.match is None
    assert [m.source_id for m in result.matches] == ["22140100", "PPR1"]


def test_record_without_the_identifier_is_unresolved():
    client = _search_client(RECORD)

    result = IdentifierResolver(search_client=client).resolve("99999999")

    assert (result.status, result.match, result.error) == ("unresolved", None, None)


def test_unsupported_identifier_sends_nothing():
    client = _search_client(RECORD)

    result = IdentifierResolver(search_client=client).resolve("not an identifier")

    assert (result.kind, result.status) == ("unknown", "unresolved")
    assert result.error
    client.search.assert_not_called()


@pytest.mark.parametrize(
    "outcome",
    [
        {"side_effect": SearchError(ErrorCodes.NET002)},
        {"return_value": {"errCode": 400}},
    ],
)
def test_failed_europe_pmc_request_is_failed_not_unresolved(outcome):
    client = MagicMock(spec=SearchClient)
    client.search.configure_mock(**outcome)

    result = IdentifierResolver(search_client=client).resolve("22140100")

    assert result.status == "failed"
    assert result.error


def test_failed_arxiv_request_is_failed():
    client = ArxivClient(rate_limit_delay=0)
    client._make_request = MagicMock(side_effect=APIClientError(ErrorCodes.NET001))

    result = IdentifierResolver(arxiv_client=client).resolve("1706.03762")

    assert result.status == "failed"


def test_close_leaves_clients_that_were_passed_in():
    client = _search_client(RECORD)
    with IdentifierResolver(search_client=client) as resolver:
        resolver.resolve("22140100")

    client.close.assert_not_called()


@pytest.mark.parametrize("client_class", [ArticleClient, FullTextClient])
def test_clients_resolve_identifiers_and_close_what_they_created(client_class):
    search_client = _search_client(RECORD)
    with patch(
        "pyeuropepmc.features.literature.search.SearchClient", return_value=search_client
    ) as created:
        client = client_class(rate_limit_delay=0)
        assert client.resolve_identifier("PMC3258128").match.pmid == "22140100"
        assert client.resolve_identifier("22140100").match.pmcid == "PMC3258128"
        client.close()

    created.assert_called_once_with(rate_limit_delay=0)
    search_client.close.assert_called_once_with()
    with pytest.raises(APIClientError):
        client.resolve_identifier("22140100")


def test_unified_search_uses_its_europe_pmc_client():
    search = UnifiedSearch(sources=["europepmc"])
    search_client = _search_client(RECORD)
    search._clients = {"europepmc": MagicMock(search_client=search_client)}

    result = search.resolve_identifier("22140100")

    assert result.status == "resolved"
    search_client.search.assert_called_once()


def test_unified_search_uses_its_arxiv_client():
    search = UnifiedSearch(sources=["arxiv"])
    search._clients = {"arxiv": _arxiv_client(_feed("1706.03762v7"))}

    assert search.resolve_identifier("1706.03762").status == "resolved"


def test_unified_search_without_the_needed_source_is_failed():
    result = UnifiedSearch(sources=["europepmc"]).resolve_identifier("1706.03762")

    assert result.status == "failed"
    assert "not configured" in result.error


def test_unified_search_reports_a_source_that_cannot_be_created():
    search = UnifiedSearch(sources=["europepmc"])
    search._clients = {"europepmc": None}
    search._init_errors = {"europepmc": "ImportError: missing"}

    result = search.resolve_identifier("22140100")

    assert (result.status, result.error) == ("failed", "ImportError: missing")


def test_unified_search_rejects_unsupported_text_without_creating_clients():
    search = UnifiedSearch(sources=["europepmc"])

    assert search.resolve_identifier("nonsense").status == "unresolved"
    assert search._clients is None
