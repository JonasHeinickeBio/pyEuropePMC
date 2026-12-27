"""Tests for GrantsClient, using responses recorded from the Grants API."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import unquote

import pytest

from pyeuropepmc import Grant, GrantsClient, SearchClient
from pyeuropepmc.cache.cache import CacheConfig
from pyeuropepmc.core.exceptions import APIClientError, ParsingError, ValidationError

FIXTURES = Path(__file__).parents[2] / "fixtures" / "grants"
BASE = "https://www.ebi.ac.uk/europepmc/GristAPI/rest/get/"


def _load(name):
    return json.loads((FIXTURES / name).read_text())


def _response(payload):
    response = MagicMock(status_code=200)
    response.json.return_value = payload
    return response


@pytest.fixture
def client():
    with GrantsClient(rate_limit_delay=0) as grants_client:
        yield grants_client


@pytest.fixture
def http_get(client):
    with patch.object(client.session, "get") as get:
        yield get


def _sent_url(http_get, call=-1):
    return unquote(http_get.call_args_list[call].args[0])


def test_search_parses_lite_page(client, http_get):
    http_get.return_value = _response(_load("lite_page.json"))

    result = client.search("title:malaria")

    assert result.hit_count == 190
    assert result.page == 1
    assert [g.grant_id for g in result.grants] == ["352633", "341573", "334304"]
    first = result.grants[0]
    assert first.funder == "Wellcome Trust"
    assert first.investigators[0].family_name == "Smith"
    assert first.amount is None
    assert result.grants[2].doi == "10.35802/334304"
    assert _sent_url(http_get) == f"{BASE}query=title:malaria&format=json&resultType=lite&page=1"
    assert http_get.call_args.kwargs["timeout"] == 60


def test_search_builds_query_from_filters(client, http_get):
    http_get.return_value = _response(_load("not_found.json"))

    client.search("title:malaria", grant_id="26/0006963", agency="R&D Fund?", pi="Smith K", page=3)

    url = http_get.call_args.args[0]
    assert "R%26D%20Fund%3F" in url
    assert unquote(url) == (
        f'{BASE}query=title:malaria gid:"26/0006963" ga:"R&D Fund?" pi:"Smith K"'
        "&format=json&resultType=lite&page=3"
    )


@pytest.mark.parametrize(
    "kwargs",
    [{}, {"query": "  "}, {"agency": ""}, {"pi": 'a"b'}, {"query": "x", "page": 0}],
)
def test_search_rejects_bad_arguments(client, http_get, kwargs):
    with pytest.raises(ValidationError):
        client.search(**kwargs)
    http_get.assert_not_called()


def test_search_all_pages_and_merges_investigators(client, http_get):
    two = _load("core_two_investigators.json")
    pages = []
    for record in two["RecordList"]["Record"]:
        page = {"HitCount": "26", "RecordList": {"Record": record}}
        pages.append(_response(page))
    http_get.side_effect = pages

    grants = client.search_all(agency="Wellcome Trust", result_type="core")

    assert len(grants) == 1
    assert [p.family_name for p in grants[0].investigators] == ["Masiga", "Bern"]
    assert _sent_url(http_get, 0).endswith("&page=1")
    assert _sent_url(http_get, 1).endswith("&page=2")
    assert http_get.call_count == 2


def test_search_all_stops_after_max_results(client, http_get):
    http_get.return_value = _response(_load("lite_page.json"))

    grants = client.search_all(pi="smith", max_results=2)

    assert [g.grant_id for g in grants] == ["352633", "341573"]
    assert http_get.call_count == 1


def test_get_grant_returns_core_record(client, http_get):
    http_get.return_value = _response(_load("core_single.json"))

    grant = client.get_grant("081052", agency="Wellcome Trust")

    assert grant.grant_id == "081052"
    assert grant.funder_search_name == "Wellcome Trust"
    assert grant.aliases == ["081052"]
    assert grant.grant_type == "Research Career Development Fellowship"
    assert (grant.start_date, grant.end_date) == ("2007-02-01", "2011-01-31")
    assert (grant.amount, grant.currency) == (648257.0, "GBP")
    person = grant.investigators[0]
    assert person.orcid == "0000-0001-9691-9684"
    assert person.institution == "University College London"
    assert _sent_url(http_get) == (
        f'{BASE}query=gid:"081052" ga:"Wellcome Trust"&format=json&resultType=core&page=1'
    )


def test_get_grant_not_found(client, http_get):
    http_get.return_value = _response(_load("not_found.json"))

    assert client.get_grant("999999999xx") is None


def test_get_grant_used_by_two_funders(client, http_get):
    payload = _load("lite_page.json")
    payload["HitCount"] = "2"
    records = payload["RecordList"]["Record"][:2]
    records[1]["Grant"]["Id"] = records[0]["Grant"]["Id"]
    records[1]["Grant"]["Funder"]["Name"] = "Other Funder"
    payload["RecordList"]["Record"] = records
    http_get.return_value = _response(payload)

    with pytest.raises(ValidationError):
        client.get_grant("352633")


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {},
        {"HitCount": "x", "RecordList": {}},
        {"HitCount": "1", "RecordList": None},
        {"HitCount": "1", "RecordList": {"Record": {"Person": {}}}},
        {"HitCount": "1", "RecordList": {"Record": "oops"}},
    ],
)
def test_malformed_response(client, http_get, payload):
    http_get.return_value = _response(payload)

    with pytest.raises(ParsingError):
        client.search("malaria")


def test_response_that_is_not_json(client, http_get):
    response = _response(None)
    response.json.side_effect = ValueError("no json")
    http_get.return_value = response

    with pytest.raises(ParsingError):
        client.search("malaria")


def test_closed_client_raises_api_error(client):
    client.close()

    with pytest.raises(APIClientError):
        client.search("malaria")


def test_cache_avoids_second_request():
    with GrantsClient(rate_limit_delay=0, cache_config=CacheConfig(enabled=True)) as cached:
        cached._cache.clear()
        with patch.object(cached.session, "get") as get:
            get.return_value = _response(_load("core_single.json"))
            first = cached.search(grant_id="081052")
            second = cached.search(grant_id="081052")

    assert first == second
    assert get.call_count == 1


def test_publications_of_a_grant_uses_search_client():
    search = MagicMock(spec=SearchClient)
    search.search_all.return_value = [{"id": "27649897"}]
    grant = Grant(
        grant_id="081052",
        funder="Funder as listed",
        funder_search_name="Wellcome Trust",
        aliases=["081052", "081052/Z/06/Z"],
    )

    with GrantsClient(rate_limit_delay=0) as client:
        papers = client.get_publications(
            grant, max_results=5, search_client=search, resultType="core"
        )

    assert papers == [{"id": "27649897"}]
    search.search_all.assert_called_once_with(
        '(GRANT_ID:"081052" OR GRANT_ID:"081052/Z/06/Z") AND GRANT_AGENCY:"Wellcome Trust"',
        max_results=5,
        resultType="core",
    )


def test_publications_by_identifier_creates_search_client(client):
    with patch.object(SearchClient, "search_all", autospec=True, return_value=[]) as search_all:
        assert client.get_publications("081052") == []

    search, query = search_all.call_args.args
    assert query == 'GRANT_ID:"081052"'
    assert search.DEFAULT_TIMEOUT == 60
    assert search.is_closed
