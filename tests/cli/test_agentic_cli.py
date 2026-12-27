"""Tests for the click group in ``cli/agentic.py``; the agent and LLM client are mocked."""

import json
from unittest.mock import MagicMock, create_autospec

from click.testing import CliRunner
import pytest

from pyeuropepmc.agentic.agents import SmartCitationAnalysis
from pyeuropepmc.cli import agentic

runner = CliRunner()

COMMANDS = {
    "cite-analyze": ["10.1/x"],
    "screen-papers": ["-q", "crispr", "-i", "human", "-x", "mouse"],
    "analyze-question": ["-q", "does it work", "--expand"],
    "analyze-preprint": ["PMC1"],
    "literature-review": ["-q", "does it work", "-o", "prisma.txt"],
    "knowledge-graph": ["-p", "1", "-p", "2"],
    "clinical-trials": ["-q", "asthma", "-p", "1"],
}

TEXT_OUTPUT = [
    (
        "cite-analyze",
        {"context": "cited as method", "classification": "supporting"},
        [
            "Citation Analysis for 10.1/x:",
            "Context: cited as method",
            "Classification: supporting",
        ],
    ),
    (
        "screen-papers",
        {"included_papers": [1, 2], "excluded_papers": [3]},
        ["Screened papers for query: crispr", "Included: 2", "Excluded: 1"],
    ),
    (
        "analyze-question",
        {"expanded_questions": ["why"], "identified_gaps": ["dose"]},
        [
            "Research Question Analysis for: does it work",
            "Expanded Questions:",
            "  - why",
            "Identified Gaps: ['dose']",
        ],
    ),
    (
        "analyze-preprint",
        {"credibility_score": 0.7},
        ["Preprint Analysis for PMC1:", "Credibility Score: 0.7", "Bias Indicators: []"],
    ),
    (
        "literature-review",
        {"total_papers": 4},
        ["Literature Review for: does it work", "Total Papers: 4", "PRISMA Flow: {}"],
    ),
    (
        "knowledge-graph",
        {"entities": ["TP53"]},
        ["Knowledge Graph:", "Entities: ['TP53']", "Relationships: []"],
    ),
    (
        "clinical-trials",
        {"trials": [1]},
        ["Clinical Trials Integration:", "Trials Found: 1", "Study Design: {}"],
    ),
]


def _invoke(*args):
    return runner.invoke(agentic.agentic, list(args))


def _mock_agent(monkeypatch, agent=None, result=None):
    """Replace ``_get_agent``; every agent method returns ``result``."""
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
    return get_agent


def test_group_help_lists_the_commands():
    result = _invoke("--help")

    assert result.exit_code == 0
    for command in COMMANDS:
        assert command in result.output


@pytest.mark.parametrize("command", COMMANDS)
def test_command_help(command):
    result = _invoke(command, "--help")

    assert result.exit_code == 0
    assert "--use-llm / --no-use-llm" in result.output
    assert "[json|text]" in result.output


@pytest.mark.parametrize("command", COMMANDS)
def test_invalid_format_is_a_usage_error(monkeypatch, command):
    get_agent = _mock_agent(monkeypatch)

    result = _invoke(command, *COMMANDS[command], "--format", "yaml")

    assert result.exit_code == 2
    get_agent.assert_not_called()


@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize("flags, use_llm", [([], True), (["--no-use-llm"], False)])
def test_use_llm_flag(monkeypatch, command, flags, use_llm):
    get_agent = _mock_agent(monkeypatch, result={})

    result = _invoke(command, *COMMANDS[command], *flags)

    assert result.exit_code == 0, result.output
    get_agent.assert_called_once_with(use_llm=use_llm)


@pytest.mark.parametrize("command, data, lines", TEXT_OUTPUT)
def test_text_output(monkeypatch, command, data, lines):
    _mock_agent(monkeypatch, result=data)

    result = _invoke(command, *COMMANDS[command], "--format", "text")

    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == lines


def test_json_output_uses_the_result_json_method(monkeypatch):
    data = MagicMock()
    data.json.return_value = '{"a": 1}'
    _mock_agent(monkeypatch, result=data)

    result = _invoke("cite-analyze", "10.1/x")

    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == {"a": 1}
    data.json.assert_called_once_with(indent=2)


@pytest.mark.xfail(strict=True, reason="a dict result is printed as its Python repr")
def test_json_output_of_a_dict_result_parses(monkeypatch):
    _mock_agent(monkeypatch, result={"a": 1})

    result = _invoke("cite-analyze", "10.1/x")

    assert json.loads(result.output) == {"a": 1}


@pytest.mark.xfail(strict=True, reason="the agent returns None on failure; text output calls .get")
def test_text_output_of_no_result(monkeypatch):
    _mock_agent(monkeypatch, result=None)

    result = _invoke("cite-analyze", "10.1/x", "--format", "text")

    assert not isinstance(result.exception, AttributeError)


@pytest.mark.xfail(strict=True, reason="arguments do not match the SmartCitationAnalysis methods")
@pytest.mark.parametrize("command", COMMANDS)
def test_command_calls_the_agent_with_its_signature(monkeypatch, command):
    _mock_agent(monkeypatch, create_autospec(SmartCitationAnalysis, instance=True), result={})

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

    assert result.exit_code == 1
    assert "Aborted!" in result.output
    assert "Traceback" not in result.output


def test_missing_api_key_exits_1(monkeypatch):
    monkeypatch.setattr(agentic, "OPENAI_API_KEY", None)
    create = MagicMock()
    monkeypatch.setattr(agentic, "create_llm_client", create)

    result = _invoke("cite-analyze", "10.1/x")

    assert result.exit_code == 1
    assert "OPENAI_API_KEY environment variable not set" in result.output
    create.assert_not_called()


def test_get_agent_builds_the_client_from_the_environment_settings(monkeypatch):
    create, agent_cls = MagicMock(), MagicMock()
    monkeypatch.setattr(agentic, "OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(agentic, "OPENAI_MODEL", "test-model")
    monkeypatch.setattr(agentic, "create_llm_client", create)
    monkeypatch.setattr(agentic, "SmartCitationAnalysis", agent_cls)

    assert agentic._get_agent(use_llm=True) is agent_cls.return_value
    assert create.call_args.kwargs["api_key"] == "test-key"
    assert create.call_args.kwargs["model"] == "test-model"
    agent_cls.assert_called_once_with(llm_client=create.return_value)

    agentic._get_agent(use_llm=False)
    agent_cls.assert_called_with(llm_client=None)
    create.assert_called_once()


@pytest.mark.xfail(
    strict=True,
    raises=TypeError,
    reason="create_llm_client has no cache_enabled parameter",
)
def test_get_agent_with_the_real_client_factory(monkeypatch):
    monkeypatch.setattr(agentic, "OPENAI_API_KEY", "test-key")

    agentic._get_agent(use_llm=True)
