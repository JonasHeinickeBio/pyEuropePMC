"""A failed request gives a SearchError with the code for its HTTP status."""

from __future__ import annotations

from unittest.mock import patch

import pytest
import requests

from pyeuropepmc.core.error_codes import ErrorCodes, error_code_for_status
from pyeuropepmc.core.exceptions import APIClientError, SearchError
from pyeuropepmc.features.literature.search import SearchClient

pytestmark = pytest.mark.unit


def _response(status_code: int) -> requests.Response:
    response = requests.Response()
    response.status_code = status_code
    response.reason = "Error"
    response.url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
    response._content = b"{}"
    response._content_consumed = True
    return response


@pytest.fixture
def client():
    with patch("time.sleep"):
        instance = SearchClient(rate_limit_delay=0)
        yield instance
        instance.close()


@pytest.mark.parametrize("status_code", [404, 403, 429, 500, 503])
@pytest.mark.parametrize(("search", "method"), [("search", "get"), ("search_post", "post")])
def test_http_failure_keeps_status_code(client, search, method, status_code):
    with (
        patch.object(client.session, method, return_value=_response(status_code)),
        pytest.raises(SearchError) as exc_info,
    ):
        getattr(client, search)("malaria")

    error = exc_info.value
    assert error.error_code == error_code_for_status(status_code)
    assert error.context["status_code"] == status_code
    assert error.context["method"] == method.upper()
    assert error.context["endpoint"] in ("search", "searchPOST")
    assert isinstance(error.__cause__, APIClientError)


@pytest.mark.parametrize(("search", "method"), [("search", "get"), ("search_post", "post")])
def test_connection_failure_is_net001(client, search, method):
    with (
        patch.object(client.session, method, side_effect=requests.ConnectionError("refused")),
        pytest.raises(SearchError) as exc_info,
    ):
        getattr(client, search)("malaria")

    assert exc_info.value.error_code == ErrorCodes.NET001
    assert isinstance(exc_info.value.__cause__, APIClientError)
