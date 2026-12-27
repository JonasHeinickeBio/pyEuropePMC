"""Example scripts resolve repository paths from their own location."""

import importlib.util
from pathlib import Path
import sys
from unittest.mock import MagicMock

import pytest

REPO = Path(__file__).resolve().parents[2]

SRC_BOOTSTRAPS = [
    "examples/06-caching/01-basic-caching.py",
    "examples/06-caching/02-advanced-cache-demo.py",
    "examples/10-rdf-mapping/kg_structure_demo.py",
    "examples/analyze_xml_elements.py",
    "examples/scripts/check_fields.py",
]


def _load(script, monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec = importlib.util.spec_from_file_location("path_test_example", REPO / script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("script", SRC_BOOTSTRAPS)
def test_sys_path_entry_is_the_repo_src(script, monkeypatch):
    _load(script, monkeypatch)

    assert Path(sys.path[0]) == REPO / "src"


@pytest.mark.parametrize(
    "script",
    [
        "examples/04-fulltext-parser/simple-demo.py",
        "examples/07-advanced-parsing/03-schema-coverage.py",
    ],
)
def test_parser_demo_finds_its_fixture(script, monkeypatch, tmp_path, capsys):
    module = _load(script, monkeypatch)
    monkeypatch.chdir(tmp_path)

    module.main()

    assert "file not found" not in capsys.readouterr().out


def test_kg_structure_demo_loads_the_fixture_from_any_directory(monkeypatch, tmp_path):
    module = _load("examples/10-rdf-mapping/kg_structure_demo.py", monkeypatch)
    monkeypatch.chdir(tmp_path)

    fixture = REPO / "tests" / "fixtures" / "fulltext_downloads" / "PMC3359999.xml"

    assert module.load_sample_xml() == fixture.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "script",
    [
        "examples/04-fulltext-parser/demo.py",
        "examples/05-ftp-downloader/bulk-xml-demo.py",
    ],
)
def test_demo_downloads_below_its_own_folder(script, monkeypatch, tmp_path):
    # Run a copy so the download directory is created in tmp_path, not in the repository.
    folder = tmp_path / "example"
    folder.mkdir()
    copy = folder / Path(script).name
    copy.write_bytes((REPO / script).read_bytes())
    module = _load(copy, monkeypatch)
    client = MagicMock()
    client.__enter__.return_value = client
    client.download_xml_by_pmcid.return_value = None
    client.download_xml_by_pmcid_bulk.return_value = None
    client._determine_bulk_archive_range.return_value = None
    monkeypatch.setattr(module, "FullTextClient", lambda: client)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)

    module.main()

    calls = client.download_xml_by_pmcid.call_args_list
    calls += client.download_xml_by_pmcid_bulk.call_args_list
    assert calls
    assert {call.args[1].parent for call in calls} == {folder / "downloads"}
    assert (folder / "downloads").is_dir()
    assert list(cwd.iterdir()) == []
