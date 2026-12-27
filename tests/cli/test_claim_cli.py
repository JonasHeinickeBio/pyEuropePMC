"""CliRunner tests for ``pyeuropepmc claim``; the workflow and web app are mocked."""

import json
import sys
from unittest.mock import MagicMock

import click
import pytest
from rich.console import Console
from typer.testing import CliRunner

from pyeuropepmc.agentic import langgraph
from pyeuropepmc.cli import app, claim

runner = CliRunner()

RESULT = {
    "claims_raw": ["a", "b"],
    "verified_claims": [
        {
            "text": "Claim text",
            "claim_type": "causal",
            "verdict": "supported",
            "confidence": 0.9,
            "verification_reasoning": "Because.",
            "evidence": [
                {"paper_title": f"Study {i}", "relevance_score": 0.5, "text": "snippet"}
                for i in range(1, 5)
            ],
        },
        {"original_text": "Other claim", "type": "fact", "verdict": "refuted"},
    ],
    "verification_summary": {"supported": 1},
    "user_decisions": {"c1": True, "c2": False},
    "bibliography": ["entry"],
    "review": {"overall_quality": "high"},
    "workflow_progress": 1.0,
    "improved_text": "Better text [1].",
}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(langgraph, "LANGGRAPH_AVAILABLE", True)
    # A fixed width and no colour, so that lines are not wrapped or split by escapes.
    monkeypatch.setattr(claim, "console", Console(width=200, color_system=None))


@pytest.fixture
def run_graph(monkeypatch):
    mock = MagicMock(return_value={})
    monkeypatch.setattr(langgraph, "run_supervisor_graph", mock)
    return mock


@pytest.fixture
def stream_graph(monkeypatch):
    mock = MagicMock(return_value=iter([]))
    monkeypatch.setattr(langgraph, "stream_supervisor_graph", mock)
    return mock


def _invoke(*args, **kwargs):
    return runner.invoke(app, ["claim", *args], **kwargs)


@pytest.mark.parametrize(
    "args, expected",
    [
        (["--help"], ["verify", "stream", "serve"]),
        (["verify", "--help"], ["--file", "--auto-accept", "--bib-format", "--output"]),
        (["stream", "--help"], ["--file", "--parallel", "--max-retries"]),
        (["serve", "--help"], ["--host", "--port", "--debug"]),
    ],
)
def test_help(args, expected):
    result = _invoke(*args)

    assert result.exit_code == 0
    output = click.unstyle(result.output)
    for text in expected:
        assert text in output


@pytest.mark.parametrize("command", ["verify", "stream"])
def test_without_langgraph_exits_1(monkeypatch, command):
    monkeypatch.setattr(langgraph, "LANGGRAPH_AVAILABLE", False)

    result = _invoke(command, "text")

    assert result.exit_code == 1
    assert "pip install pyeuropepmc[agentic]" in result.stderr


@pytest.mark.parametrize("command", ["verify", "stream"])
@pytest.mark.parametrize("args", [[], ["   "]])
def test_no_text_exits_1(command, args, run_graph, stream_graph):
    result = _invoke(command, *args, input="")

    assert result.exit_code == 1
    assert "provide text as an argument" in result.stderr
    run_graph.assert_not_called()
    stream_graph.assert_not_called()


@pytest.mark.parametrize("command", ["verify", "stream"])
def test_blank_file_exits_1(command, tmp_path, run_graph, stream_graph):
    path = tmp_path / "blank.txt"
    path.write_text("  \n")

    result = _invoke(command, "--file", str(path))

    assert result.exit_code == 1
    assert "text cannot be empty" in result.stderr
    run_graph.assert_not_called()
    stream_graph.assert_not_called()


def test_missing_file_exits_1(tmp_path, run_graph):
    path = tmp_path / "absent.txt"

    result = _invoke("verify", "--file", str(path))

    assert result.exit_code == 1
    assert f"Error: file not found: {path}" in result.stderr


def test_undecodable_file_exits_1(tmp_path, run_graph):
    path = tmp_path / "latin1.txt"
    path.write_bytes(b"\xff\xfe\xfa")

    result = _invoke("verify", "--file", str(path))

    assert result.exit_code == 1
    assert "Error reading file:" in result.stderr


def test_file_takes_precedence_over_argument(tmp_path, run_graph):
    path = tmp_path / "in.txt"
    path.write_text("from file")

    result = _invoke("verify", "from argument", "-F", str(path))

    assert result.exit_code == 0, result.output
    assert run_graph.call_args.kwargs["source_text"] == "from file"


def test_text_is_read_from_stdin(run_graph):
    result = _invoke("verify", input="piped claim\n")

    assert result.exit_code == 0, result.output
    assert run_graph.call_args.kwargs["source_text"] == "piped claim"


def test_verify_defaults(run_graph):
    result = _invoke("verify", "text", "--output", "quiet")

    assert result.exit_code == 0, result.output
    assert result.stdout == ""
    run_graph.assert_called_once_with(
        source_text="text",
        llm_enabled=True,
        auto_accept=False,
        bibliography_format="bibtex",
        use_checkpointer=False,
        parallel_workers=0,
        max_retries=2,
    )


def test_verify_passes_options_through(run_graph):
    result = _invoke("verify", "text", "-a", "--no-llm", "-f", "ris", "-p", "4", "-r", "0")

    assert result.exit_code == 0, result.output
    kwargs = run_graph.call_args.kwargs
    assert kwargs["auto_accept"] is True
    assert kwargs["llm_enabled"] is False
    assert kwargs["bibliography_format"] == "ris"
    assert kwargs["parallel_workers"] == 4
    assert kwargs["max_retries"] == 0
    assert "LLM: enabled" not in result.stdout


@pytest.mark.parametrize("llm_flag", ["--llm", "--no-llm"])
def test_verify_json_output_is_only_json(run_graph, llm_flag, tmp_path):
    run_graph.return_value = {"claims_raw": ["x"], "path": tmp_path}

    result = _invoke("verify", "text", "--output", "json", llm_flag)

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {"claims_raw": ["x"], "path": str(tmp_path)}


def test_verify_text_output(run_graph):
    def run(**kwargs):
        kwargs["progress_callback"](0.5)
        return RESULT

    run_graph.side_effect = run

    result = _invoke("verify", "word " * 60)

    assert result.exit_code == 0, result.output
    out = result.stdout
    assert "60 words, 300 characters" in out
    assert "LLM: enabled" in out
    assert "Claim Verification Results" in out
    assert "Complete" in out
    assert "Claim 1: Claim text" in out
    assert "Claim 2: Other claim" in out
    assert "Study 3" in out
    assert "Study 4" not in out
    assert "... and 1 more" in out
    assert "No evidence found" in out
    assert "Reasoning: Because." in out
    assert "Better text [1]." in out
    assert "c1: Accepted" in out
    assert "c2: Rejected" in out


def test_verify_reports_workflow_errors(run_graph):
    run_graph.return_value = {"errors": ["a failed", "b failed"], "supervisor_phase": "failed"}

    result = _invoke("verify", "text")

    assert result.exit_code == 0, result.output
    assert "Errors: a failed; b failed" in result.stdout
    assert "Failed" in result.stdout


@pytest.mark.parametrize("output", ["text", "json"])
def test_verify_backend_error_exits_1_without_traceback(run_graph, output):
    run_graph.side_effect = RuntimeError("backend down")

    result = _invoke("verify", "text", "-o", output)

    assert result.exit_code == 1
    assert "Error: backend down" in result.stderr
    assert "Traceback" not in result.output


@pytest.mark.parametrize("command", ["verify", "stream"])
def test_interrupt_exits_130_without_traceback(command, run_graph, stream_graph):
    run_graph.side_effect = KeyboardInterrupt
    stream_graph.side_effect = KeyboardInterrupt

    result = _invoke(command, "text")

    assert result.exit_code == 130
    assert "Traceback" not in result.output


def test_stream_defaults(stream_graph):
    result = _invoke("stream", "text")

    assert result.exit_code == 0, result.output
    stream_graph.assert_called_once_with(
        source_text="text",
        llm_enabled=True,
        auto_accept=False,
        bibliography_format="bibtex",
        parallel_workers=0,
        max_retries=2,
    )


def test_stream_prints_each_step(stream_graph):
    stream_graph.return_value = iter(
        [
            {"supervisor": {"supervisor_phase": "extract", "workflow_progress": 0.25}},
            {"extract": {"agent_messages": [{"agent": "extract", "action": "found 2"}]}},
            {"verify": {}},
            {"review": {"errors": ["no evidence"]}},
            {"ignored": None},
            {"supervisor": {"supervisor_phase": "done"}},
            {"supervisor": {"supervisor_phase": "failed", "errors": ["boom"]}},
        ]
    )

    result = _invoke("stream", "text")

    assert result.exit_code == 0, result.output
    out = result.stdout
    assert "Supervisor routing to extract (25%)" in out
    assert "extract: found 2" in out
    assert "verify: complete" in out
    assert "review: no evidence" in out
    assert "ignored" not in out
    assert "Pipeline complete (100%)" in out
    assert "Pipeline failed: boom" in out


def test_stream_error_midway_exits_1(stream_graph):
    def steps():
        yield {"verify": {}}
        raise RuntimeError("lost connection")

    stream_graph.return_value = steps()

    result = _invoke("stream", "text")

    assert result.exit_code == 1
    assert "verify: complete" in result.stdout
    assert "Error: lost connection" in result.stderr
    assert "Traceback" not in result.output


@pytest.mark.parametrize(
    "args, host, port, debug",
    [([], "127.0.0.1", 5000, False), (["-h", "::1", "-p", "8080", "-d"], "::1", 8080, True)],
)
def test_serve_runs_the_app(monkeypatch, args, host, port, debug):
    web_app = MagicMock()
    monkeypatch.setattr("pyeuropepmc.ui.create_app", lambda: web_app)

    result = _invoke("serve", *args)

    assert result.exit_code == 0, result.output
    web_app.run.assert_called_once_with(host=host, port=port, debug=debug, load_dotenv=False)
    assert f"http://{host}:{port}" in result.stdout


def test_serve_without_flask_exits_1(monkeypatch):
    monkeypatch.setitem(sys.modules, "pyeuropepmc.ui", None)

    result = _invoke("serve")

    assert result.exit_code == 1
    assert "pip install pyeuropepmc[ui]" in result.stderr
