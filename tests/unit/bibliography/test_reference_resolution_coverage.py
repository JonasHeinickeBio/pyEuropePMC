"""Additional unit tests for pyeuropepmc.features.bibliography.reference.

Covers ReferenceResolver's CrossRef/Europe PMC integration paths and the
static parsing helpers, which are not exercised by the existing
tests/unit/bibliography/test_reference.py.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, create_autospec, patch

import pytest
import requests

from pyeuropepmc import SearchClient
from pyeuropepmc.core.error_codes import ErrorCodes
from pyeuropepmc.core.exceptions import APIClientError, SearchError
from pyeuropepmc.features.bibliography.reference import ReferenceResolver
from pyeuropepmc.features.enrich.sources.crossref import CrossRefClient

FIXTURES = Path(__file__).parents[2] / "fixtures"


def _resolver():
    return ReferenceResolver(crossref_email="me@example.com")


class TestResolveTopLevel:
    def test_resolve_isbn(self):
        resolver = _resolver()
        with patch.object(resolver, "_resolve_via_pmc", return_value=None) as mock_pmc:
            resolver.resolve_isbn("978-0-13-468599-1")
        mock_pmc.assert_called_once_with("9780134685991")

    def test_resolve_pmcid_adds_prefix(self):
        resolver = _resolver()
        with patch.object(resolver, "_resolve_via_pmc", return_value=None) as mock_pmc:
            resolver.resolve_pmcid("123456")
        mock_pmc.assert_called_once_with("PMCID:PMC123456")

    def test_resolve_pmcid_keeps_existing_prefix(self):
        resolver = _resolver()
        with patch.object(resolver, "_resolve_via_pmc", return_value=None) as mock_pmc:
            resolver.resolve_pmcid("pmc123456")
        mock_pmc.assert_called_once_with("PMCID:PMC123456")

    def test_resolve_arxiv_found_via_pmc(self):
        resolver = _resolver()
        sentinel = object()
        with patch.object(resolver, "_resolve_via_pmc", return_value=sentinel) as mock_pmc:
            result = resolver.resolve_arxiv("arXiv:2101.00001")
        mock_pmc.assert_called_once_with("2101.00001")
        assert result is sentinel

    def test_resolve_arxiv_falls_back_to_doi(self):
        resolver = _resolver()
        sentinel = object()
        with (
            patch.object(resolver, "_resolve_via_pmc", return_value=None),
            patch.object(resolver, "resolve_doi", return_value=sentinel) as mock_doi,
        ):
            result = resolver.resolve_arxiv("2101.00001")
        mock_doi.assert_called_once_with("10.48550/arXiv.2101.00001")
        assert result is sentinel

    def test_resolve_doi_strips_prefix_and_lowercases(self):
        resolver = _resolver()
        with patch.object(resolver, "_resolve_via_crossref", return_value="ref") as mock_cr:
            result = resolver.resolve_doi("DOI:10.1234/ABC")
        mock_cr.assert_called_once_with("10.1234/abc")
        assert result == "ref"

    def test_resolve_doi_falls_back_to_pmc_when_crossref_returns_none(self):
        resolver = _resolver()
        sentinel = object()
        with (
            patch.object(resolver, "_resolve_via_crossref", return_value=None),
            patch.object(resolver, "_resolve_via_pmc", return_value=sentinel) as mock_pmc,
        ):
            result = resolver.resolve_doi("10.1234/abc")
        mock_pmc.assert_called_once_with('DOI:"10.1234/abc"')
        assert result is sentinel

    def test_resolve_doi_falls_back_to_pmc_on_crossref_exception(self):
        resolver = _resolver()
        sentinel = object()
        with (
            patch.object(resolver, "_resolve_via_crossref", side_effect=RuntimeError("boom")),
            patch.object(resolver, "_resolve_via_pmc", return_value=sentinel),
        ):
            result = resolver.resolve_doi("10.1234/abc")
        assert result is sentinel

    def test_resolve_unknown_type_logs_and_returns_none(self):
        resolver = _resolver()
        assert resolver.resolve("not an identifier at all !!!") is None

    def test_resolve_swallows_method_exception(self):
        resolver = _resolver()
        with patch.object(resolver, "resolve_doi", side_effect=RuntimeError("boom")):
            assert resolver.resolve("10.1234/abc") is None

    def test_search_by_title_crossref(self):
        resolver = _resolver()
        with patch.object(resolver, "_search_crossref", return_value=["r"]) as mock:
            result = resolver.search_by_title("some title", limit=3, source="crossref")
        mock.assert_called_once_with("some title", limit=3)
        assert result == ["r"]

    def test_search_by_title_pmc(self):
        resolver = _resolver()
        with patch.object(resolver, "_search_pmc", return_value=["r"]) as mock:
            result = resolver.search_by_title("some title", limit=2, source="pmc")
        mock.assert_called_once_with("some title", limit=2)
        assert result == ["r"]

    def test_resolve_many_skips_unresolved(self):
        resolver = _resolver()
        with patch.object(resolver, "resolve", side_effect=[None, "ref2", None]):
            result = resolver.resolve_many(["a", "b", "c"])
        assert result == ["ref2"]


class TestGetCrossrefClient:
    def test_lazy_initializes_once(self):
        resolver = _resolver()
        fake_client = MagicMock()
        with patch(
            "pyeuropepmc.features.enrich.sources.crossref.CrossRefClient",
            return_value=fake_client,
        ) as mock_cls:
            client1 = resolver._get_crossref_client()
            client2 = resolver._get_crossref_client()
        mock_cls.assert_called_once_with(email="me@example.com")
        assert client1 is client2 is fake_client


def _crossref_client(message):
    """A real CrossRefClient whose HTTP session answers with ``message``."""
    client = CrossRefClient(rate_limit_delay=0)
    response = create_autospec(requests.Response, instance=True)
    response.status_code = 200
    response.json.return_value = {"status": "ok", "message": message}
    client.session.get = create_autospec(client.session.get, return_value=response)
    return client


class TestResolveViaCrossref:
    def test_no_data_returns_none(self):
        resolver = _resolver()
        client = create_autospec(CrossRefClient, instance=True)
        client.enrich.return_value = None
        resolver._crossref_client = client
        assert resolver._resolve_via_crossref("10.1234/x") is None
        client.enrich.assert_called_once_with(doi="10.1234/x")

    def test_maps_the_client_output(self):
        resolver = _resolver()
        resolver._crossref_client = _crossref_client(
            {
                "title": ["A Title"],
                "container-title": ["Nature"],
                "volume": "10",
                "issue": "2",
                "page": "1-10",
                "publisher": "NPG",
                "author": [{"family": "Smith", "given": "J"}, {"name": "The Consortium"}],
                "abstract": "An abstract.",
                "type": "journal-article",
                "published": {"date-parts": [[2020, 1, 5]]},
            }
        )
        ref = resolver.resolve_doi("10.1234/x")
        assert ref.source == "crossref"
        assert ref.doi == "10.1234/x"
        assert ref.title == "A Title"
        assert ref.journal == "Nature"
        assert ref.volume == "10"
        assert ref.issue == "2"
        assert ref.pages == "1-10"
        assert ref.publisher == "NPG"
        assert ref.authors == ["Smith, J", "The Consortium"]
        assert ref.abstract == "An abstract."
        assert ref.entry_type == "article"
        assert ref.year == 2020

    def test_missing_date_leaves_year_empty(self):
        resolver = _resolver()
        resolver._crossref_client = _crossref_client({"title": ["T"]})
        ref = resolver.resolve_doi("10.1234/x")
        assert ref.year is None
        assert ref.authors == []


class TestSearchCrossref:
    def test_resolves_each_hit_doi(self):
        resolver = _resolver()
        client = create_autospec(CrossRefClient, instance=True)
        client.search.return_value = [
            {"DOI": "10.1/a", "title": ["A"]},
            {"title": ["no DOI"]},
        ]
        resolver._crossref_client = client
        with patch.object(resolver, "resolve_doi", return_value="ref") as mock_doi:
            refs = resolver.search_by_title("some title", limit=2)
        client.search.assert_called_once_with("some title", rows=2)
        mock_doi.assert_called_once_with("10.1/a")
        assert refs == ["ref"]

    def test_search_error_propagates(self):
        resolver = _resolver()
        client = create_autospec(CrossRefClient, instance=True)
        client.search.side_effect = APIClientError(message="down")
        resolver._crossref_client = client
        with pytest.raises(APIClientError):
            resolver.search_by_title("some title")


class TestCrossRefClientSearch:
    @staticmethod
    def _run(status, payload):
        client = CrossRefClient(rate_limit_delay=0)
        response = create_autospec(requests.Response, instance=True)
        response.status_code = status
        response.json.return_value = payload
        with patch.object(client.session, "get", autospec=True, return_value=response) as get:
            return client.search("Deep learning", rows=3), get

    def test_returns_work_records(self):
        items = [{"DOI": "10.1038/nature14539", "title": ["Deep learning"]}]
        result, get = self._run(200, {"status": "ok", "message": {"items": items}})
        assert result == items
        assert get.call_args.args == ("https://api.crossref.org/works/",)
        assert get.call_args.kwargs["params"] == {
            "query.bibliographic": "Deep learning",
            "rows": 3,
        }
        assert get.call_args.kwargs["timeout"] == 15

    def test_not_found_returns_empty(self):
        result, _ = self._run(404, None)
        assert result == []


class TestGetSearchClient:
    def test_lazy_initializes_once(self):
        resolver = _resolver()
        fake_client = MagicMock()
        with patch("pyeuropepmc.SearchClient", return_value=fake_client) as mock_cls:
            c1 = resolver._get_search_client()
            c2 = resolver._get_search_client()
        mock_cls.assert_called_once()
        assert c1 is c2 is fake_client


def _fixture_response(name):
    return json.loads((FIXTURES / name).read_text())


def _search_client(response):
    client = create_autospec(SearchClient, instance=True)
    client.search.return_value = response
    return client


class TestResolveViaPmc:
    def test_maps_a_core_record(self):
        response = _fixture_response("search_cancer_core.json")
        paper = response["resultList"]["result"][0]
        resolver = _resolver()
        resolver._search_client = _search_client(response)
        ref = resolver.resolve_pmid(paper["pmid"])
        resolver._search_client.search.assert_called_once_with(
            f"EXT_ID:{paper['pmid']} AND SRC:MED", pageSize=1, resultType="core"
        )
        info = paper["journalInfo"]
        assert ref.journal == info["journal"]["title"]
        assert ref.volume == info["volume"]
        assert ref.issue == info["issue"]
        assert ref.pages == paper["pageInfo"]
        assert ref.abstract == paper.get("abstractText")
        assert ref.url == paper["fullTextUrlList"]["fullTextUrl"][0]["url"]
        assert ref.authors == ["Schoenfeld JD", "Haas-Kogan DA", "O'Neill AF"]
        assert ref.entry_type == "article"

    def test_reads_result_list(self):
        response = _fixture_response("search_cancer_core.json")
        expected = response["resultList"]["result"][0]
        resolver = _resolver()
        resolver._search_client = _search_client(response)
        ref = resolver.resolve_pmid(expected["pmid"])
        assert ref.title == expected["title"]
        assert ref.pmid == expected["pmid"]
        assert ref.doi == expected["doi"]
        assert ref.source == "europe_pmc"

    def test_no_hits_returns_none(self):
        resolver = _resolver()
        resolver._search_client = _search_client(_fixture_response("search_no_results.json"))
        assert resolver.resolve_pmid("1") is None

    def test_search_error_propagates(self):
        resolver = _resolver()
        client = _search_client(None)
        client.search.side_effect = SearchError(ErrorCodes.NET001)
        resolver._search_client = client
        with pytest.raises(SearchError):
            resolver.resolve_pmid("1")
        assert resolver.resolve("12345") is None


class TestSearchPmc:
    def test_returns_one_reference_per_hit(self):
        response = _fixture_response("search_cancer_core.json")
        resolver = _resolver()
        resolver._search_client = _search_client(response)
        refs = resolver.search_by_title("cancer", limit=25, source="pmc")
        assert [r.title for r in refs] == [p["title"] for p in response["resultList"]["result"]]

    def test_no_hits_returns_empty(self):
        resolver = _resolver()
        resolver._search_client = _search_client(_fixture_response("search_no_results.json"))
        assert resolver.search_by_title("nothing", source="pmc") == []


class TestHelpers:
    def test_clean_str_none(self):
        assert ReferenceResolver._clean_str(None) is None

    def test_clean_str_empty_after_strip(self):
        assert ReferenceResolver._clean_str("   ") is None

    def test_clean_str_value(self):
        assert ReferenceResolver._clean_str("  hi  ") == "hi"

    def test_clean_str_non_string_coerced(self):
        assert ReferenceResolver._clean_str(123) == "123"

    def test_safe_int_none(self):
        assert ReferenceResolver._safe_int(None) is None

    def test_safe_int_valid(self):
        assert ReferenceResolver._safe_int("42") == 42

    def test_safe_int_invalid(self):
        assert ReferenceResolver._safe_int("not a number") is None

    def test_parse_author_string_empty(self):
        assert ReferenceResolver._parse_author_string("") == []

    def test_parse_author_string_multiple(self):
        assert ReferenceResolver._parse_author_string("Smith J, Doe A, ") == ["Smith J", "Doe A"]

    def test_crossref_type_to_bibtex_known(self):
        assert ReferenceResolver._crossref_type_to_bibtex("book") == "book"

    def test_crossref_type_to_bibtex_unknown_defaults_to_misc(self):
        assert ReferenceResolver._crossref_type_to_bibtex("something-weird") == "misc"
