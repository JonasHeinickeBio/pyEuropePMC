"""The Hugging Face download: files named by ``filename_glob``, token read through ``load_env``."""

from fnmatch import fnmatch
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from pyeuropepmc.benchmark.dataset import BenchmarkDataset
from pyeuropepmc.utils import env_loader

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("name", "wanted", "excluded"),
    [
        ("PLOS_1000", "a/a.xml", "a/a.pdf"),
        ("PMC_sample_1943", "a/a.nxml", "a/a.pdfx.xml"),
        ("eLife_984", "a/a.xml", "a/a.pdf"),
        ("biorxiv-10k-test-2000", "a/a.xml", "a/a.pdf"),
    ],
)
def test_snapshot_download_follows_filename_glob(tmp_path, monkeypatch, name, wanted, excluded):
    repo_files = [f"{name}/{wanted}", f"{name}/{excluded}"]

    def snapshot_download(*, local_dir, allow_patterns, **kwargs):
        for repo_file in repo_files:
            if any(fnmatch(repo_file, pattern) for pattern in allow_patterns):
                dest = Path(local_dir) / repo_file
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text("x")
        return local_dir

    monkeypatch.setitem(
        sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=snapshot_download)
    )
    # Keeps the download from reading a .env file into the test process.
    monkeypatch.setattr(env_loader, "_ENV_LOADED", True)

    target = BenchmarkDataset(name, data_dir=tmp_path).download()

    assert (target / wanted).is_file()
    assert not (target / excluded).exists()


@pytest.mark.parametrize("variable", ["HUGGINGFACE_API_KEY", "HF_TOKEN"])
def test_token_from_env_file_reaches_snapshot_download(tmp_path, monkeypatch, variable):
    for name in ("HUGGINGFACE_API_KEY", "HF_TOKEN"):
        # setenv first, so that monkeypatch removes what load_env sets
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    (tmp_path / ".env").write_text(f"{variable}=test-token\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(env_loader, "_ENV_LOADED", False)
    tokens = []

    def snapshot_download(*, local_dir, token, **kwargs):
        tokens.append(token)
        # A download without article files counts as failed.
        article = Path(local_dir) / "PLOS_1000" / "a" / "a.xml"
        article.parent.mkdir(parents=True)
        article.write_text("x")
        return local_dir

    monkeypatch.setitem(
        sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=snapshot_download)
    )

    BenchmarkDataset("PLOS_1000", data_dir=tmp_path / "data").download()

    assert tokens == ["test-token"]
