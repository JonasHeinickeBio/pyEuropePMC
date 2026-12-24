"""Supervisor retries: a phase that succeeds on a later attempt is not retried again."""

from unittest.mock import MagicMock

import pytest

pytest.importorskip("langgraph")

from pyeuropepmc.agentic.langgraph.graph import SupervisorClaimWorkflow

PHASE_FLAGS = {
    "extract": "extraction_complete",
    "verify": "verification_complete",
    "review": "review_complete",
    "write": "output_complete",
}


def _node(phase, failures=0):
    """Fake sub-agent that fails ``failures`` times, then completes."""
    calls = []

    def run(state):
        calls.append(phase)
        if len(calls) <= failures:
            return {"errors": [f"{phase}: timeout"]}
        return {PHASE_FLAGS[phase]: True}

    return MagicMock(side_effect=run)


def _run(**failures):
    nodes = [_node(phase, failures.get(phase, 0)) for phase in PHASE_FLAGS]
    result = SupervisorClaimWorkflow(*nodes).invoke("text", auto_accept=True)
    return result, [node.call_count for node in nodes]


def test_successful_retry_is_not_repeated_or_marked_failed():
    result, calls = _run(extract=1)

    assert calls == [2, 1, 1, 1]
    assert result["supervisor_phase"] == "done"
    assert result["errors"] == ["extract: timeout"]


def test_each_phase_has_its_own_retry_budget():
    result, calls = _run(extract=2, verify=2)

    assert calls == [3, 3, 1, 1]
    assert result["supervisor_phase"] == "done"
    assert result["retry_count"] == 4


def test_phase_that_keeps_failing_ends_the_run_as_failed():
    result, calls = _run(verify=10)

    assert calls == [1, 3, 0, 0]
    assert result["supervisor_phase"] == "failed"
