import json
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from pyeuropepmc.core.error_codes import ErrorCodes
from pyeuropepmc.core.exceptions import APIClientError, ParsingError, ValidationError
from pyeuropepmc.features.literature.annotations import AnnotationsClient

FIXTURE = (
    Path(__file__).parents[3]
    / "fixtures"
    / "annotations"
    / "by_article_abstract_MED_16004729.json"
)


@pytest.fixture
def client():
    client = AnnotationsClient(rate_limit_delay=0)
    yield client
    client.close()


def _record(source: str, ext_id: str, **extra: Any) -> dict[str, Any]:
    return {"source": source, "extId": ext_id, "annotations": [{"exact": ext_id}], **extra}


def _serve(monkeypatch, client, answer) -> list[list[str]]:
    """Answer each request with ``answer(requested_ids)``; return the requested ID chunks."""
    chunks: list[list[str]] = []

    def get(endpoint: str, params: dict[str, Any]) -> Mock:
        assert endpoint == "annotationsByArticleIds"
        assert params["format"] == "JSON"
        ids = params["articleIds"].split(",")
        chunks.append(ids)
        return Mock(json=Mock(return_value=answer(ids)))

    monkeypatch.setattr(client, "_get", get)
    return chunks


def _all_found(ids: list[str]) -> list[dict[str, Any]]:
    return [_record("MED", i.removeprefix("MED:")) for i in ids]


def test_empty_input_sends_no_request(monkeypatch, client):
    chunks = _serve(monkeypatch, client, _all_found)

    assert client.get_annotations_batch([]) == {}
    assert chunks == []


@pytest.mark.parametrize(
    ("count", "sizes"),
    [(1, [1]), (7, [7]), (8, [8]), (9, [8, 1]), (16, [8, 8]), (17, [8, 8, 1])],
)
def test_chunk_boundaries(monkeypatch, client, count, sizes):
    chunks = _serve(monkeypatch, client, _all_found)
    ids = [str(n) for n in range(1, count + 1)]

    result = client.get_annotations_batch(ids)

    assert [len(chunk) for chunk in chunks] == sizes
    assert [i for chunk in chunks for i in chunk] == [f"MED:{i}" for i in ids]
    assert result == {i: [{"exact": i}] for i in ids}


def test_partial_response_omits_missing_ids(monkeypatch, client):
    def answer(ids: list[str]) -> list[dict[str, Any]]:
        records = [_record("MED", "1"), {"source": "MED", "extId": "2", "annotations": []}]
        return records if "MED:1" in ids else []

    _serve(monkeypatch, client, answer)

    result = client.get_annotations_batch([str(n) for n in range(1, 11)])

    assert result == {"1": [{"exact": "1"}], "2": []}


def test_results_are_keyed_by_the_ids_as_given(monkeypatch, client):
    chunks = _serve(
        monkeypatch,
        client,
        lambda ids: [
            _record("MED", "11", pmcid="PMC100"),
            _record("PMC", "PMC200"),
            _record("PPR", "PPR300"),
        ],
    )

    result = client.get_annotations_batch(["PMC100", " PMC:100 ", "PMC200", "PPR:PPR300", "11"])

    assert chunks == [["PMC:100", "PMC:200", "PPR:PPR300", "MED:11"]]
    assert result == {
        "PMC100": [{"exact": "11"}],
        "PMC:100": [{"exact": "11"}],
        "11": [{"exact": "11"}],
        "PMC200": [{"exact": "PMC200"}],
        "PPR:PPR300": [{"exact": "PPR300"}],
    }


def test_recorded_response(monkeypatch, client):
    records = json.loads(FIXTURE.read_text(encoding="utf-8"))
    _serve(monkeypatch, client, lambda ids: records)

    result = client.get_annotations_batch(["16004729", "999"])

    assert result == {"16004729": records[0]["annotations"]}


@pytest.mark.parametrize("article_ids", ["16004729", ["1", ""], ["1,2"], ["10.1/x"]])
def test_invalid_input_sends_no_request(monkeypatch, client, article_ids):
    chunks = _serve(monkeypatch, client, _all_found)

    with pytest.raises(ValidationError):
        client.get_annotations_batch(article_ids)

    assert chunks == []


def test_failed_chunk_raises(monkeypatch, client):
    def answer(ids: list[str]) -> list[dict[str, Any]]:
        if "MED:9" in ids:
            raise APIClientError(ErrorCodes.NET001, {"url": "x"})
        return _all_found(ids)

    _serve(monkeypatch, client, answer)

    with pytest.raises(APIClientError):
        client.get_annotations_batch([str(n) for n in range(1, 10)])


def test_unexpected_response_shape_raises(monkeypatch, client):
    _serve(monkeypatch, client, lambda ids: {"error": "no"})

    with pytest.raises(ParsingError):
        client.get_annotations_batch(["1"])
