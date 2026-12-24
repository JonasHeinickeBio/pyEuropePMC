"""Payload contracts for the DataCite and iCite enrichment clients.

The fixtures are trimmed responses of ``GET api.datacite.org/dois/{doi}`` and
``GET icite.od.nih.gov/api/pubs?pmids=...``. Requests are mocked at
``requests.Session.get``, so the clients' own request and cache code runs.
"""

from __future__ import annotations

from collections.abc import Iterator
import copy
import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import requests

from pyeuropepmc.cache.cache import CacheConfig
from pyeuropepmc.features.enrich.sources.datacite import DataCiteClient
from pyeuropepmc.features.enrich.sources.icite import ICiteClient

FIXTURES = Path(__file__).parents[3] / "fixtures" / "enrich"
DATACITE = json.loads((FIXTURES / "datacite_doi_response.json").read_text(encoding="utf-8"))
ICITE = json.loads((FIXTURES / "icite_pubs_response.json").read_text(encoding="utf-8"))
DOI = "10.5061/dryad.8515"

# conftest.py stubs ICiteClient.enrich for the whole directory; keep the real one.
_REAL_ICITE_ENRICH = ICiteClient.enrich


@pytest.fixture(autouse=True)
def _real_icite_enrich(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ICiteClient, "enrich", _REAL_ICITE_ENRICH)


@pytest.fixture
def http_get() -> Iterator[MagicMock]:
    with patch.object(requests.Session, "get") as get:
        yield get


def _response(payload: Any, status_code: int = 200) -> requests.Response:
    response = requests.Response()
    response.status_code = status_code
    response._content = json.dumps(payload).encode()
    return response


def _datacite(**kwargs: Any) -> DataCiteClient:
    return DataCiteClient(rate_limit_delay=0, **kwargs)


def _icite(**kwargs: Any) -> ICiteClient:
    return ICiteClient(rate_limit_delay=0, **kwargs)


class TestDataCiteParse:
    def test_full_record(self, http_get):
        http_get.return_value = _response(DATACITE)

        result = _datacite().enrich(DOI)

        assert http_get.call_args.args[0] == f"https://api.datacite.org/dois/{DOI}"
        assert result["source"] == "datacite"
        assert result["doi"] == DOI
        assert (result["prefix"], result["suffix"]) == ("10.5061", "dryad.8515")
        assert result["title"] == "Data from: A new malaria agent in African hominids."
        assert result["publisher"] == "Dryad"
        assert result["publication_year"] == 2011
        assert result["resource_type"] == "dataset"
        assert result["resource_type_general"] == "Dataset"
        assert result["creators"][0] == {
            "name": "Benjamin Ollomo",
            "given_name": "Benjamin",
            "family_name": "Ollomo",
            "orcid": None,
            "affiliation": ["Centre International de Recherches Médicales de Franceville"],
        }
        assert result["contributors"] is None
        assert result["subjects"][0] == {
            "subject": "Plasmodium",
            "scheme": "PLOS Subject Area Thesaurus",
            "scheme_uri": "https://github.com/PLOS/plos-thesaurus",
        }
        assert result["dates"][0] == {"date": "2011-02-01T13:09:15Z", "date_type": "Submitted"}
        assert [d["type"] for d in result["descriptions"]] == ["Abstract", "Other"]
        assert result["related_identifiers"] == [
            {
                "identifier": "10.1371/journal.ppat.1000446",
                "identifier_type": "DOI",
                "relation_type": "IsCitedBy",
                "resource_type_general": None,
            }
        ]

    @pytest.mark.parametrize(
        ("key", "attribute"),
        [
            ("view_count", "viewCount"),
            ("download_count", "downloadCount"),
            ("reference_count", "referenceCount"),
            ("citation_count", "citationCount"),
            ("part_count", "partCount"),
            ("part_of_count", "partOfCount"),
            ("version_count", "versionCount"),
            ("version_of_count", "versionOfCount"),
            ("rights_list", "rightsList"),
            ("geo_locations", "geoLocations"),
            ("funding_references", "fundingReferences"),
            ("related_items", "relatedItems"),
            ("alternate_identifiers", "alternateIdentifiers"),
            ("content_url", "contentUrl"),
            ("metadata_version", "metadataVersion"),
            ("schema_version", "schemaVersion"),
            ("source_system", "source"),
            ("is_active", "isActive"),
            ("views_over_time", "viewsOverTime"),
            ("downloads_over_time", "downloadsOverTime"),
            ("citations_over_time", "citationsOverTime"),
        ],
    )
    def test_renamed_attribute(self, key, attribute):
        result = _datacite()._parse_datacite_response(DATACITE["data"])

        assert result[key] == DATACITE["data"]["attributes"][attribute]

    def test_relationships(self):
        relationships = DATACITE["data"]["relationships"]

        result = _datacite()._parse_datacite_response(DATACITE["data"])["relationships"]

        assert result == {
            "client": relationships["client"]["data"],
            "provider": relationships["provider"]["data"],
            "media": [relationships["media"]["data"]],
            "references": relationships["references"]["data"],
            "citations": relationships["citations"]["data"],
            "parts": relationships["parts"]["data"],
        }

    def test_alternate_doi_is_kept(self):
        data = copy.deepcopy(DATACITE["data"])
        alternate = [{"alternateIdentifierType": "DOI", "alternateIdentifier": "10.1234/old"}]
        data["attributes"]["alternateIdentifiers"] = alternate
        data["attributes"]["identifiers"] = [{"identifierType": "PMID", "identifier": "19478877"}]

        result = _datacite()._parse_datacite_response(data)

        assert result["doi"] == DOI
        assert result["alternate_identifiers"] == alternate
        assert result["identifiers"] == data["attributes"]["identifiers"]

    def test_partial_record(self):
        data = {
            "id": DOI,
            "type": "dois",
            "attributes": {
                "titles": [{"lang": "en"}, {"title": "Second title"}],
                "creators": [{"name": "Dryad Consortium"}, {"nameType": "Personal"}],
                "contributors": [
                    {
                        "givenName": "Ada",
                        "familyName": "Lovelace",
                        "contributorType": "Editor",
                        "nameIdentifiers": [{"nameIdentifier": "0000-0002-1825-0097"}],
                    }
                ],
                "descriptions": [{"description": ""}, {"description": "Text"}],
            },
        }

        result = _datacite()._parse_datacite_response(data)

        assert result["title"] == "Second title"
        assert [c["name"] for c in result["creators"]] == ["Dryad Consortium"]
        assert result["contributors"][0]["name"] == "Ada Lovelace"
        assert result["contributors"][0]["contributor_type"] == "Editor"
        assert result["contributors"][0]["orcid"] == "0000-0002-1825-0097"
        assert result["descriptions"] == [{"description": "Text", "type": "Abstract"}]

    def test_identifier_only(self):
        result = _datacite()._parse_datacite_response({"id": DOI, "attributes": {}})

        assert result["doi"] == DOI
        for key in ("title", "creators", "subjects", "dates", "related_identifiers"):
            assert result[key] is None
        assert result["citation_count"] == 0
        assert result["relationships"] == {}

    @pytest.mark.parametrize(
        ("payload", "status_code"),
        [
            ({"data": {}}, 200),
            ({}, 200),
            ({"errors": [{"status": "404"}]}, 404),
            # not the shape of /dois/{doi}: parsing fails and is logged
            ({"data": [DATACITE["data"]]}, 200),
        ],
    )
    def test_nothing_to_parse(self, http_get, payload, status_code):
        http_get.return_value = _response(payload, status_code)

        assert _datacite().enrich(DOI) is None


class TestICite:
    def test_record(self, http_get):
        raw = ICITE["data"][0]
        http_get.return_value = _response({"data": [raw]})

        result = _icite().enrich("26017442")

        assert http_get.call_args.args[0] == "https://icite.od.nih.gov/api/pubs"
        assert http_get.call_args.kwargs["params"] == {"pmids": "26017442"}
        assert result == {
            "pmid": "26017442",
            "rcr": raw["relative_citation_ratio"],
            "percentile": raw["nih_percentile"],
            "nih_percentile": raw["nih_percentile"],
            "citation_count": raw["citation_count"],
            "citations_per_year": raw["citations_per_year"],
            "expected_citations": raw["expected_citations_per_year"],
            "field_citation_ratio": raw["field_citation_rate"],
            "is_research_article": raw["is_research_article"],
            "provisional": raw["provisional"],
            "year": raw["year"],
        }

    def test_enrich_many_is_keyed_by_string_pmid(self, http_get):
        http_get.return_value = _response(ICITE)

        result = _icite().enrich_many([26017442, "9500320", "1"])

        assert http_get.call_args.kwargs["params"] == {"pmids": "26017442,9500320,1"}
        assert list(result) == ["26017442", "9500320"]  # unknown PMID "1" is left out
        assert result["9500320"]["pmid"] == "9500320"
        assert result["9500320"]["citation_count"] == ICITE["data"][1]["citation_count"]

    def test_enrich_many_partial_and_unidentified_records(self, http_get):
        records = [{"pmid": 31000000, "relative_citation_ratio": None}, {"year": 2019}]
        http_get.return_value = _response({"data": records})

        result = _icite().enrich_many(["31000000"])

        assert list(result) == ["31000000"]
        record = result["31000000"]
        assert record["rcr"] is None
        assert record["citation_count"] is None
        assert record["year"] is None
        assert record["is_research_article"] is False
        assert record["provisional"] is False

    @pytest.mark.parametrize(
        ("raw_key", "key"),
        [
            ("rcr", "rcr"),
            ("percentile", "percentile"),
            ("citationCount", "citation_count"),
            ("expected_citations", "expected_citations"),
            ("expectedCitations", "expected_citations"),
            ("field_citation_ratio", "field_citation_ratio"),
            ("fieldCitationRatio", "field_citation_ratio"),
        ],
    )
    def test_fallback_key(self, raw_key, key):
        assert _icite()._normalize_result({"pmid": 1, raw_key: 3})[key] == 3

    def test_numbers_as_strings(self):
        raw = {"pmid": "1", "relative_citation_ratio": "1.5", "citation_count": "12"}

        result = _icite()._normalize_result(raw)

        assert (result["rcr"], result["citation_count"]) == (1.5, 12)

    @pytest.mark.parametrize("value", ["n/a", "", [1]])
    def test_malformed_integer_is_none(self, value):
        result = _icite()._normalize_result({"citation_count": value, "year": value})

        assert result["citation_count"] is None
        assert result["year"] is None

    @pytest.mark.xfail(
        strict=True,
        reason="safe_float turns an unparseable value into 0.0, which reads as a real metric",
    )
    @pytest.mark.parametrize("value", ["n/a", "", [1]])
    def test_malformed_float_is_none(self, value):
        assert _icite()._normalize_result({"relative_citation_ratio": value})["rcr"] is None

    @pytest.mark.parametrize(
        ("payload", "status_code"),
        [({"data": []}, 200), ({"meta": {}}, 200), ({}, 200), ({}, 404)],
    )
    def test_no_records(self, http_get, payload, status_code):
        http_get.return_value = _response(payload, status_code)

        assert _icite().enrich("1") is None
        assert _icite().enrich_many(["1"]) == {}

    def test_missing_pmid_sends_no_request(self, http_get):
        assert _icite().enrich(pmid="") is None
        assert _icite().enrich_many([]) == {}
        http_get.assert_not_called()

    @pytest.mark.parametrize(
        ("lookup", "key"),
        [
            ("get_rcr", "rcr"),
            ("get_percentile", "percentile"),
            ("get_citation_count", "citation_count"),
        ],
    )
    def test_lookups(self, http_get, lookup, key):
        http_get.return_value = _response({"data": [ICITE["data"][0]]})
        expected = _icite()._normalize_result(ICITE["data"][0])[key]

        assert getattr(_icite(), lookup)("26017442") == expected

        http_get.return_value = _response({"data": []})
        assert getattr(_icite(), lookup)("1") is None


def _lookup_datacite(client: DataCiteClient, use_cache: bool) -> Any:
    return client.enrich(DOI, use_cache=use_cache)


def _lookup_icite(client: ICiteClient, use_cache: bool) -> Any:
    return client.enrich_many(["26017442", "9500320"], use_cache=use_cache)


@pytest.mark.parametrize(
    ("factory", "lookup", "payload"),
    [(_datacite, _lookup_datacite, DATACITE), (_icite, _lookup_icite, ICITE)],
    ids=["datacite", "icite"],
)
class TestCache:
    def test_second_call_is_served_from_cache(self, http_get, factory, lookup, payload):
        http_get.return_value = _response(payload)

        with factory(cache_config=CacheConfig(enabled=True)) as client:
            first = lookup(client, True)
            second = lookup(client, True)

        assert first == second
        assert first
        assert http_get.call_count == 1

    def test_use_cache_false_requests_again(self, http_get, factory, lookup, payload):
        http_get.return_value = _response(payload)

        with factory(cache_config=CacheConfig(enabled=True)) as client:
            lookup(client, True)
            lookup(client, False)

        assert http_get.call_count == 2
