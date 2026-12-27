"""The Crossref search source, with the HTTP session mocked."""

from __future__ import annotations

import logging
from unittest.mock import MagicMock, patch

import pytest

from pyeuropepmc.features.search import CrossrefSearchClient, UnifiedSearch, registry
from pyeuropepmc.features.search.unified_search import _translate_sort

_ITEM = {
    "DOI": "10.1000/ABC.1",
    "title": ["A study of things"],
    "author": [
        {"family": "Doe", "given": "Jane", "ORCID": "http://orcid.org/0000-0001-2345-6789"},
        {"name": "The Things Consortium"},
    ],
    "issued": {"date-parts": [[2024, 3, 1]]},
    "container-title": ["Journal of Things"],
    "abstract": "<jats:p>Things &amp; more.</jats:p>",
    "is-referenced-by-count": 7,
    "type": "journal-article",
}


def _page(items):
    response = MagicMock(status_code=200)
    response.json.return_value = {"message": {"items": items}}
    return response


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("CROSSREF_EMAIL", raising=False)
    with CrossrefSearchClient(rate_limit_delay=0) as c:
        yield c


def test_record_is_normalised(client):
    with patch.object(client.session, "get", return_value=_page([_ITEM])) as get:
        (paper,) = client.search("things", limit=5)

    assert get.call_args.args[0] == "https://api.crossref.org/works"
    assert get.call_args.kwargs["timeout"] == 30
    assert (paper.source, paper.source_id, paper.doi) == (
        "crossref",
        "10.1000/ABC.1",
        "10.1000/abc.1",
    )
    assert paper.title == "A study of things"
    assert [a.name for a in paper.authors] == ["Doe, Jane", "The Things Consortium"]
    assert paper.authors[0].orcid == "0000-0001-2345-6789"
    assert (paper.publication_year, paper.journal) == (2024, "Journal of Things")
    assert paper.abstract == "Things & more."
    assert paper.citation_count == 7


def test_record_with_missing_fields(client):
    item = {"DOI": "10.1000/x", "issued": {"date-parts": [[None]]}}
    with patch.object(client.session, "get", return_value=_page([item])):
        (paper,) = client.search("x")

    assert (paper.title, paper.authors, paper.publication_year, paper.journal) == (None,) * 4


def test_pages_until_the_limit(client):
    pages = [_page([_ITEM] * 100), _page([_ITEM] * 50)]
    with patch.object(client.session, "get", side_effect=pages) as get:
        results = client.search("things", limit=150)

    assert len(results) == 150
    sent = [(c.kwargs["params"]["rows"], c.kwargs["params"]["offset"]) for c in get.call_args_list]
    assert sent == [(100, 0), (50, 100)]


def test_stops_at_a_short_page(client):
    with patch.object(client.session, "get", return_value=_page([_ITEM])) as get:
        assert len(client.search("things", limit=300)) == 1
    assert get.call_count == 1


def test_filters_and_sort_are_sent(client):
    with patch.object(client.session, "get", return_value=_page([])) as get:
        client.search(
            "",
            sort="citations",
            doi="https://doi.org/10.1000/abc",
            title="things",
            author="Doe",
            offset=20,
        )

    assert get.call_args.kwargs["params"] == {
        "filter": "doi:10.1000/abc",
        "query.bibliographic": "things",
        "query.author": "Doe",
        "sort": "is-referenced-by-count",
        "order": "desc",
        "rows": 25,
        "offset": 20,
    }


def test_get_paper_by_doi(client):
    response = MagicMock(status_code=200)
    response.json.return_value = {"message": _ITEM}
    with patch.object(client.session, "get", return_value=response) as get:
        paper = client.get_paper("doi:10.1000/ABC.1")

    assert get.call_args.args[0] == "https://api.crossref.org/works/10.1000/ABC.1"
    assert paper.title == "A study of things"


def test_get_paper_unknown_doi(client):
    with patch.object(client.session, "get", return_value=MagicMock(status_code=404)):
        assert client.get_paper("10.1000/none") is None


def test_email_goes_in_the_user_agent_and_not_in_the_log(caplog, monkeypatch):
    monkeypatch.setenv("CROSSREF_EMAIL", "env@example.org")
    caplog.set_level(logging.DEBUG)
    with (
        CrossrefSearchClient(rate_limit_delay=0) as from_env,
        patch.object(from_env.session, "get", return_value=_page([])) as get,
    ):
        from_env.search("x")
    with CrossrefSearchClient(email="arg@example.org") as given:
        assert "mailto:arg@example.org" in given.session.headers["User-Agent"]

    assert "mailto:env@example.org" in get.call_args.kwargs["headers"]["User-Agent"]
    assert "@example.org" not in caplog.text


def test_unified_search_merges_by_doi(monkeypatch):
    spec = registry.get_source_spec("crossref")
    assert spec.credential_kwargs == ("email",)
    other = {**_ITEM, "DOI": "10.1000/abc.1", "title": ["A study of things."]}

    with UnifiedSearch(
        sources=["crossref", "hal"],
        rate_limit_delay=0,
        credentials={"email": "me@example.org"},
    ) as searcher:
        clients = searcher._get_or_init_clients()
        hal_doc = {"response": {"docs": [{"doiId_s": other["DOI"], "title_s": other["title"]}]}}
        with (
            patch.object(clients["crossref"], "_make_request") as crossref_request,
            patch.object(clients["hal"], "_make_request", return_value=hal_doc),
        ):
            crossref_request.return_value = {"message": {"items": [_ITEM]}}
            results, report = searcher.search("things", sort="date", author="Doe")

    params = crossref_request.call_args.kwargs["params"]
    assert (params["sort"], params["query.author"]) == ("published", "Doe")
    assert report.metadata["source_counts"] == {"crossref": 1, "hal": 1}
    assert [r.doi for r in results] == ["10.1000/abc.1"]
    assert _translate_sort("citations", "crossref") == (True, "citations")
