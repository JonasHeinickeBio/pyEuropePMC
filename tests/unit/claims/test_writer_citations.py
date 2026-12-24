"""Citation markers in the written text point at the matching bibliography entry."""

from unittest.mock import MagicMock

import pytest

from pyeuropepmc.claims.models import Claim, ClaimEvidence, ClaimSet, Verdict
from pyeuropepmc.claims.writer import ClaimWriter


def _evidence(source, title, text="snippet"):
    return ClaimEvidence(text=text, paper_title=title, authors="A", source=source)


def _claim(claim_id, sentence, *evidence):
    return Claim(
        id=claim_id,
        text=sentence,
        original_text=sentence,
        verdict=Verdict.SUPPORTED,
        evidence=list(evidence),
    )


def _claim_set(*claims):
    return ClaimSet(source_text=" ".join(c.original_text for c in claims), claims=list(claims))


@pytest.mark.parametrize("sources", [("1", "2", "3"), ("", "", "")])
def test_ids_are_unique_and_match_inline_citations(sources):
    first, second, third = (_evidence(s, t) for s, t in zip(sources, ("A", "B", "C"), strict=True))
    claim_set = _claim_set(
        _claim("c1", "One.", first, second),
        _claim("c2", "Two.", third),
    )

    report = ClaimWriter(llm_enabled=False).write_report(claim_set.source_text, claim_set)

    assert [(b["id"], b["title"]) for b in report.bibliography] == [
        ("ref1", "A"),
        ("ref2", "B"),
        ("ref3", "C"),
    ]
    assert report.improved_text == "One. [ref1] Two. [ref3]"


def test_entry_lists_every_claim_that_cites_the_paper():
    claim_set = _claim_set(
        _claim("c1", "One.", _evidence("1", "A", "first passage")),
        _claim("c2", "Two.", _evidence("1", "A", "second passage")),
    )

    report = ClaimWriter(llm_enabled=False).write_report(claim_set.source_text, claim_set)

    assert [b["claims"] for b in report.bibliography] == [["c1", "c2"]]


def test_llm_prompt_cites_each_claim_with_its_own_reference():
    client = MagicMock(enabled=True)
    client.generate.return_value = "rewritten"
    claim_set = _claim_set(
        _claim("c1", "One.", _evidence("1", "A")),
        _claim("c2", "Two.", _evidence("2", "B")),
    )

    ClaimWriter(llm_client=client).write_report(claim_set.source_text, claim_set)

    prompt = client.generate.call_args.args[0]
    assert "Two.\n  Verdict: supported\n  Evidence: [ref2]\n" in prompt
