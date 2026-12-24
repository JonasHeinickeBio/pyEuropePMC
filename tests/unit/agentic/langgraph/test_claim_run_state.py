"""State returned by the claim workflow: accumulated lists, and runs with nothing to verify."""

from unittest.mock import MagicMock

import pytest

pytest.importorskip("langgraph")

from pyeuropepmc.agentic.langgraph import claims_graph
from pyeuropepmc.agentic.langgraph.graph import SupervisorClaimWorkflow
from pyeuropepmc.agentic.langgraph.nodes import make_extract_node, make_verify_node


def _workflow(extractor):
    return SupervisorClaimWorkflow(
        make_extract_node(extractor), make_verify_node(MagicMock()), MagicMock(), MagicMock()
    )


def test_progress_callback_run_keeps_every_error_and_message(monkeypatch):
    extractor = MagicMock()
    extractor.extract.side_effect = RuntimeError("down")
    monkeypatch.setattr(
        claims_graph, "build_supervisor_graph", lambda **kwargs: _workflow(extractor)
    )
    seen = []

    result = claims_graph.run_supervisor_graph(
        "text", auto_accept=True, progress_callback=seen.append
    )

    assert result["errors"] == ["extract: down"] * 3 + [
        "supervisor: max retries reached for extract"
    ]
    assert len(result["agent_messages"]) == 3
    assert result["source_text"] == "text"
    assert seen[-1] == -1.0


def test_text_without_claims_ends_the_run_unchanged():
    extractor = MagicMock()
    extractor.extract.return_value.claims = []

    result = _workflow(extractor).invoke("text", auto_accept=True)

    assert result["supervisor_phase"] == "done"
    assert result["improved_text"] == "text"
    assert result["errors"] == []
