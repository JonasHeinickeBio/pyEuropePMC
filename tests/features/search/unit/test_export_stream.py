import csv
import json
import sys
import tracemalloc
from typing import Any

import pytest

from pyeuropepmc.core.error_codes import ErrorCodes
from pyeuropepmc.core.exceptions import SearchError
from pyeuropepmc.features.literature.search import SearchClient
from pyeuropepmc.utils.export_stream import DEFAULT_CSV_FIELDS, export_pages


def _record(i: int, **extra: Any) -> dict[str, Any]:
    return {"id": str(i), "source": "MED", "title": f"Title {i}", **extra}


def _response(records: list[dict[str, Any]], cursor: str) -> dict[str, Any]:
    return {"resultList": {"result": records}, "nextCursorMark": cursor}


@pytest.fixture
def client(monkeypatch):
    client = SearchClient(rate_limit_delay=0)
    yield client
    client.close()


def _serve(monkeypatch, client, pages: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def search(query: str, **kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        n = len(calls) - 1
        return _response(pages[n] if n < len(pages) else [], f"c{n + 1}")

    monkeypatch.setattr(client, "search", search)
    return calls


def _read_jsonl(path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_iter_pages_requests_a_page_only_when_advanced(monkeypatch, client):
    calls = _serve(monkeypatch, client, [[_record(1)], [_record(2)]])

    pages = client.iter_pages("q")
    assert calls == []
    assert next(pages) == [_record(1)]
    assert len(calls) == 1
    assert list(pages) == [[_record(2)]]


def test_iter_pages_cuts_at_max_results(monkeypatch, client):
    calls = _serve(monkeypatch, client, [[_record(1), _record(2)], [_record(3), _record(4)]])

    pages = list(client.iter_pages("q", page_size=2, max_results=3))

    assert pages == [[_record(1), _record(2)], [_record(3)]]
    assert [c["page_size"] for c in calls] == [2, 1]


def test_jsonl_writes_whole_records(monkeypatch, client, tmp_path):
    record = _record(1, authorList={"author": [{"fullName": "Müller A"}]})
    _serve(monkeypatch, client, [[record], [_record(2)]])
    path = tmp_path / "out.jsonl"

    assert client.export_stream("q", path) == 2

    assert _read_jsonl(path) == [record, _record(2)]
    assert not (tmp_path / "out.jsonl.part").exists()


def test_jsonl_fields_fix_keys_and_order(tmp_path):
    path = tmp_path / "out.jsonl"

    export_pages([[_record(1, doi="10.1/a")], [_record(2)]], path, fields=["doi", "id"])

    assert path.read_text(encoding="utf-8").splitlines() == [
        '{"doi": "10.1/a", "id": "1"}',
        '{"doi": null, "id": "2"}',
    ]


def test_csv_columns_stay_the_same_across_pages(tmp_path):
    pytest.importorskip("pandas")
    path = tmp_path / "out.csv"
    pages = [
        [_record(1, citedByCount=5, meta={"a": 1})],
        [_record(2, title='Line\nbreak, "quoted"')],
        [_record(3, citedByCount=0)],
    ]

    count = export_pages(pages, path, format="csv", fields=["id", "citedByCount", "meta", "title"])

    with open(path, encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert count == 3
    assert rows == [
        ["id", "citedByCount", "meta", "title"],
        ["1", "5", '{"a": 1}', "Title 1"],
        ["2", "", "", 'Line\nbreak, "quoted"'],
        ["3", "0", "", "Title 3"],
    ]


def test_csv_default_columns_and_no_results(tmp_path):
    pytest.importorskip("pandas")
    path = tmp_path / "out.csv"

    assert export_pages([], path, format="csv") == 0

    assert path.read_text(encoding="utf-8").splitlines() == [",".join(DEFAULT_CSV_FIELDS)]


@pytest.mark.parametrize("format", ["jsonl", "csv"])
def test_deduplicate_across_pages(tmp_path, format):
    if format == "csv":
        pytest.importorskip("pandas")
    pages = [[_record(1), _record(1)], [_record(1), _record(2)]]
    other_source = {"id": "1", "source": "PPR"}
    pages.append([other_source, {"title": "no id"}, {"title": "no id"}])
    path = tmp_path / f"out.{format}"

    assert export_pages(pages, path, format=format, deduplicate=True) == 5


def test_duplicates_are_kept_by_default(tmp_path):
    assert export_pages([[_record(1)], [_record(1)]], tmp_path / "out.jsonl") == 2


def test_failed_page_leaves_the_target_untouched(monkeypatch, client, tmp_path):
    def search(query: str, **kwargs: Any) -> dict[str, Any]:
        if kwargs["cursorMark"] == "*":
            return _response([_record(1)], "next")
        raise SearchError(ErrorCodes.NET001, {"query": query})

    monkeypatch.setattr(client, "search", search)
    path = tmp_path / "out.jsonl"
    path.write_text("previous run\n", encoding="utf-8")

    with pytest.raises(SearchError):
        client.export_stream("q", path)

    assert path.read_text(encoding="utf-8") == "previous run\n"
    assert _read_jsonl(tmp_path / "out.jsonl.part") == [_record(1)]


@pytest.mark.parametrize("kwargs", [{"format": "xml"}, {"fields": []}])
def test_invalid_arguments_create_no_file(tmp_path, kwargs):
    with pytest.raises(ValueError):
        export_pages([[_record(1)]], tmp_path / "out", **kwargs)

    assert list(tmp_path.iterdir()) == []


def test_csv_without_pandas_names_the_extra_and_creates_no_file(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "pandas", None)  # `import pandas` now raises ImportError

    with pytest.raises(ImportError, match=r"pyeuropepmc\[analytics\]"):
        export_pages([[_record(1)]], tmp_path / "out.csv", format="csv")

    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("format", ["jsonl", "csv"])
def test_memory_stays_flat_over_many_pages(monkeypatch, client, tmp_path, format):
    if format == "csv":
        pytest.importorskip("pandas")
    n_pages, per_page = 100, 100
    served = 0

    def search(query: str, **kwargs: Any) -> dict[str, Any]:
        nonlocal served
        records = [
            _record(served * per_page + i, abstractText="x" * 2000) for i in range(per_page)
        ]
        served += 1
        return _response(records if served <= n_pages else [], f"c{served}")

    monkeypatch.setattr(client, "search", search)
    fields = ["id", "abstractText"]
    # Import pandas and build its caches before measuring.
    export_pages([[_record(0)]], tmp_path / "warmup", format=format, fields=fields)

    tracemalloc.start()
    try:
        count = client.export_stream("q", tmp_path / "out", format=format, fields=fields)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert count == n_pages * per_page
    # About 20 MB of text is written; one page is about 0.2 MB.
    assert (tmp_path / "out").stat().st_size > 20_000_000
    assert peak < 5_000_000
