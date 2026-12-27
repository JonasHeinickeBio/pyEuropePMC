"""The Hugging Face download fetches the files named by the dataset's ``filename_glob``."""

from fnmatch import fnmatch
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from pyeuropepmc.benchmark.dataset import BenchmarkDataset

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("name", "wanted", "excluded"),
    [
        ("PLOS_1000", "a/a.xml", "a/a.pdf"),
        ("PMC_sample_1943", "a/a.nxml", "a/a.pdfx.xml"),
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
    monkeypatch.setitem(sys.modules, "dotenv", None)

    target = BenchmarkDataset(name, data_dir=tmp_path).download()

    assert (target / wanted).is_file()
    assert not (target / excluded).exists()
