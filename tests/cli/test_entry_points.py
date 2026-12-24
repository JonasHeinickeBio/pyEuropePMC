"""``python -m pyeuropepmc`` and ``python -m pyeuropepmc.cli``.

``--help`` for the app and its subcommands is covered in tests/test_main.py.
"""

from __future__ import annotations

import os
from pathlib import Path
import runpy
import subprocess
import sys

import pytest

from pyeuropepmc.utils.dependencies import is_dependency_available

pytestmark = pytest.mark.skipif(not is_dependency_available("typer"), reason="needs typer")

SRC = Path(__file__).resolve().parents[2] / "src"


def run_module(cwd, *args, module="pyeuropepmc"):
    # cwd is a temporary directory so that no .env file is picked up from it
    return subprocess.run(
        [sys.executable, "-m", module, *args],
        capture_output=True,
        text=True,
        cwd=cwd,
        env={**os.environ, "PYTHONPATH": str(SRC)},
        timeout=60,
    )


def test_benchmark_list_datasets(tmp_path):
    result = run_module(tmp_path, "benchmark", "list-datasets")

    assert result.returncode == 0, result.stderr
    assert "PMC_sample_1943" in result.stdout


def test_invalid_path_exit_code(tmp_path):
    result = run_module(tmp_path, "benchmark", "run-file", "missing.xml")

    assert result.returncode == 1, result.stderr
    assert "File not found: missing.xml" in result.stdout


def test_unknown_command_exit_code(tmp_path):
    result = run_module(tmp_path, "benchmark", "no-such-command", module="pyeuropepmc.cli")

    assert result.returncode == 2
    assert "no-such-command" in result.stderr


@pytest.mark.xfail(strict=True, reason="the CLI has no --version option")
def test_version(tmp_path):
    from pyeuropepmc import __version__

    result = run_module(tmp_path, "--version")

    assert result.returncode == 0, result.stderr
    assert __version__ in result.stdout


# The subprocess tests above do not count towards coverage, so run both
# __main__ modules in this process as well.
@pytest.mark.parametrize("module", ["pyeuropepmc", "pyeuropepmc.cli"])
def test_main_module_runs_the_app(module, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["pyeuropepmc", "benchmark", "list-datasets"])

    with pytest.raises(SystemExit) as exit_info:
        runpy.run_module(module, run_name="__main__")

    assert exit_info.value.code == 0
    assert "Known Benchmark Datasets" in capsys.readouterr().out
