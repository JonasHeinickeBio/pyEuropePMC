"""The keyword fallback of ClaimVerifier._parse_verdict must not read negations as support."""

from unittest.mock import MagicMock

import pytest

from pyeuropepmc.claims.models import Verdict
from pyeuropepmc.claims.verifier import ClaimVerifier

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("llm_output", "expected"),
    [
        ("The evidence is unsupported by any study.", Verdict.INSUFFICIENT_EVIDENCE),
        ("The claim is not supported by the papers.", Verdict.INSUFFICIENT_EVIDENCE),
        ("The claim is partially supported.", Verdict.PARTIALLY_SUPPORTED),
        ("The claim is supported by three trials.", Verdict.SUPPORTED),
        ("The claim is refuted by the data.", Verdict.REFUTED),
    ],
)
def test_plain_text_verdicts(llm_output, expected):
    verifier = ClaimVerifier(llm_client=MagicMock())

    verdict, _ = verifier._parse_verdict(llm_output)

    assert verdict == expected
