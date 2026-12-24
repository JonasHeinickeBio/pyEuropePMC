"""download() fails when a backend leaves no article files behind."""

from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from pyeuropepmc.benchmark import dataset as dataset_module
from pyeuropepmc.benchmark.dataset import BenchmarkDataset

pytestmark = pytest.mark.unit


def test_empty_hugging_face_snapshot_is_a_failed_download(tmp_path, monkeypatch):
    monkeypatch.setitem(
        sys.modules,
        "huggingface_hub",
        SimpleNamespace(snapshot_download=lambda *, local_dir, **kwargs: local_dir),
    )
    # Keeps the download from reading a .env file into the test process.
    monkeypatch.setitem(sys.modules, "dotenv", None)
    monkeypatch.setattr(dataset_module, "_try_http_download", lambda *a, **k: False)

    with pytest.raises(ConnectionError):
        BenchmarkDataset("PMC_sample_1943", data_dir=tmp_path).download()


def test_index_only_fallback_is_a_failed_download(tmp_path, monkeypatch):
    monkeypatch.setitem(
        sys.modules,
        "datasets",
        SimpleNamespace(load_dataset=lambda *a, **k: [{"pmcid": "PMC1", "path": "a.nxml"}]),
    )

    assert dataset_module._try_huggingface_load_dataset("PMC_sample_1943", tmp_path) is False


def test_http_download_of_a_non_archive_fails_and_leaves_no_file(tmp_path, monkeypatch):
    response = SimpleNamespace(
        headers={},
        raise_for_status=lambda: None,
        iter_content=lambda chunk_size: [b"<!DOCTYPE html>"],
    )
    monkeypatch.setattr("requests.get", lambda *a, **k: response)
    monkeypatch.setattr(
        "urllib.request.urlretrieve",
        lambda url, path: Path(path).write_text("<!DOCTYPE html>"),
    )

    result = dataset_module._try_http_download("https://example.org/page", tmp_path, "sample")

    assert result is False
    assert list(tmp_path.iterdir()) == []
