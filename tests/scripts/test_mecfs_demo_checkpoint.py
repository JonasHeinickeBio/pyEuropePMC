"""Checkpoint cache handling of the ME/CFS KG readiness example."""

import importlib.util
from pathlib import Path
import sys

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "examples"
    / "07-advanced"
    / "04-mecfs-kg-readiness-demo.py"
)


@pytest.fixture
def demo(monkeypatch):
    spec = importlib.util.spec_from_file_location("mecfs_demo_example", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


def test_clear_removes_only_the_checkpoint_file(demo, tmp_path):
    other = tmp_path / "notes.txt"
    other.write_text("keep")
    manager = demo.CheckpointManager(tmp_path)
    manager.checkpoint_file.write_text("{}")

    manager.clear()

    assert not manager.checkpoint_file.exists()
    assert other.read_text() == "keep"


def test_clear_without_a_cache_directory(demo, tmp_path):
    demo.CheckpointManager(tmp_path / "missing").clear()

    assert not (tmp_path / "missing").exists()


def test_empty_cache_dir_disables_caching(demo):
    args = demo.build_arg_parser().parse_args(["--cache-dir", ""])

    assert args.cache_dir is None
