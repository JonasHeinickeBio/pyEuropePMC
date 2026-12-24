"""
Tests for the ``agentic`` command group.

``SmartCitationAnalysis``, ``SearchClient`` and ``create_llm_client`` are
autospecced, so a call that does not match the real signature fails here.
"""

from __future__ import annotations

from collections.abc import Iterator
import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from pyeuropepmc.cli import app
from pyeuropepmc.core.exceptions import EuropePMCError

pytest.importorskip("typer")

MODULE = "pyeuropepmc.cli.agentic"

RECORD = {
    "pmid": "123",
    "pmcid": "PMC9",
    "doi": "10.1/x",
    "title": "A title",
    "authorList": {"author": [{"fullName": "Doe J"}]},
    "journalInfo": {"journal": {"title": "A journal"}},
    "pubYear": "2024",
    "abstractText": "An abstract",
    "firstPublicationDate": "2024-01-02",
    "bookOrReportDetails": {"publisher": "bioRxiv"},
}

PAPER = {
    "pmid": "123",
    "pmcid": "PMC9",
    "doi": "10.1/x",
    "title": "A title",
    "authors": [{"name": "Doe J"}],
    "journal": "A journal",
    "year": "2024",
    "publication_year": "2024",
    "abstract": "An abstract",
    "preprint_server": "bioRxiv",
    "date_posted": "2024-01-02",
}

COMMANDS: list[tuple[list[str], str]] = [
    (["cite-analyze", "10.1/x"], "analyze_citation_context"),
    (["screen-papers", "-q", "cancer", "-i", "human", "-x", "mouse"], "screen_papers"),
    (["analyze-question", "-q", "Does X cause Y?"], "analyze_research_question"),
    (["analyze-preprint", "PMC9"], "analyze_preprint"),
    (["literature-review", "-q", "X and Y"], "generate_literature_review"),
    (["knowledge-graph", "-d", "immunology"], "build_knowledge_graph"),
    (["clinical-trials", "-c", "asthma", "-i", "drug"], "integrate_clinical_trials"),
]

EXPECTED_CALLS: dict[str, dict[str, Any]] = {
    "analyze_citation_context": {"paper": PAPER},
    "screen_papers": {
        "papers": [PAPER],
        "inclusion_criteria": ["human"],
        "exclusion_criteria": ["mouse"],
    },
    "analyze_research_question": {"research_question": "Does X cause Y?"},
    "analyze_preprint": {"paper": PAPER},
    "generate_literature_review": {"research_topic": "X and Y", "papers": [PAPER]},
    "build_knowledge_graph": {"research_domain": "immunology"},
    "integrate_clinical_trials": {"condition": "asthma", "intervention": "drug"},
}

QUERIES = {
    "analyze_citation_context": 'DOI:"10.1/x"',
    "screen_papers": "cancer",
    "analyze_preprint": "PMCID:PMC9",
    "generate_literature_review": "X and Y",
}


@pytest.fixture
def mocks(monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.delenv("LLM_ENABLED", raising=False)
    with (
        patch(f"{MODULE}.SmartCitationAnalysis", autospec=True) as agent_class,
        patch(f"{MODULE}.SearchClient", autospec=True) as client_class,
        patch(f"{MODULE}.create_llm_client", autospec=True) as create_client,
    ):
        client = client_class.return_value.__enter__.return_value
        client.search_all.return_value = [RECORD]
        yield SimpleNamespace(
            agent_class=agent_class,
            agent=agent_class.return_value,
            client=client,
            create_client=create_client,
        )


def invoke(*args: str) -> Any:
    return CliRunner().invoke(app, ["agentic", *args])


def test_group_is_registered() -> None:
    result = CliRunner().invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "agentic" in result.output


@pytest.mark.parametrize(("args", "method"), COMMANDS)
def test_json_output(mocks: SimpleNamespace, args: list[str], method: str) -> None:
    payload = {"title": "A title", "items": [1, None, True]}
    getattr(mocks.agent, method).return_value = payload

    result = invoke(*args)

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == payload
    getattr(mocks.agent, method).assert_called_once_with(**EXPECTED_CALLS[method])
    mocks.agent_class.assert_called_once_with(
        llm_client=mocks.create_client.return_value, llm_enabled=True
    )
    if method in QUERIES:
        assert mocks.client.search_all.call_args.args == (QUERIES[method],)
        assert mocks.client.search_all.call_args.kwargs["resultType"] == "core"
    else:
        mocks.client.search_all.assert_not_called()


@pytest.mark.parametrize("output_format", ["json", "text"])
@pytest.mark.parametrize(("args", "method"), COMMANDS)
def test_no_result_is_an_error(
    mocks: SimpleNamespace, args: list[str], method: str, output_format: str
) -> None:
    getattr(mocks.agent, method).return_value = None

    result = invoke(*args, "--format", output_format)

    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert result.stdout == ""
    assert "no result" in result.stderr


@pytest.mark.parametrize(
    ("args", "method", "payload", "expected"),
    [
        (
            COMMANDS[0][0],
            "analyze_citation_context",
            {"title": "A title", "summary": "The summary", "insights": ["one"]},
            ["The summary", "  - one"],
        ),
        (
            COMMANDS[1][0],
            "screen_papers",
            {"included": [{}], "excluded": [{}, {}], "undecided": []},
            ["Included: 1", "Excluded: 2", "Undecided: 0"],
        ),
        (
            [*COMMANDS[2][0], "--expand"],
            "analyze_research_question",
            {"analysis": "Text", "expanded_terms": ["term"], "knowledge_gaps": ["gap"]},
            ["Expanded Terms:", "  - term", "  - gap"],
        ),
        (
            COMMANDS[3][0],
            "analyze_preprint",
            {"analysis": "Text", "recommendations": "Read with care"},
            ["Text", "Read with care"],
        ),
        (
            COMMANDS[4][0],
            "generate_literature_review",
            {"literature_review": "The review", "key_papers": [PAPER]},
            ["The review", "Key Papers: 1"],
        ),
        (
            COMMANDS[5][0],
            "build_knowledge_graph",
            {"knowledge_graph": "The graph", "nodes": [{}], "edges": []},
            ["The graph", "Nodes: 1", "Edges: 0"],
        ),
        (
            COMMANDS[6][0],
            "integrate_clinical_trials",
            {"integration": "The integration", "practice_recommendations": ["rec"]},
            ["The integration", "  - rec"],
        ),
    ],
)
def test_text_output(
    mocks: SimpleNamespace,
    args: list[str],
    method: str,
    payload: dict[str, Any],
    expected: list[str],
) -> None:
    getattr(mocks.agent, method).return_value = payload

    result = invoke(*args, "--format", "text")

    assert result.exit_code == 0, result.output
    for line in expected:
        assert line in result.stdout


def test_no_use_llm_disables_the_agent(mocks: SimpleNamespace) -> None:
    mocks.agent.analyze_research_question.return_value = None

    result = invoke("analyze-question", "-q", "Q", "--no-use-llm")

    assert result.exit_code == 1
    mocks.agent_class.assert_called_once_with(llm_client=None, llm_enabled=False)
    mocks.create_client.assert_not_called()


def test_llm_enabled_false_disables_the_agent(
    mocks: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_ENABLED", "false")
    mocks.agent.analyze_research_question.return_value = None

    result = invoke("analyze-question", "-q", "Q")

    assert result.exit_code == 1
    mocks.agent_class.assert_called_once_with(llm_client=None, llm_enabled=False)


def test_missing_api_key(mocks: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY")

    result = invoke("analyze-question", "-q", "Q")

    assert result.exit_code == 1
    assert "OPENAI_API_KEY" in result.stderr


@pytest.mark.parametrize(("args", "method"), [COMMANDS[i] for i in (0, 1, 3, 4)])
def test_paper_not_found(mocks: SimpleNamespace, args: list[str], method: str) -> None:
    mocks.client.search_all.return_value = []

    result = invoke(*args)

    assert result.exit_code == 1
    assert "No papers found" in result.stderr
    getattr(mocks.agent, method).assert_not_called()


def test_search_failure(mocks: SimpleNamespace) -> None:
    mocks.client.search_all.side_effect = EuropePMCError(message="boom")

    result = invoke("cite-analyze", "10.1/x")

    assert result.exit_code == 1
    assert "Europe PMC search failed" in result.stderr
