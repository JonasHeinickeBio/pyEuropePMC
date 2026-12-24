"""Claims without a supporting verdict are not written unless the user accepts them."""

import pytest

from pyeuropepmc.claims import cli
from pyeuropepmc.claims.models import Claim, ClaimEvidence, ClaimSet, Verdict
from pyeuropepmc.claims.writer import ClaimWriter


def _claim(verdict):
    evidence = ClaimEvidence(text="e", paper_title="P", authors="A", source="1")
    return Claim(
        id=verdict.value,
        text="t",
        original_text="t",
        verdict=verdict,
        evidence=[evidence],
    )


@pytest.mark.parametrize(("auto_accept", "rich"), [(True, True), (False, False)])
def test_non_interactive_decisions_accept_only_supported_claims(monkeypatch, auto_accept, rich):
    monkeypatch.setattr(cli, "RICH_AVAILABLE", rich)
    claim_set = ClaimSet(source_text="t", claims=[_claim(v) for v in Verdict])

    decisions = cli._get_user_decisions(claim_set, auto_accept=auto_accept)

    assert {claim_id for claim_id, accepted in decisions.items() if accepted} == {
        Verdict.SUPPORTED.value,
        Verdict.PARTIALLY_SUPPORTED.value,
    }


def test_writer_leaves_out_an_unchecked_claim_without_a_decision():
    claim_set = ClaimSet(source_text="t", claims=[_claim(Verdict.NOT_CHECKED)])
    writer = ClaimWriter(llm_enabled=False)

    assert writer.write_report("t", claim_set).improved_text == "t"
    accepted = writer.write_report("t", claim_set, user_decisions={"not_checked": True})
    assert accepted.improved_text == "t [ref1]"
