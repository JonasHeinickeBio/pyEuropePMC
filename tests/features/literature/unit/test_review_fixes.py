"""Regression tests for defects found in the source review of literature and search."""

from unittest.mock import MagicMock, patch
import zipfile

import pytest

from pyeuropepmc.features.literature.adapters import OpenAlexLiteratureAdapter
from pyeuropepmc.features.literature.ftp_downloader import FTPDownloader
from pyeuropepmc.features.search.sources.arxiv import ArxivClient
from pyeuropepmc.features.search.sources.doaj import DOAJClient

pytestmark = pytest.mark.unit


def test_openalex_abstract_keeps_repeated_words_in_position_order():
    client = MagicMock()
    client.enrich.return_value = {
        "id": "https://openalex.org/W1",
        "title": "T",
        "abstract_inverted_index": {"the": [0, 4], "cat": [1], "sat": [2], "on": [3], "mat": [5]},
    }

    result = OpenAlexLiteratureAdapter(enrichment_client=client).get_paper("W1")

    assert result is not None
    assert result.abstract == "the cat sat on the mat"


def test_zip_entry_outside_the_target_directory_is_not_written(tmp_path):
    archive = tmp_path / "bundle.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("good.pdf", b"%PDF-good")
        zf.writestr("../escaped.pdf", b"%PDF-evil")
    target = tmp_path / "out"

    extracted = FTPDownloader().extract_pdf_from_zip(archive, target)

    assert [p.name for p in extracted] == ["good.pdf"]
    assert not (tmp_path / "escaped.pdf").exists()


def test_doaj_query_is_encoded_in_the_url_path():
    client = DOAJClient()
    with patch.object(client, "_make_request", return_value=None) as request:
        client.search("cell death / apoptosis #p53")

    assert (
        request.call_args.kwargs["endpoint"]
        == "search/articles/cell%20death%20%2F%20apoptosis%20%23p53"
    )


def test_arxiv_uses_https():
    assert ArxivClient.BASE_URL.startswith("https://")
