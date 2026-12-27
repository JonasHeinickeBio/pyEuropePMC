import logging
from unittest.mock import patch

import pytest

from pyeuropepmc.features.bibliography.models import Reference
from pyeuropepmc.features.bibliography.zotero import ZoteroClient


class TestZoteroClientInit:
    def test_import_error_when_not_available(self):
        with (
            patch("pyeuropepmc.features.bibliography.zotero.ZOTERO_AVAILABLE", False),
            pytest.raises(ImportError, match="pyzotero"),
        ):
            ZoteroClient(library_id="123", api_key="key")

    def test_warning_when_no_api_key(self):
        with (
            patch("pyeuropepmc.features.bibliography.zotero.ZOTERO_AVAILABLE", True),
            patch("pyeuropepmc.features.bibliography.zotero.os.getenv", return_value=""),
            patch("pyeuropepmc.features.bibliography.zotero.logger") as mock_logger,
        ):
            ZoteroClient(library_id="123")
            mock_logger.warning.assert_called_once()

    def test_no_warning_with_api_key(self):
        with (
            patch("pyeuropepmc.features.bibliography.zotero.ZOTERO_AVAILABLE", True),
            patch("pyeuropepmc.features.bibliography.zotero.logger") as mock_logger,
        ):
            ZoteroClient(library_id="123", api_key="valid_key")
            mock_logger.warning.assert_not_called()


class TestZoteroClientApiError:
    def test_search_raises_on_missing_credentials(self):
        with (
            patch("pyeuropepmc.features.bibliography.zotero.ZOTERO_AVAILABLE", True),
            patch("pyeuropepmc.features.bibliography.zotero._PyZotero") as MockPyZotero,
        ):
            mock_instance = MockPyZotero.return_value
            mock_instance.items.side_effect = Exception("Invalid API key")
            client = ZoteroClient(library_id="123", api_key="bad_key")
            with pytest.raises(Exception, match="Invalid API key"):
                client.search(query="test")


class TestZoteroClientAddPaper:
    def test_created_item_is_returned_when_collection_assignment_fails(self, caplog):
        response = {"successful": {"0": {"key": "ITEM1"}}, "failed": {}}
        with (
            patch("pyeuropepmc.features.bibliography.zotero.ZOTERO_AVAILABLE", True),
            patch("pyeuropepmc.features.bibliography.zotero._PyZotero") as MockPyZotero,
            patch(
                "pyeuropepmc.features.bibliography.reference.ReferenceResolver.resolve_doi",
                return_value=Reference(title="Paper"),
            ),
        ):
            mock_instance = MockPyZotero.return_value
            mock_instance.create_items.return_value = response
            mock_instance.addto_collection.side_effect = Exception("412 Precondition Failed")
            client = ZoteroClient(library_id="123", api_key="key")
            with caplog.at_level(logging.WARNING):
                result = client.add_paper(doi="10.1000/x", collection_key="COLL1234")

        assert result == response
        mock_instance.addto_collection.assert_called_once_with("COLL1234", {"key": "ITEM1"})
        [record] = caplog.records
        assert record.levelno == logging.WARNING
        assert "COLL1234" in record.getMessage()
        assert "412 Precondition Failed" in record.getMessage()
