"""Run the examples/12-zotero scripts against mocked Zotero and Europe PMC clients."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from unittest.mock import patch

import pytest

from pyeuropepmc.features.bibliography.models import Reference

EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "12-zotero"
MODULE = "pyeuropepmc.features.bibliography.zotero"
CREATED = {"successful": {"0": {"key": "ITEM0001", "data": {"collections": []}}}, "failed": {}}


def _load(name: str):
    spec = importlib.util.spec_from_file_location(
        f"zotero_example_{name}", EXAMPLES / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def library():
    """The pyzotero instance behind ZoteroClient, with DOI resolution stubbed."""
    ref = Reference(source="crossref", title="Thermometry", doi="10.1038/nature12373")
    with (
        patch(f"{MODULE}.ZOTERO_AVAILABLE", True),
        patch(f"{MODULE}._PyZotero") as pyzotero,
        patch(
            "pyeuropepmc.features.bibliography.reference.ReferenceResolver.resolve_doi",
            return_value=ref,
        ) as resolve_doi,
    ):
        instance = pyzotero.return_value
        instance.collections.return_value = [{"key": "COLL0001", "data": {"name": "To read"}}]
        instance.create_items.return_value = CREATED
        instance.resolve_doi = resolve_doi
        yield instance


@pytest.fixture
def europe_pmc():
    with patch("pyeuropepmc.features.literature.search.SearchClient.search") as search:
        search.return_value = {"resultList": {"result": [{"doi": "10.1038/nature12373"}]}}
        yield search


def test_import_by_doi_assigns_the_named_collection(library):
    assert _load("import_by_doi").main("10.1038/nature12373", "To read") == "ITEM0001"

    library.resolve_doi.assert_called_once_with("10.1038/nature12373")
    library.addto_collection.assert_called_once_with("COLL0001", CREATED["successful"]["0"])


def test_import_by_doi_stops_on_unknown_collection(library):
    with pytest.raises(SystemExit, match="No collection named 'Missing'"):
        _load("import_by_doi").main("10.1038/nature12373", "Missing")

    library.create_items.assert_not_called()


def test_import_by_pmid_looks_up_the_doi(library, europe_pmc):
    assert _load("import_by_pmid").main("23903748", "COLL0001") == "ITEM0001"

    europe_pmc.assert_called_once_with("EXT_ID:23903748 AND SRC:MED", pageSize=1)
    library.resolve_doi.assert_called_once_with("10.1038/nature12373")
    library.addto_collection.assert_called_once_with("COLL0001", CREATED["successful"]["0"])


def test_import_by_pmid_stops_without_a_doi(library, europe_pmc):
    europe_pmc.return_value = {"resultList": {"result": []}}

    with pytest.raises(SystemExit, match="no DOI for PMID 1"):
        _load("import_by_pmid").main("1", "COLL0001")

    library.create_items.assert_not_called()
