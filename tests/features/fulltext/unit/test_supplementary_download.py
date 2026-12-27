"""Offline tests for FullTextClient.download_supplementary_file(s)."""

from __future__ import annotations

import io
import stat
from unittest.mock import MagicMock, patch
import zipfile

import pytest
import requests

from pyeuropepmc.core.error_codes import ErrorCodes
from pyeuropepmc.core.exceptions import FullTextError
from pyeuropepmc.features.fulltext.fulltext_client import FullTextClient

URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC3258128/supplementaryFiles"


def _zip(members: dict[str, bytes], compression: int = zipfile.ZIP_STORED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _response(body: bytes = b"", status: int = 200, url: str = URL) -> MagicMock:
    response = MagicMock(status_code=status, url=url, headers={})
    response.iter_content.return_value = [body[i : i + 100] for i in range(0, len(body), 100)]
    if status >= 400:
        response.raise_for_status.side_effect = requests.HTTPError(response=response)
    return response


@pytest.fixture(autouse=True)
def no_sleep():
    with patch("time.sleep"):
        yield


@pytest.fixture
def client(tmp_path):
    with FullTextClient(rate_limit_delay=0, cache_dir=tmp_path / "cache") as client:
        yield client


def _serve(client, *responses):
    return patch.object(client.session, "get", side_effect=list(responses))


def _files(folder):
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def test_download_all_keeps_names_and_content_types(client, tmp_path):
    body = _zip({"table_s1.csv": b"a,b\n", "figures/fig_s1.png": b"png", "data": b"x"})

    with _serve(client, _response(body)) as get:
        files = client.download_supplementary_files("PMC3258128", tmp_path / "out")

    assert [(f.filename, f.content_type) for f in files] == [
        ("table_s1.csv", "text/csv"),
        ("fig_s1.png", "image/png"),
        ("data", "application/octet-stream"),
    ]
    assert [f.path.read_bytes() for f in files] == [b"a,b\n", b"png", b"x"]
    assert all(f.path.parent == tmp_path / "out" for f in files)
    get.assert_called_once_with(
        URL, params={"includeInlineImage": "true"}, timeout=60, stream=True
    )


def test_default_output_folder(client, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    with _serve(client, _response(_zip({"a.txt": b"a"}))):
        files = client.download_supplementary_files("3258128")

    assert files[0].path.resolve() == tmp_path / "PMC3258128_supplementary" / "a.txt"


def test_single_file_writes_only_that_file_and_uses_the_cache(client, tmp_path):
    body = _zip({"a.txt": b"a", "b.txt": b"b"})

    with _serve(client, _response(body)) as get:
        one = client.download_supplementary_file("PMC3258128", "b.txt", tmp_path / "out")
        client.download_supplementary_file("PMC3258128", "a.txt", tmp_path / "second")

    assert get.call_count == 1
    assert one.path == tmp_path / "out" / "b.txt"
    assert _files(tmp_path / "out") == ["b.txt"]
    assert client.get_cache_stats()["formats"]["zip"]["count"] == 1
    assert client.clear_cache(max_age_days=0) == 1


def test_transient_server_error_is_retried(client, tmp_path):
    with _serve(client, _response(status=503), _response(_zip({"a.txt": b"a"}))) as get:
        files = client.download_supplementary_files("PMC3258128", tmp_path / "out")

    assert get.call_count == 2
    assert files[0].filename == "a.txt"


@pytest.mark.parametrize(
    ("status", "code"),
    [(404, ErrorCodes.FULL003), (403, ErrorCodes.FULL008), (400, ErrorCodes.FULL005)],
)
def test_missing_and_restricted_articles(client, tmp_path, status, code):
    with _serve(client, _response(status=status)), pytest.raises(FullTextError) as caught:
        client.download_supplementary_files("PMC3258128", tmp_path / "out")

    assert caught.value.error_code == code
    assert not (tmp_path / "out").exists()


def test_missing_file_name_lists_what_there_is(client, tmp_path):
    with _serve(client, _response(_zip({"a.txt": b"a"}))), pytest.raises(FullTextError) as caught:
        client.download_supplementary_file("PMC3258128", "z.txt", tmp_path / "out")

    assert caught.value.error_code == ErrorCodes.FULL003
    assert "a.txt" in str(caught.value)


def test_empty_archive(client, tmp_path):
    with _serve(client, _response(_zip({}))), pytest.raises(FullTextError) as caught:
        client.download_supplementary_files("PMC3258128", tmp_path / "out")

    assert caught.value.error_code == ErrorCodes.FULL003


@pytest.mark.parametrize(
    "response",
    [
        _response(b"<html>restricted</html>"),
        _response(_zip({"a.txt": b"a"}), url="https://example.org/a.zip"),
    ],
    ids=["not-a-zip", "foreign-redirect"],
)
def test_refused_responses_are_not_cached_or_saved(client, tmp_path, response):
    with _serve(client, response), pytest.raises(FullTextError) as caught:
        client.download_supplementary_files("PMC3258128", tmp_path / "out")

    assert caught.value.error_code == ErrorCodes.FULL005
    assert not (tmp_path / "out").exists()
    assert not (tmp_path / "cache" / "zip" / "PMC3258128.zip").exists()


@pytest.mark.parametrize(
    "body",
    [b"x" * 2000, _zip({"a.txt": b"0" * 5000}, zipfile.ZIP_DEFLATED)],
    ids=["download", "unpacked"],
)
def test_size_cap(client, tmp_path, body):
    with _serve(client, _response(body)), pytest.raises(FullTextError, match="over 1000 bytes"):
        client.download_supplementary_files("PMC3258128", tmp_path / "out", max_bytes=1000)

    assert _files(tmp_path / "out") == []


def test_member_paths_stay_inside_the_folder(client, tmp_path):
    body = _zip(
        {"../../evil.txt": b"1", "/etc/passwd": b"2", "x\\..\\.hidden": b"3", "d/evil.txt": b"4"}
    )

    with _serve(client, _response(body)):
        files = client.download_supplementary_files("PMC3258128", tmp_path / "out")

    assert [f.filename for f in files] == ["evil.txt", "passwd", "hidden", "evil_2.txt"]
    assert all(f.path.parent == tmp_path / "out" for f in files)
    assert not (tmp_path / "evil.txt").exists()


def test_symbolic_link_is_refused(client, tmp_path):
    buffer = io.BytesIO()
    link = zipfile.ZipInfo("link")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("a.txt", b"a")
        archive.writestr(link, "/etc/passwd")

    with _serve(client, _response(buffer.getvalue())), pytest.raises(FullTextError, match="link"):
        client.download_supplementary_files("PMC3258128", tmp_path / "out")

    assert _files(tmp_path / "out") == []


def test_invalid_pmcid_makes_no_request(client):
    with _serve(client) as get, pytest.raises(FullTextError) as caught:
        client.download_supplementary_files("../etc")

    assert caught.value.error_code == ErrorCodes.FULL002
    get.assert_not_called()
