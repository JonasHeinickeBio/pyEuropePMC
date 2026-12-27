"""State transitions of the claim workflow nodes, with mocked claim components."""

from unittest.mock import MagicMock

import pytest

from pyeuropepmc.agentic.langgraph.nodes import (
    make_extract_node,
    make_parallel_verify_node,
    make_review_node,
    make_verify_node,
    make_write_node,
)
from pyeuropepmc.agentic.langgraph.state import create_initial_state
from pyeuropepmc.claims.models import (
    Claim,
    ClaimEvidence,
    ClaimReport,
    ClaimSet,
    Verdict,
)

SOURCE = "Drug A lowers blood pressure. Drug B does not."


def _claim(claim_id: str, **kwargs) -> Claim:
    return Claim(id=claim_id, text=f"text {claim_id}", original_text=claim_id, **kwargs)


def _evidence() -> ClaimEvidence:
    return ClaimEvidence(
        text="Lowered by 10 mmHg.", paper_title="A trial", authors="Doe J", source="123"
    )


def _state(**updates):
    state = create_initial_state(SOURCE)
    state.update(updates)
    return state


def _support(claim: Claim) -> Claim:
    claim.verdict = Verdict.SUPPORTED
    claim.evidence = [_evidence()]
    return claim


def _messages(update):
    return [(m["agent"], m["target"], m["action"]) for m in update["agent_messages"]]


# extract


def test_extract_node_serialises_claims():
    extractor = MagicMock()
    extractor.extract.return_value = ClaimSet(source_text=SOURCE, claims=[_claim("c1")])

    update = make_extract_node(extractor)(_state())

    extractor.extract.assert_called_once_with(SOURCE)
    assert update["claims_raw"] == [_claim("c1").to_dict()]
    assert update["extraction_complete"] is True
    assert update["current_node"] == "extract"
    assert "errors" not in update
    assert _messages(update) == [("extract", "supervisor", "complete")]
    assert update["agent_messages"][0]["payload"] == {"claims_count": 1}


def test_extract_node_rejects_empty_text_without_calling_extractor():
    extractor = MagicMock()

    update = make_extract_node(extractor)(_state(source_text=""))

    extractor.extract.assert_not_called()
    assert update["extraction_complete"] is False
    assert update["errors"] == ["extract: No source text provided"]
    assert _messages(update) == [("extract", "supervisor", "failed")]


# verify (sequential and parallel)


def _sequential_verifier() -> MagicMock:
    verifier = MagicMock()

    def verify_claim_set(claim_set):
        for claim in claim_set.claims:
            _support(claim)
        return claim_set

    verifier.verify_claim_set.side_effect = verify_claim_set
    return verifier


def _parallel_verifier() -> MagicMock:
    verifier = MagicMock()
    verifier.verify_claim.side_effect = _support
    return verifier


VERIFY_NODES = [
    pytest.param(make_verify_node, _sequential_verifier, id="sequential"),
    pytest.param(make_parallel_verify_node, _parallel_verifier, id="parallel"),
]


@pytest.mark.parametrize(("factory", "verifier_factory"), VERIFY_NODES)
def test_verify_node_keeps_evidence_and_claim_order(factory, verifier_factory):
    claims_raw = [_claim(f"c{i}").to_dict() for i in range(5)]

    update = factory(verifier_factory())(_state(claims_raw=claims_raw))

    verified = update["verified_claims"]
    assert [c["id"] for c in verified] == ["c0", "c1", "c2", "c3", "c4"]
    assert all(c["verdict"] == "supported" for c in verified)
    assert verified[0]["evidence"] == [_evidence().to_dict()]
    assert update["verification_summary"]["total"] == 5
    assert update["verification_summary"]["supported"] == 5
    assert update["verification_complete"] is True
    assert update["agent_messages"][0]["payload"] == {"verified_count": 5}


@pytest.mark.parametrize(("factory", "verifier_factory"), VERIFY_NODES)
def test_verify_node_skips_when_there_are_no_claims(factory, verifier_factory):
    verifier = verifier_factory()

    update = factory(verifier)(_state())

    assert verifier.mock_calls == []
    assert update["verification_complete"] is False
    assert update["warnings"] == ["No claims to verify"]
    assert _messages(update) == [("verify", "supervisor", "skipped")]


def test_parallel_verify_node_leaves_a_failed_claim_unchecked():
    verifier = MagicMock()

    def verify_claim(claim):
        if claim.id == "c2":
            raise RuntimeError("Europe PMC timeout")
        return _support(claim)

    verifier.verify_claim.side_effect = verify_claim
    claims_raw = [_claim("c1").to_dict(), _claim("c2").to_dict()]

    update = make_parallel_verify_node(verifier)(_state(claims_raw=claims_raw))

    assert [c["verdict"] for c in update["verified_claims"]] == ["supported", "not_checked"]
    assert update["verification_summary"]["not_checked"] == 1
    assert update["verification_complete"] is True


# review


def test_review_node_passes_evidence_to_reviewer():
    reviewer = MagicMock()
    reviewer.review_claim_set.return_value = {"overall_quality": "high"}
    verified = [_support(_claim("c1")).to_dict()]

    update = make_review_node(reviewer)(_state(verified_claims=verified))

    claim_set = reviewer.review_claim_set.call_args.args[0]
    assert claim_set.claims[0].evidence == [_evidence()]
    assert update["review"] == {"overall_quality": "high"}
    assert update["review_complete"] is True
    assert update["agent_messages"][0]["payload"] == {"quality": "high"}


def test_review_node_skips_when_nothing_was_verified():
    reviewer = MagicMock()

    update = make_review_node(reviewer)(_state())

    reviewer.review_claim_set.assert_not_called()
    assert update["review_complete"] is False
    assert update["warnings"] == ["No verified claims to review"]


# write


def test_write_node_passes_decisions_and_attaches_review_notes():
    report = ClaimReport(
        original_text=SOURCE, improved_text="better", bibliography=[{"id": "123"}]
    )
    writer = MagicMock()
    writer.write_report.return_value = report
    state = _state(
        verified_claims=[_support(_claim("c1")).to_dict()],
        user_decisions={"c1": True},
        bibliography_format="ris",
        review={"llm_review": "check the dose"},
    )

    update = make_write_node(writer)(state)

    kwargs = writer.write_report.call_args.kwargs
    assert kwargs["original_text"] == SOURCE
    assert kwargs["user_decisions"] == {"c1": True}
    assert kwargs["bibliography_format"] == "ris"
    assert kwargs["claim_set"].claims[0].evidence == [_evidence()]
    assert report.review_notes == "check the dose"
    assert update["improved_text"] == "better"
    assert update["bibliography"] == [{"id": "123"}]
    assert update["output_complete"] is True


def test_write_node_returns_source_text_when_there_are_no_claims():
    writer = MagicMock()

    update = make_write_node(writer)(_state())

    writer.write_report.assert_not_called()
    assert update["improved_text"] == SOURCE
    assert update["bibliography"] == []
    assert update["output_complete"] is False
    assert update["warnings"] == ["No claims to write"]


# component errors


@pytest.mark.parametrize(
    ("factory", "method", "state_updates", "agent", "flag"),
    [
        (make_extract_node, "extract", {}, "extract", "extraction_complete"),
        (
            make_verify_node,
            "verify_claim_set",
            {"claims_raw": [_claim("c1").to_dict()]},
            "verify",
            "verification_complete",
        ),
        (
            make_review_node,
            "review_claim_set",
            {"verified_claims": [_claim("c1").to_dict()]},
            "review",
            "review_complete",
        ),
        (
            make_write_node,
            "write_report",
            {"verified_claims": [_claim("c1").to_dict()]},
            "write",
            "output_complete",
        ),
    ],
)
def test_component_error_is_reported_in_state(factory, method, state_updates, agent, flag):
    component = MagicMock()
    getattr(component, method).side_effect = RuntimeError("service unavailable")

    update = factory(component)(_state(**state_updates))

    assert update[flag] is False
    assert update["errors"] == [f"{agent}: service unavailable"]
    assert _messages(update) == [(agent, "supervisor", "failed")]
    assert update["agent_messages"][0]["payload"] == {"error": "service unavailable"}


def test_parallel_verify_node_reports_unreadable_claim_data():
    verifier = MagicMock()

    update = make_parallel_verify_node(verifier)(_state(claims_raw=[{"id": "c1"}]))

    verifier.verify_claim.assert_not_called()
    assert update["verification_complete"] is False
    assert update["errors"][0].startswith("verify: ")
    assert _messages(update) == [("verify", "supervisor", "failed")]
