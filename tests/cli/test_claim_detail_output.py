"""`claim verify` prints evidence whose relevance score is missing or null."""

import pytest

from pyeuropepmc.cli.claim import _print_claim_detail

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "evidence", [{"paper_title": "P"}, {"paper_title": "P", "relevance_score": None}]
)
def test_missing_relevance_score_does_not_raise(evidence, capsys):
    _print_claim_detail(1, {"text": "claim", "verdict": "supported", "evidence": [evidence]})

    assert "relevance: N/A" in capsys.readouterr().out


def test_relevance_score_is_shown_with_two_decimals(capsys):
    _print_claim_detail(
        1, {"text": "claim", "verdict": "supported", "evidence": [{"relevance_score": 0.5}]}
    )

    assert "relevance: 0.50" in capsys.readouterr().out
