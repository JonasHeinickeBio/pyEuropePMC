"""``fulltext_index_query`` opens index files only inside the default index directory."""

import asyncio
from unittest.mock import MagicMock

import pytest

from pyeuropepmc.features.fulltext import index as index_module
from pyeuropepmc.mcp import server as srv
from pyeuropepmc.mcp.server import ToolError


@pytest.fixture
def index_dir(tmp_path, monkeypatch):
    directory = tmp_path.resolve() / "index-dir"
    directory.mkdir()
    monkeypatch.setattr(index_module, "_DEFAULT_INDEX_PATH", str(directory / "fts_index.db"))
    return directory


@pytest.fixture
def opened(monkeypatch):
    idx = MagicMock()
    idx.search.return_value = []
    idx.stats.return_value = {}
    cls = MagicMock(return_value=idx)
    monkeypatch.setattr(srv, "FTS_AVAILABLE", True)
    monkeypatch.setattr(srv, "FullTextIndex", cls)
    return cls


def query(index_path):
    return asyncio.run(srv.fulltext_index_query(query="x", index_path=index_path))


@pytest.mark.parametrize("name", ["{dir}/../other.db", "{dir}/link/other.db", "other.db"])
def test_path_outside_the_index_directory_is_refused(index_dir, opened, monkeypatch, name):
    (index_dir / "link").symlink_to(index_dir.parent, target_is_directory=True)
    monkeypatch.chdir(index_dir.parent)

    with pytest.raises(ToolError, match="index_path"):
        query(name.format(dir=index_dir))

    opened.assert_not_called()


@pytest.mark.parametrize("name", ["mine.db", "sub/mine.db"])
def test_path_inside_the_index_directory_is_opened(index_dir, opened, name):
    query(str(index_dir / name))

    opened.assert_called_once_with(db_path=str(index_dir / name))


def test_in_memory_index_is_opened(index_dir, opened):
    query(":memory:")

    opened.assert_called_once_with(db_path=":memory:")
