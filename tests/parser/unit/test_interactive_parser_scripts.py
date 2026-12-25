"""The manual parser scripts in tests/parser/functional only use parsers that exist."""

import io
from pathlib import Path
import runpy

import pytest

FUNCTIONAL = Path(__file__).parents[1] / "functional"


@pytest.mark.parametrize(
    "script", ["interactive_fixture_parser_test.py", "interactive_parser_test.py"]
)
def test_script_reaches_parser_menu(script, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    # the fixture script asks for a file first, then both ask for a parser
    answers = iter(["1", "0"] if "fixture" in script else ["0"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(answers))

    runpy.run_path(str(FUNCTIONAL / script), run_name="__main__")

    assert "Invalid choice." in capsys.readouterr().out
