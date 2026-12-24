"""CliRunner tests for ``pyeuropepmc unified_search``; ``UnifiedSearch`` is mocked."""

import json
from unittest.mock import MagicMock

import click
import pytest
from typer.testing import CliRunner

from pyeuropepmc.cli import app, unified_search
from pyeuropepmc.features.enrich.merger import DedupMode
from pyeuropepmc.features.search.base import LiteratureResult

runner = CliRunner()


def _papers(n):
    return [
        LiteratureResult(
            source="europepmc",
            source_id=str(i),
            title=f"Paper {i}",
            doi=f"10.1/{i}",
            pmid=str(i),
            publication_year=2020,
        )
        for i in range(1, n + 1)
    ]


def _report(total_input=8, total_output=6, levels=None, metadata=None):
    report = MagicMock(
        total_input=total_input,
        total_output=total_output,
        duplicates_removed=total_input - total_output,
        metadata=metadata or {},
    )
    report.summary.return_value = {"by_match_level": levels or {}}
    return report


@pytest.fixture
def searcher(monkeypatch):
    cls = MagicMock()
    cls.return_value.search.return_value = (_papers(1), _report())
    cls.return_value.search_all.return_value = ({}, {})
    monkeypatch.setattr(unified_search, "UnifiedSearch", cls)
    return cls


def _invoke(*args):
    return runner.invoke(app, ["unified_search", *args])


@pytest.mark.parametrize(
    "args, expected",
    [
        (["--help"], ["search", "compare-sources"]),
        (["search", "--help"], ["--source", "--limit", "--mode", "--output"]),
        (["compare-sources", "--help"], ["--source", "--limit"]),
    ],
)
def test_help(args, expected):
    result = _invoke(*args)

    assert result.exit_code == 0
    output = click.unstyle(result.output)
    for text in expected:
        assert text in output


@pytest.mark.parametrize("command", ["search", "compare-sources"])
def test_missing_query_is_a_usage_error(command, searcher):
    result = _invoke(command)

    assert result.exit_code == 2
    searcher.assert_not_called()


def test_search_defaults(searcher):
    result = _invoke("search", "crispr")

    assert result.exit_code == 0, result.output
    searcher.assert_called_once_with(
        sources=["europepmc", "pubmed", "arxiv"], dedup_mode=DedupMode.BALANCED
    )
    searcher.return_value.search.assert_called_once_with("crispr", limit=25)
    assert "Deduplication mode: BALANCED" in result.output


def test_search_passes_options_through(searcher):
    # --mode takes the enum value, see test_mode_accepts_the_names_in_the_help
    result = _invoke("search", "q", "-s", "openalex", "-s", "doaj", "-l", "3", "-m", "2")

    assert result.exit_code == 0, result.output
    searcher.assert_called_once_with(sources=["openalex", "doaj"], dedup_mode=DedupMode.FOCUSED)
    searcher.return_value.search.assert_called_once_with("q", limit=3)


@pytest.mark.xfail(
    strict=True,
    reason="DedupMode values come from auto(), so --mode only accepts 1, 2 or 3",
)
def test_mode_accepts_the_names_in_the_help(searcher):
    assert _invoke("search", "q", "--mode", "FOCUSED").exit_code == 0


def test_search_prints_summary_sources_and_first_five_results(searcher):
    report = _report(
        levels={"DOI": 1, "PMID": 2},
        metadata={
            "sources_used": ["europepmc", "arxiv"],
            "source_times": {"europepmc": 1.234},
            "source_errors": {"arxiv": "timed out"},
        },
    )
    searcher.return_value.search.return_value = (_papers(7), report)

    result = _invoke("search", "q")

    assert result.exit_code == 0, result.output
    out = result.output
    assert "Duplicates removed:    2" in out
    assert "Deduplication rate:    25.0%" in out
    assert out.index("PMID: 2") < out.index("DOI: 1")
    assert "europepmc: 1.23s" in out
    assert "arxiv: FAILED (timed out)" in out
    assert "DOI: 10.1/5" in out
    assert "DOI: 10.1/6" not in out
    assert "... and 2 more results" in out


def test_search_with_no_papers(searcher):
    searcher.return_value.search.return_value = ([], _report(total_input=0, total_output=0))

    result = _invoke("search", "q")

    assert result.exit_code == 0, result.output
    assert "No duplicates found" in result.output
    assert "Deduplication rate" not in result.output


def test_search_writes_json_file(searcher, tmp_path):
    target = tmp_path / "out.json"

    result = _invoke("search", "q", "-o", str(target))

    assert result.exit_code == 0, result.output
    assert f"Results saved to: {target}" in result.output
    assert json.loads(target.read_text()) == {
        "query": "q",
        "sources": ["europepmc", "pubmed", "arxiv"],
        "limit": 25,
        "dedup_mode": "BALANCED",
        "summary": {"by_match_level": {}},
        "results": [
            {
                "title": "Paper 1",
                "source": "europepmc",
                "doi": "10.1/1",
                "pmid": "1",
                "publication_year": 2020,
            }
        ],
    }


def test_search_error_exits_1_and_prints_the_traceback(searcher):
    searcher.return_value.search.side_effect = RuntimeError("backend down")

    result = _invoke("search", "q")

    assert result.exit_code == 1
    assert "Error during search: RuntimeError: backend down" in result.stdout
    assert "Traceback" in result.stderr


@pytest.mark.parametrize(
    "command, method", [("search", "search"), ("compare-sources", "search_all")]
)
def test_interrupt_exits_130_without_traceback(searcher, command, method):
    getattr(searcher.return_value, method).side_effect = KeyboardInterrupt

    result = _invoke(command, "q")

    assert result.exit_code == 130
    assert "Traceback" not in result.output


@pytest.mark.parametrize("command", ["search", "compare-sources"])
def test_unknown_source_fails_and_names_it(command):
    # The real UnifiedSearch rejects the name before any client is created.
    result = _invoke(command, "q", "-s", "nope")

    assert result.exit_code == 1
    assert isinstance(result.exception, ValueError)
    assert "Unknown source(s) ['nope']" in str(result.exception)


@pytest.mark.xfail(strict=True, reason="the ValueError for an unknown source is not caught")
@pytest.mark.parametrize("command", ["search", "compare-sources"])
def test_unknown_source_is_reported_without_a_traceback(command):
    result = _invoke(command, "q", "-s", "nope")

    assert isinstance(result.exception, SystemExit)


def test_compare_sources_defaults_and_output(searcher):
    searcher.return_value.search_all.return_value = (
        {"europepmc": _papers(4)},
        {"arxiv": "HTTP 503"},
    )

    result = _invoke("compare-sources", "q")

    assert result.exit_code == 0, result.output
    searcher.assert_called_once_with(sources=["europepmc", "pubmed", "arxiv"])
    searcher.return_value.search_all.assert_called_once_with("q", limit=10)
    assert "EUROPEPMC: 4 results" in result.output
    assert "DOI: 10.1/3" in result.output
    assert "DOI: 10.1/4" not in result.output
    assert "ARXIV: FAILED" in result.output
    assert "HTTP 503" in result.output
    assert "Total across all sources: 4" in result.output
