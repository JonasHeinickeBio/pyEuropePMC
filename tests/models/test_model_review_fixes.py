"""Regression tests for defects found in the source review of models and mappers."""

import pytest

from pyeuropepmc.mappers.processors import _determine_enrichment_data_structure
from pyeuropepmc.models.journal import JournalEntity
from pyeuropepmc.models.table import TableRowEntity

pytestmark = pytest.mark.unit


def test_journal_entity_reads_title_or_display_name():
    assert JournalEntity.from_enrichment_dict({"title": "Nature"}).title == "Nature"
    assert JournalEntity.from_enrichment_dict({"display_name": "Cell"}).title == "Cell"


def test_empty_cells_keep_their_column():
    row = TableRowEntity(cells=["Alice", "", " ", "NYC"])

    row.normalize()

    assert row.cells == ["Alice", "", "", "NYC"]


def test_enrichment_without_authors_is_still_the_paper():
    paper, authors = _determine_enrichment_data_structure({"merged": {"title": "T"}})

    assert paper == {"title": "T"}
    assert authors == []
