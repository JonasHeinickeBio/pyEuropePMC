"""UnifiedSearch(diagnostics=True): provenance of merged records and sources by outcome.

The clients are fakes; no request is made.
"""

from __future__ import annotations

from typing import Any

import pytest

from pyeuropepmc.features.enrich.merger import LiteratureMerger
from pyeuropepmc.features.search import UnifiedSearch
from pyeuropepmc.models.literature import LiteratureResult

pytestmark = pytest.mark.unit


def _rec(source: str, ident: str, title: str, **kwargs: Any) -> LiteratureResult:
    return LiteratureResult(source=source, source_id=ident, title=title, **kwargs)


class Fake:
    def __init__(
        self, records: list[LiteratureResult] | None = None, error: Exception | None = None
    ):
        self.records = records or []
        self.error = error

    def search(self, query: str, limit: int = 25):  # noqa: ARG002
        if self.error:
            raise self.error
        return list(self.records)


def _searcher(clients: dict[str, Any]) -> UnifiedSearch:
    searcher = UnifiedSearch(sources=list(clients))
    searcher._clients = clients
    return searcher


@pytest.fixture
def searcher() -> UnifiedSearch:
    title = "Mitochondrial function in post-viral fatigue syndromes"
    return _searcher(
        {
            "europepmc": Fake([_rec("europepmc", "E1", title, doi="10.1/a", pmid="7")]),
            "pubmed": Fake(
                [
                    _rec("pubmed", "7", title, pmid="7"),
                    _rec("pubmed", "8", "An unrelated paper on zebrafish fins"),
                ]
            ),
            # No shared identifier and not the same title: only the fuzzy pass can join it.
            "arxiv": Fake([_rec("arxiv", "2401.1", title + ".")]),
            "openalex": Fake(error=ConnectionError("connection refused")),
            "core": Fake([]),
            "doaj": None,
        }
    )


def test_every_merged_record_names_its_sources_and_their_identifiers(searcher):
    results, _ = searcher.search("fatigue", diagnostics=True)

    by_id = {r.provenance[0]["source_id"]: r for r in results}
    assert by_id["E1"].provenance == [
        {"source": "europepmc", "source_id": "E1"},
        {"source": "pubmed", "source_id": "7"},
        {"source": "arxiv", "source_id": "2401.1"},
    ]
    assert by_id["E1"].matched_sources == ["europepmc", "pubmed", "arxiv"]
    assert by_id["8"].provenance == [{"source": "pubmed", "source_id": "8"}]
    assert len(results) == 2


def test_provenance_uses_the_registry_key_of_the_source():
    records = [_rec("semanticscholar", "abc", "A title")]
    (result,), _ = _searcher({"semantic_scholar": Fake(records)}).search("x", diagnostics=True)

    assert result.provenance == [{"source": "semantic_scholar", "source_id": "abc"}]


@pytest.mark.parametrize(
    ("others", "expected"),
    [
        ([], ["semantic_scholar"]),
        (["europepmc"], ["semantic_scholar", "europepmc"]),
    ],
)
def test_matched_sources_names_semantic_scholar_once(others, expected):
    clients = {"semantic_scholar": Fake([_rec("semanticscholar", "abc", "A title", doi="10.1/a")])}
    for name in others:
        clients[name] = Fake([_rec(name, "E1", "A title", doi="10.1/a")])

    (result,), _ = _searcher(clients).search("x", diagnostics=True)

    assert result.matched_sources == expected


def test_the_report_separates_failed_from_successful_sources(searcher):
    _, report = searcher.search("fatigue", diagnostics=True)

    assert report.metadata["sources_used"] == [
        "europepmc",
        "pubmed",
        "arxiv",
        "openalex",
        "core",
        "doaj",
    ]
    assert report.metadata["successful_sources"] == ["europepmc", "pubmed", "arxiv", "core"]
    assert report.metadata["failed_sources"] == ["openalex", "doaj"]
    row = report.metadata["source_status"]["openalex"]
    assert row["error"]["message"] == "connection refused"
    assert row["records"] == 0
    assert row["seconds"] is not None


def test_failures_are_reported_when_no_source_returns_records():
    searcher = _searcher({"pubmed": Fake(error=ConnectionError("down")), "arxiv": Fake([])})

    results, report = searcher.search("x", diagnostics=True)

    assert results == []
    assert report.metadata["failed_sources"] == ["pubmed"]
    assert report.metadata["successful_sources"] == ["arxiv"]


def test_without_diagnostics_nothing_is_added(searcher):
    results, report = searcher.search("fatigue")

    assert "openalex" in report.metadata["source_errors"]
    assert not {"failed_sources", "successful_sources"} & set(report.metadata)
    for record in results:
        assert "provenance" not in record.model_dump()


def test_merging_records_that_have_provenance_keeps_every_entry():
    records = [
        {
            "source": name,
            "title": "A shared title",
            "doi": "10.1/a",
            "provenance": [{"source": name, "source_id": name}],
        }
        for name in ("europepmc", "pubmed")
    ]

    (merged,), _ = LiteratureMerger().merge_results([records])

    assert [entry["source"] for entry in merged["provenance"]] == ["europepmc", "pubmed"]
