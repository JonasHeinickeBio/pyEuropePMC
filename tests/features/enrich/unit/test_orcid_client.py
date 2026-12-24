"""Tests for the public OrcidClient methods: validation, profile, work pages, token.

The fixtures are trimmed responses of ``https://pub.orcid.org/v3.0/0000-0002-1825-0097``
and its ``/works`` endpoint (ORCID's fictitious example researcher).
"""

from __future__ import annotations

from collections.abc import Iterator
import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import requests

from pyeuropepmc import OrcidClient
from pyeuropepmc.core.exceptions import APIClientError, ParsingError, ValidationError
from pyeuropepmc.features.enrich import OrcidAuthor

ORCID = "0000-0002-1825-0097"
FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return data


def _response(payload: Any = None, status: int = 200) -> MagicMock:
    response = MagicMock(status_code=status)
    response.json.return_value = payload
    if status >= 400:
        response.raise_for_status.side_effect = requests.HTTPError(response=response)
    return response


@pytest.fixture(autouse=True)
def _no_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ORCID_ACCESS_TOKEN", raising=False)


@pytest.fixture
def client() -> Iterator[OrcidClient]:
    client = OrcidClient(rate_limit_delay=0)
    yield client
    client.close()


@pytest.mark.parametrize(
    ("identifier", "expected"),
    [
        (ORCID, ORCID),
        (f" https://orcid.org/{ORCID}/ ", ORCID),
        (f"http://orcid.org/{ORCID}", ORCID),
        (f"orcid.org/{ORCID}", ORCID),
        ("0000-0002-1694-233X", "0000-0002-1694-233X"),
        ("0000-0002-1694-233x", "0000-0002-1694-233X"),
    ],
)
def test_validate_orcid_accepts(identifier: str, expected: str) -> None:
    assert OrcidClient.validate_orcid(identifier) == expected


@pytest.mark.parametrize(
    "identifier",
    [
        "0000-0002-1825-0098",
        "0000-0002-1694-2330",
        "0000000218250097",
        f"https://example.org/{ORCID}",
        f"id {ORCID}",
        "",
        None,
    ],
)
def test_invalid_orcid_raises_before_any_request(client: OrcidClient, identifier: Any) -> None:
    with patch.object(client.session, "get") as get:
        with pytest.raises(ValidationError):
            client.get_author(identifier)
        with pytest.raises(ValidationError):
            client.iter_work_pages(identifier)
    get.assert_not_called()


def test_get_author(client: OrcidClient) -> None:
    with patch.object(
        client.session, "get", return_value=_response(_load("orcid_record.json"))
    ) as get:
        author = client.get_author(f"https://orcid.org/{ORCID}")

    assert isinstance(author, OrcidAuthor)
    assert author.orcid == ORCID
    assert author.name == "Josiah Carberry"
    assert author.credit_name is None
    assert "J. Carberry" in author.other_names
    assert author.employments[0]["organization"] == "Wesleyan University"
    assert author.works[0]["doi"] == "10.5555/12345680"
    assert get.call_args.args[0] == f"https://pub.orcid.org/v3.0/{ORCID}"
    assert get.call_args.kwargs["timeout"] == 15


def test_work_pages(client: OrcidClient) -> None:
    with patch.object(
        client.session, "get", return_value=_response(_load("orcid_works.json"))
    ) as get:
        pages = list(client.iter_work_pages(ORCID, page_size=3))
        works = client.get_works(ORCID)

    assert [len(page) for page in pages] == [3, 3, 1]
    assert [work for page in pages for work in page] == works
    assert get.call_args_list[0].args[0] == f"https://pub.orcid.org/v3.0/{ORCID}/works"
    assert get.call_count == 2


def test_work_pages_without_works(client: OrcidClient) -> None:
    with patch.object(client.session, "get", return_value=_response({"group": []})):
        assert list(client.iter_work_pages(ORCID)) == []


def test_page_size_must_be_positive(client: OrcidClient) -> None:
    with pytest.raises(ValidationError):
        client.iter_work_pages(ORCID, page_size=0)


def test_not_found(client: OrcidClient) -> None:
    with patch.object(client.session, "get", return_value=_response(status=404)):
        assert client.get_author(ORCID) is None
        assert list(client.iter_work_pages(ORCID)) == []


@pytest.mark.parametrize("payload", [{}, [], {"person": None, "group": None}])
def test_malformed_payload(client: OrcidClient, payload: Any) -> None:
    with patch.object(client.session, "get", return_value=_response(payload)):
        with pytest.raises(ParsingError):
            client.get_author(ORCID)
        with pytest.raises(ParsingError):
            list(client.iter_work_pages(ORCID))


def test_response_that_is_not_json(client: OrcidClient) -> None:
    response = _response()
    response.json.side_effect = ValueError("not JSON")
    with patch.object(client.session, "get", return_value=response):
        assert client.get_author(ORCID) is None


def test_server_error(client: OrcidClient) -> None:
    with (
        patch.object(client.session, "get", return_value=_response(status=500)),
        pytest.raises(APIClientError),
    ):
        client.get_author(ORCID)


def _sent_headers(client: OrcidClient) -> dict[str, str]:
    with patch.object(client.session, "get", return_value=_response(status=404)) as get:
        client.get_author(ORCID)
    headers: dict[str, str] = get.call_args.kwargs["headers"]
    return headers


def test_no_authorization_header_without_token(client: OrcidClient) -> None:
    assert "Authorization" not in _sent_headers(client)


def test_token_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ORCID_ACCESS_TOKEN", "fake-env-token")
    with OrcidClient(rate_limit_delay=0) as client:
        assert _sent_headers(client)["Authorization"] == "Bearer fake-env-token"


def test_token_argument_wins_over_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ORCID_ACCESS_TOKEN", "fake-env-token")
    with OrcidClient(rate_limit_delay=0, access_token="fake-argument-token") as client:
        assert _sent_headers(client)["Authorization"] == "Bearer fake-argument-token"
