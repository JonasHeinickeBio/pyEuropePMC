"""Who may own the default file cache, and what the Unpaywall fallbacks fetch."""

import os
from pathlib import Path
import stat
import tempfile
from unittest.mock import MagicMock, patch

import pytest

from pyeuropepmc.features.fulltext import fulltext_client
from pyeuropepmc.features.fulltext.fulltext_client import FullTextClient

posix = pytest.mark.skipif(not hasattr(os, "getuid"), reason="POSIX ownership and modes")

PDF = b"%PDF-1.4\n" + b"x" * 4000
XML = b'<?xml version="1.0"?><article><front/><body/></article>'
PUBLIC = "http://93.184.216.34/paper.pdf"
LOOPBACK = "http://127.0.0.1/paper.pdf"


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@pytest.fixture
def temp_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    return tmp_path


@posix
class TestDefaultFileCache:
    def test_it_is_created_for_the_current_user_only(self, temp_dir):
        with FullTextClient() as client:
            path = client._get_cache_path("1", "pdf")
        assert _mode(temp_dir / "pyeuropepmc_cache") == 0o700
        assert _mode(path.parent) == 0o700

    def test_an_open_directory_of_ones_own_is_closed_and_still_used(self, temp_dir):
        cached = temp_dir / "pyeuropepmc_cache" / "pdf" / "PMC1.pdf"
        cached.parent.mkdir(parents=True)
        cached.write_bytes(PDF)
        cached.parent.parent.chmod(0o777)
        with FullTextClient() as client:
            assert client._check_cache_for_file("1", "pdf") == cached
        assert _mode(temp_dir / "pyeuropepmc_cache") == 0o700

    def test_another_users_directory_is_not_used(self, temp_dir, monkeypatch):
        (temp_dir / "pyeuropepmc_cache").mkdir()
        other = os.getuid() + 1
        monkeypatch.setattr(os, "getuid", lambda: other)
        with FullTextClient() as client:
            assert client.cache_dir is None
            assert client.get_cache_stats() == {"enabled": False}

    def test_another_users_file_is_not_served(self, temp_dir, monkeypatch):
        with FullTextClient() as client:
            cached = client._get_cache_path("1", "pdf")
            cached.write_bytes(PDF)
            real_lstat = Path.lstat

            def lstat(path):
                result = real_lstat(path)
                if path != cached:
                    return result
                fields = list(result)
                fields[stat.ST_UID] += 1
                return os.stat_result(fields)

            monkeypatch.setattr(Path, "lstat", lstat)
            assert client._check_cache_for_file("1", "pdf") is None

    def test_a_directory_the_caller_names_is_left_as_it_is(self, tmp_path):
        shared = tmp_path / "shared"
        shared.mkdir()
        shared.chmod(0o775)
        with FullTextClient(cache_dir=shared) as client:
            assert client.cache_dir == shared
        assert _mode(shared) == 0o775


def _response(body: bytes, content_type: str = "application/pdf"):
    response = MagicMock(status_code=200, headers={"content-type": content_type})
    response.iter_content.return_value = iter([body])
    response.text = body.decode("latin-1")
    response.encoding = None
    return response


def _redirect(location: str):
    return MagicMock(status_code=302, headers={"location": location, "content-type": "text/xml"})


def _fetch(step: str, url: str, target: Path, *responses):
    unpaywall = MagicMock()
    unpaywall.get_best_oa_location.return_value = {"url_for_pdf": url}
    with (
        patch(
            "pyeuropepmc.features.enrich.sources.unpaywall_client.UnpaywallClient",
            return_value=unpaywall,
        ),
        patch("requests.get", side_effect=list(responses)) as get,
        # The URLs hold literal addresses, which "resolve" to themselves
        patch("socket.getaddrinfo", lambda host, port, **_: [(2, 1, 6, "", (host, port))]),
        FullTextClient(enable_cache=False, email="me@example.org") as client,
    ):
        return getattr(client, step)("1", target, doi="10.1/x"), get


@pytest.mark.parametrize(
    ("step", "body", "content_type"),
    [
        ("_try_unpaywall_pdf", PDF, "application/pdf"),
        ("_try_unpaywall_xml", XML, "application/xml"),
    ],
)
class TestUnpaywallLinks:
    def test_a_non_public_link_is_not_requested(self, tmp_path, step, body, content_type):
        saved, get = _fetch(step, LOOPBACK, tmp_path / "a", _response(body, content_type))
        assert not saved
        assert get.call_count == 0

    def test_a_redirect_to_a_non_public_host_is_not_followed(
        self, tmp_path, step, body, content_type
    ):
        saved, get = _fetch(
            step, PUBLIC, tmp_path / "a", _redirect(LOOPBACK), _response(body, content_type)
        )
        assert not saved
        assert get.call_count == 1

    def test_redirects_are_limited(self, tmp_path, step, body, content_type):
        saved, get = _fetch(step, PUBLIC, tmp_path / "a", *[_redirect(PUBLIC)] * 20)
        assert not saved
        assert get.call_count == 6

    def test_a_public_redirect_is_followed(self, tmp_path, step, body, content_type):
        saved, get = _fetch(
            step, PUBLIC, tmp_path / "a", _redirect("/b.pdf"), _response(body, content_type)
        )
        assert saved
        assert (tmp_path / "a").read_bytes() == body
        assert get.call_args.kwargs["allow_redirects"] is False


def test_unpaywall_xml_over_the_size_limit_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(fulltext_client, "MAX_UNPAYWALL_XML_BYTES", 10, raising=False)
    saved, _ = _fetch(
        "_try_unpaywall_xml", PUBLIC, tmp_path / "a", _response(XML, "application/xml")
    )
    assert not saved
    assert list(tmp_path.iterdir()) == []
