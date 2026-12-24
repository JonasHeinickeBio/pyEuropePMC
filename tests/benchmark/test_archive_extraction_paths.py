"""Archive members must stay inside the target directory, also next to a similarly named one."""

import io
import tarfile
import zipfile

import pytest

from pyeuropepmc.benchmark import dataset
from pyeuropepmc.benchmark.dataset import _extract_archive
from pyeuropepmc.core.exceptions import ValidationError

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


def _tar(path, *members):
    """Write a tar with ``(name, type, linkname)`` members; regular files hold ``x``."""
    with tarfile.open(path, "w") as tf:
        for name, kind, linkname in members:
            info = tarfile.TarInfo(name)
            info.type = kind
            info.mode = 0o755
            info.linkname = linkname
            info.size = 1 if kind == tarfile.REGTYPE else 0
            tf.addfile(info, io.BytesIO(b"x") if info.size else None)


@pytest.fixture(params=["data_filter", "no_data_filter"])
def tar_support(request, monkeypatch):
    """Run with the interpreter's ``data`` filter and as on a Python without it."""
    if request.param == "no_data_filter":
        monkeypatch.delattr(tarfile, "data_filter", raising=False)


@pytest.mark.parametrize(
    "members",
    [
        [("../bench_evil/x.txt", tarfile.REGTYPE, "")],
        [("/bench_evil/x.txt", tarfile.REGTYPE, "")],
        [("out", tarfile.SYMTYPE, "..")],
        [("out", tarfile.LNKTYPE, "../x.txt")],
        [("here", tarfile.SYMTYPE, "."), ("out", tarfile.SYMTYPE, "here/..")],
        [("here", tarfile.SYMTYPE, "."), ("here/x.txt", tarfile.REGTYPE, "")],
        [("d/s", tarfile.SYMTYPE, ".."), ("h", tarfile.LNKTYPE, "d/s")],
        [("pipe", tarfile.FIFOTYPE, "")],
    ],
)
def test_unsafe_tar_member_is_refused_and_nothing_is_extracted(tmp_path, tar_support, members):
    target = tmp_path / "bench"
    target.mkdir()
    archive = tmp_path / "data.tar"
    _tar(archive, ("ok.txt", tarfile.REGTYPE, ""), *members)

    with pytest.raises(ValidationError, match="Refusing to extract"):
        _extract_archive(archive, target)

    assert list(target.iterdir()) == []


def test_tar_members_inside_the_target_are_extracted(tmp_path, tar_support):
    target = tmp_path / "bench"
    target.mkdir()
    archive = tmp_path / "data.tar"
    _tar(
        archive,
        ("sub", tarfile.DIRTYPE, ""),
        ("sub/x.txt", tarfile.REGTYPE, ""),
        ("sub/link.txt", tarfile.SYMTYPE, "x.txt"),
        ("hard.txt", tarfile.LNKTYPE, "sub/x.txt"),
    )

    _extract_archive(archive, target)

    assert (target / "sub" / "link.txt").read_text() == "x"
    assert (target / "hard.txt").read_text() == "x"


def test_refused_archive_is_reported_by_the_http_download(tmp_path, monkeypatch):
    archive = tmp_path / "data.tar"
    _tar(archive, ("out", tarfile.SYMTYPE, ".."))
    target = tmp_path / "bench"
    target.mkdir()
    monkeypatch.setattr(
        dataset, "_http_download_requests", lambda *args: _extract_archive(archive, target)
    )

    with pytest.raises(ValidationError, match="Refusing to extract"):
        dataset._try_http_download("https://example.org/data.tar", target, "data")
