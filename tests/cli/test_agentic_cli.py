"""Tests for the typer group in ``cli/agentic.py``; the agent and LLM client are mocked."""

import json
import re
from unittest.mock import MagicMock, create_autospec

import pytest
import typer
from typer.testing import CliRunner

from pyeuropepmc.agentic.agents import SmartCitationAnalysis
from pyeuropepmc.cli import agentic

runner = CliRunner()

COMMANDS = {
    "cite-analyze": ["10.1/x"],
    "screen-papers": ["-q", "crispr", "-i", "human", "-x", "mouse"],
    "analyze-question": ["-q", "does it work", "--expand"],
    "analyze-preprint": ["PMC1"],
    "literature-review": ["-q", "does it work"],
    "knowledge-graph": ["-d", "immunology"],
    "clinical-trials": ["-c", "asthma", "-i", "drug"],
}

TEXT_OUTPUT = [
    (
        "cite-analyze",
        {"title": "A title", "summary": "cited as method", "insights": ["supporting"]},
        [
            "Citation Analysis for 10.1/x:",
            "Title: A title",
            "cited as method",
            "Insights:",
            "  - supporting",
        ],
    ),
    (
        "screen-papers",
        {"included": [1, 2], "excluded": [3]},
        ["Screened papers for query: crispr", "Included: 2", "Excluded: 1", "Undecided: 0"],
    ),
    (
        "analyze-question",
        {"analysis": "narrow", "expanded_terms": ["why"], "knowledge_gaps": ["dose"]},
        [
            "Research Question Analysis for: does it work",
            "narrow",
            "Expanded Terms:",
            "  - why",
            "Identified Gaps:",
            "  - dose",
        ],
    ),
    (
        "analyze-preprint",
        {"analysis": "early work"},
        ["Preprint Analysis for PMC1:", "early work", "Recommendations: N/A"],
    ),
    (
        "literature-review",
        {"literature_review": "The review", "key_papers": [1]},
        ["Literature Review for: does it work", "Key Papers: 1", "The review"],
    ),
    (
        "knowledge-graph",
        {"nodes": [1]},
        ["Knowledge Graph for immunology:", "Nodes: 1", "Edges: 0", "N/A"],
    ),
    (
        "clinical-trials",
        {"integration": "one trial"},
        [
            "Clinical Trials Integration for asthma / drug:",
            "one trial",
            "Practice Recommendations:",
        ],
    ),
]


def _invoke(*args):
    return runner.invoke(agentic.agentic_app, list(args))


def _mock_agent(monkeypatch, agent=None, result=None):
    """Replace ``_get_agent`` and the paper search; every agent method returns ``result``."""
    agent = agent or MagicMock()
    for name in (
        "analyze_citation_context",
        "screen_papers",
        "analyze_research_question",
        "analyze_preprint",
        "generate_literature_review",
        "build_knowledge_graph",
        "integrate_clinical_trials",
    ):
        getattr(agent, name).return_value = result
    get_agent = MagicMock(return_value=agent)
    monkeypatch.setattr(agentic, "_get_agent", get_agent)
    monkeypatch.setattr(agentic, "_find_papers", MagicMock(return_value=[{"title": "A title"}]))
    return get_agent


def test_group_help_lists_the_commands():
    result = _invoke("--help")

    assert result.exit_code == 0
    assert set(typer.main.get_command(agentic.agentic_app).commands) == set(COMMANDS)


@pytest.mark.parametrize("command", COMMANDS)
def test_command_help(command):
    result = runner.invoke(agentic.agentic_app, [command, "--help"], env={"COLUMNS": "120"})

    assert result.exit_code == 0
    # CI forces colour, which puts escape codes inside the option names.
    output = re.sub(r"\x1b\[[0-9;]*m", "", result.output)
    assert "--use-llm" in output
    assert "--no-use-llm" in output
    assert "json|text" in output


@pytest.mark.parametrize("command", COMMANDS)
def test_invalid_format_is_a_usage_error(monkeypatch, command):
    get_agent = _mock_agent(monkeypatch)

    result = _invoke(command, *COMMANDS[command], "--format", "yaml")

    assert result.exit_code == 2
    get_agent.assert_not_called()


@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize("flags, use_llm", [([], True), (["--no-use-llm"], False)])
def test_use_llm_flag(monkeypatch, command, flags, use_llm):
    get_agent = _mock_agent(monkeypatch, result={"a": 1})

    result = _invoke(command, *COMMANDS[command], *flags)

    assert result.exit_code == 0, result.output
    get_agent.assert_called_once_with(use_llm)


@pytest.mark.parametrize("command, data, lines", TEXT_OUTPUT)
def test_text_output(monkeypatch, command, data, lines):
    _mock_agent(monkeypatch, result=data)

    result = _invoke(command, *COMMANDS[command], "--format", "text")

    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == lines


def test_json_output_of_a_dict_result_parses(monkeypatch):
    _mock_agent(monkeypatch, result={"a": 1})

    result = _invoke("cite-analyze", "10.1/x")

    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == {"a": 1}


def test_text_output_of_no_result(monkeypatch):
    _mock_agent(monkeypatch, result=None)

    result = _invoke("cite-analyze", "10.1/x", "--format", "text")

    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)


@pytest.mark.parametrize("command", COMMANDS)
def test_command_calls_the_agent_with_its_signature(monkeypatch, command):
    agent = create_autospec(SmartCitationAnalysis, instance=True)
    _mock_agent(monkeypatch, agent, result={"a": 1})

    result = _invoke(command, *COMMANDS[command])

    assert result.exit_code == 0, result.exception


def test_agent_failure_propagates(monkeypatch):
    agent = MagicMock()
    _mock_agent(monkeypatch, agent)
    agent.analyze_preprint.side_effect = RuntimeError("backend down")

    result = _invoke("analyze-preprint", "PMC1")

    assert result.exit_code == 1
    assert isinstance(result.exception, RuntimeError)


def test_interrupt_aborts(monkeypatch):
    agent = MagicMock()
    _mock_agent(monkeypatch, agent)
    agent.analyze_preprint.side_effect = KeyboardInterrupt

    result = _invoke("analyze-preprint", "PMC1")

    assert result.exit_code == 130
    assert "Traceback" not in result.output


def test_missing_api_key_exits_1(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("LLM_ENABLED", raising=False)
    create = MagicMock()
    monkeypatch.setattr(agentic, "create_llm_client", create)

    result = _invoke("cite-analyze", "10.1/x")

    assert result.exit_code == 1
    assert "OPENAI_API_KEY environment variable not set" in result.stderr
    create.assert_not_called()


def test_get_agent_passes_the_client_to_the_agent(monkeypatch):
    create, agent_cls = MagicMock(), MagicMock()
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.delenv("LLM_ENABLED", raising=False)
    monkeypatch.setattr(agentic, "create_llm_client", create)
    monkeypatch.setattr(agentic, "SmartCitationAnalysis", agent_cls)

    assert agentic._get_agent(use_llm=True) is agent_cls.return_value
    # With no arguments the factory reads the key, model and base URL from the environment.
    create.assert_called_once_with()
    agent_cls.assert_called_once_with(llm_client=create.return_value, llm_enabled=True)

    agentic._get_agent(use_llm=False)
    agent_cls.assert_called_with(llm_client=None, llm_enabled=False)
    create.assert_called_once()


def test_get_agent_with_the_real_client_factory(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.delenv("LLM_ENABLED", raising=False)

    assert isinstance(agentic._get_agent(use_llm=True), SmartCitationAnalysis)
