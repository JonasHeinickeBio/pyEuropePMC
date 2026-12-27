"""Who may own, and write to, the L2 directory."""

import os
from pathlib import Path
import stat
import tempfile

import pytest

from pyeuropepmc.cache.cache import DISKCACHE_AVAILABLE, CacheBackend, CacheConfig

pytestmark = pytest.mark.skipif(
    not (DISKCACHE_AVAILABLE and hasattr(os, "getuid")),
    reason="needs diskcache and POSIX ownership",
)


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@pytest.fixture
def default_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    return tmp_path / "pyeuropepmc_cache"


def _backend(**kwargs) -> CacheBackend:
    return CacheBackend(CacheConfig(enable_l2=True, **kwargs))


def test_the_default_directory_is_for_the_current_user_only(default_dir):
    backend = _backend()
    backend.close()
    assert _mode(default_dir) == 0o700


def test_an_open_directory_of_ones_own_is_closed_and_keeps_its_entries(default_dir):
    first = _backend()
    first.set("key", "value")
    first.close()
    default_dir.chmod(0o777)

    second = _backend()
    assert second.get("key") == "value"
    second.close()
    assert _mode(default_dir) == 0o700


def test_another_users_directory_is_not_opened(default_dir, monkeypatch):
    default_dir.mkdir()
    other = os.getuid() + 1
    monkeypatch.setattr(os, "getuid", lambda: other)
    backend = _backend()
    assert backend.l2_cache is None
    assert not (default_dir / "cache.db").exists()
    backend.set("key", "value")
    assert backend.get("key") == "value"
    backend.close()


def test_another_users_database_is_not_opened(default_dir, monkeypatch):
    _backend().close()
    real_lstat = Path.lstat

    def lstat(path):
        result = real_lstat(path)
        if path != default_dir / "cache.db":
            return result
        fields = list(result)
        fields[stat.ST_UID] += 1
        return os.stat_result(fields)

    monkeypatch.setattr(Path, "lstat", lstat)
    backend = _backend()
    assert backend.l2_cache is None
    backend.close()


def test_a_directory_the_caller_names_is_left_as_it_is(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o775)
    backend = _backend(cache_dir=shared)
    assert backend.l2_cache is not None
    backend.close()
    assert _mode(shared) == 0o775


def test_a_named_directory_everyone_can_write_to_is_not_opened(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o777)
    backend = _backend(cache_dir=shared)
    assert backend.l2_cache is None
    backend.close()
    assert _mode(shared) == 0o777


def test_another_users_named_directory_is_not_opened(tmp_path, monkeypatch):
    shared = tmp_path / "shared"
    shared.mkdir()
    other = os.getuid() + 1
    monkeypatch.setattr(os, "getuid", lambda: other)
    backend = _backend(cache_dir=shared)
    assert backend.l2_cache is None
    backend.close()
