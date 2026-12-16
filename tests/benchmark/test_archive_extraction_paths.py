"""Archive members must stay inside the target directory, also next to a similarly named one."""

import zipfile

import pytest

from pyeuropepmc.benchmark.dataset import _extract_archive

pytestmark = pytest.mark.unit


def test_zip_member_in_a_sibling_directory_with_the_same_prefix_is_refused(tmp_path):
    target = tmp_path / "bench"
    target.mkdir()
    archive = tmp_path / "data.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../bench_evil/x.txt", "x")

    with pytest.raises(ValueError, match="escapes target directory"):
        _extract_archive(archive, target)

    assert not (tmp_path / "bench_evil").exists()


def test_zip_member_inside_the_target_is_extracted(tmp_path):
    target = tmp_path / "bench"
    target.mkdir()
    archive = tmp_path / "data.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("sub/x.txt", "x")

    _extract_archive(archive, target)

    assert (target / "sub" / "x.txt").read_text() == "x"
