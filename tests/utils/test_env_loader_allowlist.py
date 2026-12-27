"""Which variables a ``.env`` file may set, depending on where it was found."""

import os
from pathlib import Path
import runpy

import pytest

from pyeuropepmc.utils import env_loader

RESTRICTED = (
    "HTTPS_PROXY",
    "REQUESTS_CA_BUNDLE",
    "OPENAI_BASE_URL",
    "PYEUROPEPMC_MCP_HOST",
)
ALLOWED = ("OPENAI_API_KEY", "UNPAYWALL_EMAIL")


@pytest.fixture(autouse=True)
def root(tmp_path, monkeypatch):
    """Run each test against a throwaway environment, home and directory tree."""
    root = tmp_path.resolve()
    (root / "home").mkdir()
    (root / "project").mkdir()

    monkeypatch.setattr(os, "environ", os.environ.copy())
    for name in (*RESTRICTED, *ALLOWED):
        os.environ.pop(name, None)
    monkeypatch.setenv("HOME", str(root / "home"))
    monkeypatch.setenv("USERPROFILE", str(root / "home"))
    monkeypatch.chdir(root / "project")
    monkeypatch.setattr(env_loader, "_ENV_LOADED", False)

    # The parent walk goes up to "/", so hide any real .env above tmp_path.
    real_is_file = Path.is_file
    monkeypatch.setattr(
        Path, "is_file", lambda self: self.is_relative_to(root) and real_is_file(self)
    )
    return root


def write_env(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    lines = [f"{name}=dummy" for name in (*RESTRICTED, *ALLOWED)]
    (directory / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.mark.parametrize("where", ["project", "."])
@pytest.mark.parametrize("overwrite", [False, True])
def test_directory_env_file_sets_only_allowed_variables(root, caplog, where, overwrite):
    write_env(root / where)

    assert env_loader.load_env(overwrite=overwrite) is True

    assert {name: os.environ.get(name) for name in ALLOWED} == dict.fromkeys(ALLOWED, "dummy")
    assert [name for name in RESTRICTED if name in os.environ] == []
    assert "HTTPS_PROXY" in caplog.text
    assert "dummy" not in caplog.text


def test_directory_env_file_cannot_unset_a_restricted_variable(root):
    os.environ["HTTPS_PROXY"] = "from-shell"
    (root / "project" / ".env").write_text("HTTPS_PROXY=\n", encoding="utf-8")

    env_loader.load_env(overwrite=True)

    assert os.environ["HTTPS_PROXY"] == "from-shell"


def test_user_config_env_file_sets_any_variable(root):
    write_env(root / "home" / ".config" / "pyeuropepmc")

    assert env_loader.load_env() is True

    for name in (*RESTRICTED, *ALLOWED):
        assert os.environ[name] == "dummy"


def serve_from_cli():
    from typer.testing import CliRunner

    from pyeuropepmc.cli.claim import claim_app

    result = CliRunner().invoke(claim_app, ["serve"])
    assert result.exit_code == 0, result.output


def serve_as_module():
    runpy.run_module("pyeuropepmc.ui.app", run_name="__main__")


@pytest.mark.parametrize("serve", [serve_from_cli, serve_as_module])
def test_web_interface_applies_the_same_rules(root, monkeypatch, serve):
    pytest.importorskip("flask")
    pytest.importorskip("langgraph")
    serving = pytest.importorskip("werkzeug.serving")
    started = []
    monkeypatch.setattr(serving, "run_simple", lambda *args, **kwargs: started.append(args))
    monkeypatch.delenv("FLASK_RUN_FROM_CLI", raising=False)
    write_env(root / "project")

    serve()

    assert len(started) == 1
    assert [name for name in RESTRICTED if name in os.environ] == []
