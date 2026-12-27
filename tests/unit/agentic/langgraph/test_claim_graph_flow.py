"""Supervisor routing, decisions and the graph builders, with fake claim components."""

from unittest.mock import MagicMock

import pytest

pytest.importorskip("langgraph.graph")

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from pyeuropepmc.agentic.langgraph import claims_graph
from pyeuropepmc.agentic.langgraph.graph import SupervisorClaimWorkflow
from pyeuropepmc.agentic.langgraph.state import create_initial_state
from pyeuropepmc.claims.models import Claim, ClaimReport, ClaimSet, Verdict

PHASES = ["extract", "verify", "review", "decisions", "write"]
FLAGS = [
    "extraction_complete",
    "verification_complete",
    "review_complete",
    "decisions_complete",
    "output_complete",
]


def _claims() -> list[Claim]:
    return [
        Claim(id="c1", text="one", original_text="one"),
        Claim(id="c2", text="two", original_text="two"),
    ]


def _verify(claim: Claim) -> Claim:
    claim.verdict = Verdict.SUPPORTED if claim.id == "c1" else Verdict.REFUTED
    return claim


@pytest.fixture
def components(monkeypatch):
    """Replace the four claim components that ``build_supervisor_graph`` instantiates."""
    extractor, verifier, reviewer, writer = (MagicMock() for _ in range(4))
    extractor.extract.side_effect = lambda text: ClaimSet(source_text=text, claims=_claims())

    def verify_claim_set(claim_set):
        for claim in claim_set.claims:
            _verify(claim)
        return claim_set

    verifier.verify_claim_set.side_effect = verify_claim_set
    verifier.verify_claim.side_effect = _verify
    reviewer.review_claim_set.return_value = {"overall_quality": "high"}
    writer.write_report.side_effect = lambda **kwargs: ClaimReport(
        original_text=kwargs["original_text"], improved_text="improved"
    )

    fakes = {
        "extractor.ClaimExtractor": extractor,
        "verifier.ClaimVerifier": verifier,
        "reviewer.ClaimReviewer": reviewer,
        "writer.ClaimWriter": writer,
    }
    classes = {}
    for path, instance in fakes.items():
        classes[path.split(".")[1]] = MagicMock(return_value=instance)
        monkeypatch.setattr(f"pyeuropepmc.claims.{path}", classes[path.split(".")[1]])

    return MagicMock(
        extractor=extractor,
        verifier=verifier,
        reviewer=reviewer,
        writer=writer,
        classes=classes,
    )


def _workflow(**kwargs) -> SupervisorClaimWorkflow:
    return SupervisorClaimWorkflow(MagicMock(), MagicMock(), MagicMock(), MagicMock(), **kwargs)


# supervisor node


@pytest.mark.parametrize("done", range(len(PHASES)))
def test_supervisor_picks_the_first_incomplete_phase(done):
    workflow = _workflow()
    state = create_initial_state("text")
    state.update(dict.fromkeys(FLAGS[:done], True))

    update = workflow._supervisor_node(state)

    assert update["supervisor_phase"] == PHASES[done]
    assert workflow._route_from_supervisor(update) == PHASES[done]


@pytest.mark.parametrize(
    ("errors", "phase", "progress"),
    [
        ([], "done", 1.0),
        (["supervisor: max retries reached for write"], "failed", -1.0),
    ],
)
def test_supervisor_ends_the_run_once_every_phase_is_complete(errors, phase, progress):
    workflow = _workflow()
    state = create_initial_state("text")
    state.update(dict.fromkeys(FLAGS, True), errors=errors)

    update = workflow._supervisor_node(state)

    assert update["supervisor_phase"] == phase
    assert update["workflow_progress"] == progress
    assert workflow._route_from_supervisor(update) == "__end__"


def test_supervisor_ignores_errors_from_other_phases():
    state = create_initial_state("text")
    state.update(supervisor_phase="verify", extraction_complete=True, errors=["extract: old"])

    update = _workflow()._supervisor_node(state)

    assert update["supervisor_phase"] == "verify"
    assert "retry_count" not in update


def test_unknown_phase_routes_to_end():
    assert _workflow()._route_from_supervisor({"supervisor_phase": "init"}) == "__end__"


# decisions


def _verified_state(**updates):
    claims = [_verify(c).to_dict() for c in _claims()]
    claims[0]["evidence"] = [{"text": "e1"}, {"text": "e2"}]
    state = create_initial_state("text")
    state.update(verified_claims=claims, **updates)
    return state


@pytest.mark.parametrize(
    ("verdict", "accepted"),
    [
        (Verdict.SUPPORTED, True),
        (Verdict.PARTIALLY_SUPPORTED, True),
        (Verdict.REFUTED, False),
        (Verdict.INSUFFICIENT_EVIDENCE, False),
        (Verdict.UNVERIFIABLE, False),
        (Verdict.NOT_CHECKED, False),
    ],
)
def test_auto_accept_follows_the_verdict(verdict, accepted):
    state = {"auto_accept": True, "verified_claims": [{"id": "c1", "verdict": verdict.value}]}

    update = _workflow()._decisions_node(state)

    assert update == {"user_decisions": {"c1": accepted}, "decisions_complete": True}


def test_decisions_node_reports_malformed_claims():
    update = _workflow()._decisions_node({"auto_accept": True, "verified_claims": [{}]})

    assert update == {"errors": ["decisions: 'id'"]}


def test_human_decisions_fall_back_to_verdicts_for_a_non_dict_answer(monkeypatch):
    monkeypatch.setattr("pyeuropepmc.agentic.langgraph.graph.interrupt", lambda payload: "ok")

    update = _workflow()._decisions_node(_verified_state(auto_accept=False))

    assert update["user_decisions"] == {"c1": True, "c2": False}


def test_run_pauses_for_review_and_resumes_with_the_reviewer_decisions(components):
    workflow = claims_graph.build_supervisor_graph(llm_enabled=False)
    config = {"configurable": {"thread_id": "review"}}

    paused = workflow.invoke("text", config=config)

    compiled = workflow.compile()
    snapshot = compiled.get_state(config)
    assert snapshot.next == ("decisions",)
    payload = snapshot.tasks[0].interrupts[0].value
    assert payload["type"] == "claim_review"
    assert [(c["id"], c["verdict"]) for c in payload["claims"]] == [
        ("c1", "supported"),
        ("c2", "refuted"),
    ]
    assert payload["claims"][0]["evidence_count"] == 0
    assert paused["errors"] == []
    components.writer.write_report.assert_not_called()

    final = compiled.invoke(Command(resume={"c1": False, "c2": True}), config=config)

    assert final["user_decisions"] == {"c1": False, "c2": True}
    assert components.writer.write_report.call_args.kwargs["user_decisions"] == {
        "c1": False,
        "c2": True,
    }
    assert final["supervisor_phase"] == "done"
    assert final["improved_text"] == "improved"


# error propagation through the graph


def test_permanent_failure_stops_after_max_retries(components):
    components.extractor.extract.side_effect = RuntimeError("LLM down")
    workflow = claims_graph.build_supervisor_graph(llm_enabled=False, use_checkpointer=False)

    result = workflow.invoke("text", auto_accept=True, max_retries=2)

    assert components.extractor.extract.call_count == 3
    components.verifier.verify_claim_set.assert_not_called()
    assert result["supervisor_phase"] == "failed"
    assert result["workflow_progress"] == -1.0
    assert result["errors"] == ["extract: LLM down"] * 3 + [
        "supervisor: max retries reached for extract"
    ]


@pytest.mark.xfail(
    strict=True,
    reason="the supervisor retries on any earlier error of the phase, even after a retry succeeded",
)
def test_one_transient_failure_is_recovered_by_a_retry(components):
    claim_set = ClaimSet(source_text="text", claims=_claims())
    components.extractor.extract.side_effect = [RuntimeError("timeout")] + [claim_set] * 3
    workflow = claims_graph.build_supervisor_graph(llm_enabled=False, use_checkpointer=False)

    result = workflow.invoke("text", auto_accept=True)

    assert components.extractor.extract.call_count == 2
    assert result["output_complete"] is True


# builders and convenience functions


@pytest.mark.parametrize(
    ("workers", "used", "unused"),
    [
        (0, "verify_claim_set", "verify_claim"),
        (2, "verify_claim", "verify_claim_set"),
    ],
)
def test_build_graph_selects_the_verify_node(components, workers, used, unused):
    workflow = claims_graph.build_supervisor_graph(llm_enabled=False, parallel_workers=workers)

    result = workflow.invoke("text", auto_accept=True)

    assert getattr(components.verifier, used).called
    assert not getattr(components.verifier, unused).called
    assert result["user_decisions"] == {"c1": True, "c2": False}
    assert isinstance(workflow.checkpointer, MemorySaver)
    for cls in components.classes.values():
        cls.assert_called_once_with(llm_enabled=False)


def test_build_graph_without_checkpointer(components):
    workflow = claims_graph.build_supervisor_graph(use_checkpointer=False)

    assert workflow.checkpointer is None


def test_run_returns_the_final_state(components):
    result = claims_graph.run_supervisor_graph("text", llm_enabled=False, auto_accept=True)

    assert result["improved_text"] == "improved"
    assert result["review"] == {"overall_quality": "high"}


def test_run_reports_progress_through_the_callback(components):
    seen: list[float] = []

    result = claims_graph.run_supervisor_graph(
        "text", llm_enabled=False, auto_accept=True, progress_callback=seen.append
    )

    assert seen == [0.15, 0.35, 0.55, 0.70, 0.85, 1.0]
    assert result["output_complete"] is True
    assert result["improved_text"] == "improved"


@pytest.mark.xfail(
    strict=True,
    reason="the progress_callback path overwrites the errors list with each node update",
)
def test_run_with_callback_keeps_every_error(components):
    components.extractor.extract.side_effect = RuntimeError("LLM down")

    result = claims_graph.run_supervisor_graph(
        "text", llm_enabled=False, auto_accept=True, progress_callback=lambda _: None
    )

    assert "extract: LLM down" in result["errors"]


def test_stream_yields_each_node_in_order(components):
    steps = claims_graph.stream_supervisor_graph("text", llm_enabled=False, auto_accept=True)

    nodes = [name for step in steps for name in step]

    assert [n for n in nodes if n != "supervisor"] == PHASES


async def test_astream_yields_each_node_in_order(components):
    nodes = [
        name
        async for step in claims_graph.astream_supervisor_graph(
            "text", llm_enabled=False, auto_accept=True
        )
        for name in step
    ]

    assert [n for n in nodes if n != "supervisor"] == PHASES
