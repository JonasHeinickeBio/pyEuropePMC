"""Contact e-mail addresses stay out of log records at INFO and above."""

import logging
from unittest.mock import patch

import pytest
import requests

from pyeuropepmc.core.base import BaseAPIClient
from pyeuropepmc.core.exceptions import APIClientError
from pyeuropepmc.features.enrich.sources.crossref import CrossRefClient
from pyeuropepmc.features.enrich.sources.datacite import DataCiteClient
from pyeuropepmc.features.enrich.sources.openalex import OpenAlexClient
from pyeuropepmc.features.enrich.sources.unpaywall import UnpaywallClient
from pyeuropepmc.features.enrich.sources.unpaywall_client import (
    UnpaywallClient as LookupClient,
    UnpaywallError,
)
from pyeuropepmc.features.literature.search import SearchClient
from pyeuropepmc.features.search.sources.pubmed import PubMedClient

EMAIL = "someone@example.org"
ERROR = requests.ConnectionError(
    "Max retries exceeded with url: /v2/10.1/x?email=someone%40example.org (Caused by X)"
)


def _assert_absent(text: str) -> None:
    assert EMAIL not in text
    assert "someone%40example.org" not in text


@pytest.mark.parametrize(
    "client_class",
    [UnpaywallClient, CrossRefClient, DataCiteClient, OpenAlexClient, PubMedClient],
)
def test_constructor_does_not_log_address(client_class, caplog):
    with caplog.at_level(logging.INFO):
        client_class(email=EMAIL).close()

    _assert_absent(caplog.text)


def test_enrichment_request_error_does_not_log_address(caplog):
    client = UnpaywallClient(email=EMAIL, rate_limit_delay=0)
    with (
        caplog.at_level(logging.INFO),
        patch.object(client.session, "get", side_effect=ERROR),
        pytest.raises(APIClientError) as raised,
    ):
        client.enrich(identifier="10.1/x", use_cache=False)

    assert "Connection error" in caplog.text
    _assert_absent(caplog.text)
    _assert_absent(str(raised.value))


def test_lookup_retries_do_not_log_address(caplog):
    client = LookupClient(email=EMAIL, rate_limit_delay=0)
    with (
        caplog.at_level(logging.INFO),
        patch.object(client.session, "get", side_effect=ERROR),
        patch("time.sleep"),
        pytest.raises(UnpaywallError) as raised,
    ):
        client.lookup_by_doi("10.1/x")

    assert "Giving up" in caplog.text
    _assert_absent(caplog.text)
    _assert_absent(str(raised.value))


@pytest.mark.parametrize("method", ["get", "post"])
def test_address_in_url_query_is_masked(method, caplog):
    client = BaseAPIClient(rate_limit_delay=0)
    endpoint = f"search?email={EMAIL}"
    args = (endpoint,) if method == "get" else (endpoint, {})
    with (
        caplog.at_level(logging.INFO),
        patch.object(client.session, method, side_effect=requests.ConnectionError("down")),
        patch("time.sleep"),
        pytest.raises(APIClientError) as raised,
    ):
        getattr(client, f"_{method}")(*args)

    _assert_absent(caplog.text)
    _assert_absent(str(raised.value))
    _assert_absent(str(raised.value.context))


def test_search_params_do_not_log_address(caplog):
    client = SearchClient(rate_limit_delay=0)
    with (
        caplog.at_level(logging.INFO),
        patch.object(client, "_make_request", return_value={}),
    ):
        client.search("cancer", email=EMAIL)

    assert "performing search" in caplog.text
    _assert_absent(caplog.text)
