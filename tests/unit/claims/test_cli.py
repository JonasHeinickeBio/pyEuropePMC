"""Tests for the interactive claim CLI."""

from unittest.mock import patch

import pytest

from pyeuropepmc.claims.cli import _get_user_decisions
from pyeuropepmc.claims.models import Claim, ClaimSet

pytest.importorskip("rich")


def test_interactive_summary_table_renders_total_row(capsys: pytest.CaptureFixture[str]) -> None:
    claim = Claim(id="c1", text="A claim.", original_text="A claim.")
    claim_set = ClaimSet(source_text="A claim.", claims=[claim])

    with patch("pyeuropepmc.claims.cli.Confirm.ask", return_value=True):
        decisions = _get_user_decisions(claim_set)

    assert decisions == {"c1": True}
    assert "Total" in capsys.readouterr().out
