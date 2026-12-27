"""Tests for ``.env`` discovery and loading in ``pyeuropepmc.utils.env_loader``."""

import os
from pathlib import Path

import pytest

from pyeuropepmc.utils import env_loader

KEY = "PYEPMC_ENVTEST_KEY"
OTHER = "PYEPMC_ENVTEST_OTHER"


@pytest.fixture(autouse=True)
def root(tmp_path, monkeypatch):
    """Run each test against a throwaway environment, home and directory tree."""
    root = tmp_path.resolve()
    (root / "home").mkdir()
    (root / "project").mkdir()

    monkeypatch.setattr(os, "environ", os.environ.copy())
    os.environ.pop(KEY, None)
    os.environ.pop(OTHER, None)
    monkeypatch.setenv("HOME", str(root / "home"))
    monkeypatch.setenv("USERPROFILE", str(root / "home"))
    monkeypatch.chdir(root / "project")
    monkeypatch.setattr(env_loader, "_ENV_LOADED", False)
    # A project .env sets allow-listed names only; test_env_loader_allowlist.py covers that.
    monkeypatch.setattr(
        env_loader, "_DIRECTORY_ENV_KEYS", env_loader._DIRECTORY_ENV_KEYS | {KEY, OTHER}
    )

    # The parent walk goes up to "/", so hide any real .env above tmp_path.
    real_is_file = Path.is_file
    monkeypatch.setattr(
        Path, "is_file", lambda self: self.is_relative_to(root) and real_is_file(self)
    )
    return root


def write_env(directory: Path, content: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / ".env"
    path.write_text(content, encoding="utf-8")
    return path


def config_dir(root: Path) -> Path:
    return root / "home" / ".config" / "pyeuropepmc"


def test_loads_env_from_current_directory(root):
    write_env(root / "project", f"{KEY}=cwd\n")

    assert env_loader.load_env() is True
    assert os.environ[KEY] == "cwd"


def test_loads_env_from_ancestor_directory(root, monkeypatch):
    nested = root / "project" / "a" / "b"
    nested.mkdir(parents=True)
    monkeypatch.chdir(nested)
    write_env(root / "project", f"{KEY}=ancestor\n")

    assert env_loader.load_env() is True
    assert os.environ[KEY] == "ancestor"


def test_falls_back_to_user_config_directory(root):
    write_env(config_dir(root), f"{KEY}=config\n")

    assert env_loader.load_env() is True
    assert os.environ[KEY] == "config"


def test_current_directory_wins_and_only_one_file_is_loaded(root):
    expected = write_env(root / "project", f"{KEY}=cwd\n")
    write_env(root, f"{KEY}=parent\n{OTHER}=parent\n")
    write_env(config_dir(root), f"{OTHER}=config\n")

    assert env_loader._find_env_file() == expected
    env_loader.load_env()
    assert os.environ[KEY] == "cwd"
    assert OTHER not in os.environ


def test_nearest_parent_wins_over_farther_parent_and_config(root, monkeypatch):
    nested = root / "project" / "a"
    nested.mkdir()
    monkeypatch.chdir(nested)
    expected = write_env(root / "project", f"{KEY}=near\n")
    write_env(root, f"{KEY}=far\n")
    write_env(config_dir(root), f"{KEY}=config\n")

    assert env_loader._find_env_file() == expected


def test_directory_named_env_is_skipped(root):
    (root / "project" / ".env").mkdir()
    expected = write_env(config_dir(root), f"{KEY}=config\n")

    assert env_loader._find_env_file() == expected


def test_missing_file_returns_false_and_can_be_retried(root):
    before = dict(os.environ)

    assert env_loader.load_env() is False
    assert dict(os.environ) == before

    write_env(root / "project", f"{KEY}=later\n")
    assert env_loader.load_env() is True
    assert os.environ[KEY] == "later"


def test_second_call_does_not_reload(root):
    path = write_env(root / "project", f"{KEY}=first\n")
    env_loader.load_env()
    path.write_text(f"{KEY}=second\n", encoding="utf-8")

    assert env_loader.load_env(overwrite=True) is True
    assert os.environ[KEY] == "first"


@pytest.mark.parametrize(("overwrite", "expected"), [(False, "shell"), (True, "file")])
def test_already_set_variable(root, overwrite, expected):
    os.environ[KEY] = "shell"
    write_env(root / "project", f"{KEY}=file\n{OTHER}=file\n")

    env_loader.load_env(overwrite=overwrite)

    assert os.environ[KEY] == expected
    assert os.environ[OTHER] == "file"


@pytest.mark.xfail(
    strict=True,
    reason="an empty value in .env removes a variable that is already set, "
    "even with overwrite=False",
)
def test_empty_value_keeps_already_set_variable(root):
    os.environ[KEY] = "shell"
    write_env(root / "project", f"{KEY}=\n")

    env_loader.load_env()

    assert os.environ.get(KEY) == "shell"


@pytest.mark.parametrize("line", [f"{KEY}=", f'{KEY}=""', f"{KEY}=''"])
def test_empty_value_does_not_define_variable(root, line):
    write_env(root / "project", f"{line}\n")

    env_loader.load_env()

    assert KEY not in os.environ


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  spaced  ", "spaced"),
        ('"double quoted"', "double quoted"),
        ("'single quoted'", "single quoted"),
        ('" padded "', " padded "),
        ("a=b=c", "a=b=c"),
        ('"unterminated', '"unterminated'),
        ("\"mismatched'", "\"mismatched'"),
        ('"', '"'),
        ("value # not a comment", "value # not a comment"),
    ],
)
def test_value_parsing(root, raw, expected):
    write_env(root / "project", f"  {KEY} = {raw}\n")

    env_loader.load_env()

    assert os.environ[KEY] == expected


def test_malformed_lines_are_skipped_and_valid_lines_still_load(root):
    write_env(
        root / "project",
        f"# {OTHER}=commented\n\nnot an assignment\n{OTHER}\n=no key\n{KEY}=ok\n",
    )
    before = set(os.environ)

    assert env_loader.load_env() is True
    assert set(os.environ) - before == {KEY}


def test_export_prefix_becomes_part_of_the_name(root):
    # Read from the user file: a project file ignores the name "export KEY".
    write_env(config_dir(root), f"export {KEY}=value\n")

    env_loader.load_env()

    assert os.environ[f"export {KEY}"] == "value"
    assert KEY not in os.environ


def test_undecodable_file_raises(root):
    # 0x81 is invalid in UTF-8 and unassigned in cp1252, the usual Windows default.
    (root / "project" / ".env").write_bytes(b"\x81\n")

    with pytest.raises(UnicodeDecodeError):
        env_loader.load_env()

    assert env_loader._ENV_LOADED is False
