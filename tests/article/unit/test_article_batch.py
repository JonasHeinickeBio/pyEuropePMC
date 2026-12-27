"""ArticleClient.get_article_details_batch (hermetic).

HTTP is mocked at ``requests.Session.get``; the real ``BaseAPIClient._get`` runs.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import runpy
from unittest.mock import patch

import pytest
import requests

import pyeuropepmc
from pyeuropepmc import ArticleClient, BatchArticleItem, BatchArticleResult
from pyeuropepmc.cache.cache import CacheConfig
from pyeuropepmc.core.exceptions import APIClientError, ValidationError

pytestmark = pytest.mark.unit

EXAMPLE = Path(__file__).parents[3] / "examples" / "03-article-client" / "02-batch-metadata.py"


def _response(payload, status=200):
    response = requests.Response()
    response.status_code = status
    response.url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
    response._content = json.dumps(payload).encode("utf-8")
    response._content_consumed = True
    return response


def _page(records, hit_count=None, next_cursor=None):
    payload = {
        "hitCount": len(records) if hit_count is None else hit_count,
        "resultList": {"result": records},
    }
    if next_cursor:
        payload["nextCursorMark"] = next_cursor
    return _response(payload)


def _pmid_record(pmid):
    return {"id": pmid, "source": "MED", "pmid": pmid, "title": f"T{pmid}"}


def _answer_pmids(url, params=None, **kwargs):  # noqa: ARG001
    pmids = re.findall(r"EXT_ID:(\d+)", params["query"])
    return _page([_pmid_record(p) for p in reversed(pmids)])


@pytest.fixture(autouse=True)
def no_sleep():
    with patch("time.sleep"):
        yield


@pytest.fixture
def client():
    with ArticleClient(rate_limit_delay=0) as instance:
        yield instance


@pytest.fixture
def get():
    with patch.object(requests.Session, "get", side_effect=_answer_pmids) as mocked:
        yield mocked


def test_mixed_identifiers_keep_input_order_and_report_each_outcome(client, get):
    get.side_effect = None
    get.return_value = _page(
        [
            {"id": "3", "source": "MED", "doi": "10.1000/ABC", "title": "doi"},
            _pmid_record("1"),
            {"id": "2", "source": "MED", "pmcid": "PMC2", "title": "pmc"},
        ]
    )

    ids = ["pmc2", "404", "https://doi.org/10.1000/abc", "nonsense", "1", "1"]
    batch = client.get_article_details_batch(ids)

    assert isinstance(batch, BatchArticleResult)
    assert [item.identifier for item in batch.items] == ids
    assert [item.status for item in batch.items] == [
        "found",
        "not_found",
        "found",
        "invalid",
        "found",
        "found",
    ]
    assert [r["title"] for r in batch.records] == ["pmc", "doi", "T1", "T1"]
    assert [item.identifier for item in batch.failures] == ["404", "nonsense"]
    assert batch.items[3] == BatchArticleItem(
        "nonsense", "invalid", "invalid", error="not a PMID, PMCID or DOI"
    )
    assert get.call_count == 1
    params = get.call_args.kwargs["params"]
    assert params["query"].count("EXT_ID:1 ") == 1
    assert params["resultType"] == "core"
    assert get.call_args.kwargs["timeout"] == 60


def test_requests_carry_at_most_50_identifiers(client, get):
    ids = [str(n) for n in range(1, 121)]

    batch = client.get_article_details_batch(ids, result_type="lite")

    sizes = [c.kwargs["params"]["query"].count("EXT_ID:") for c in get.call_args_list]
    assert sizes == [50, 50, 20]
    assert all(c.kwargs["params"]["pageSize"] <= 1000 for c in get.call_args_list)
    assert [r["pmid"] for r in batch.records] == ids


def test_result_pages_are_followed(client, get):
    get.side_effect = [
        _page([_pmid_record("1")], hit_count=2, next_cursor="next"),
        _page([_pmid_record("2")], hit_count=2, next_cursor="after"),
    ]

    batch = client.get_article_details_batch(["1", "2"])

    assert [item.status for item in batch.items] == ["found", "found"]
    assert [c.kwargs["params"]["cursorMark"] for c in get.call_args_list] == ["*", "next"]


def test_a_failed_group_marks_only_its_identifiers(client, get):
    def answer(url, params=None, **kwargs):
        if "EXT_ID:51 " in params["query"]:
            return _response({}, status=404)
        return _answer_pmids(url, params=params)

    get.side_effect = answer

    batch = client.get_article_details_batch([str(n) for n in range(1, 111)])

    failed = [item for item in batch.items if item.status == "failed"]
    assert [item.identifier for item in failed] == [str(n) for n in range(51, 101)]
    assert all("404" in item.error or "not found" in item.error.lower() for item in failed)
    assert len(batch.records) == 60


@pytest.mark.parametrize("payload", [{"errCode": 1, "errMsg": "bad query"}, []])
def test_an_answer_without_a_result_list_is_a_failure_not_not_found(client, get, payload):
    get.side_effect = None
    get.return_value = _response(payload)

    (item,) = client.get_article_details_batch(["1"]).items

    assert item.status == "failed"
    assert item.error


def test_found_records_are_cached_per_identifier(tmp_path, get):
    config = CacheConfig(enabled=True, cache_dir=tmp_path / "cache")
    with ArticleClient(rate_limit_delay=0, cache_config=config) as cached:
        cached.get_article_details_batch(["1", "2"])
        batch = cached.get_article_details_batch(["2", "3", "1"])

        assert [r["pmid"] for r in batch.records] == ["2", "3", "1"]
        assert get.call_count == 2
        assert get.call_args.kwargs["params"]["query"] == "(EXT_ID:3 AND SRC:MED)"

        assert cached.invalidate_article_cache(source="MED", article_id="1") == 1
        cached.get_article_details_batch(["1"])
        assert get.call_count == 3


def test_an_empty_list_sends_nothing(client, get):
    assert client.get_article_details_batch([]).items == ()
    get.assert_not_called()


@pytest.mark.parametrize(
    ("identifiers", "result_type"), [("23087375", "core"), (["1"], "idlist"), (["1"], "full")]
)
def test_invalid_arguments(client, get, identifiers, result_type):
    with pytest.raises(ValidationError):
        client.get_article_details_batch(identifiers, result_type=result_type)
    get.assert_not_called()


def test_a_closed_client_raises(get):
    closed = ArticleClient(rate_limit_delay=0)
    closed.close()

    with pytest.raises(APIClientError):
        closed.get_article_details_batch(["1"])


def test_offline_example_runs(capsys):
    runpy.run_path(str(EXAMPLE), run_name="__main__")

    out = capsys.readouterr().out
    assert "3 records, check by hand: ['1000004', 'not-an-id'], run again: []" in out


def test_features_do_not_import_the_mcp_package():
    features = Path(pyeuropepmc.__file__).parent / "features"
    pattern = re.compile(r"pyeuropepmc\.mcp|from pyeuropepmc import .*\bmcp\b|from \.+mcp\b")

    offenders = [
        str(path.relative_to(features))
        for path in features.rglob("*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    ]

    assert offenders == []
