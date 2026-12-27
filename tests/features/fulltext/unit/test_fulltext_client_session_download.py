"""Coverage for fulltext_client.py's per-session download wrappers and
_handle_pdf_http_error (used by the batch download worker pool)."""

from __future__ import annotations

import threading
from unittest.mock import MagicMock, patch

import pytest
import requests

from pyeuropepmc.core.exceptions import FullTextError
from pyeuropepmc.features.fulltext.fulltext_client import FullTextClient


@pytest.fixture
def client():
    c = FullTextClient(enable_cache=False)
    yield c
    c.close()


class TestDownloadWithSession:
    def test_pdf_swaps_session_and_restores_it(self, client, tmp_path):
        original = client.session
        fake_session = MagicMock()
        with patch.object(
            client, "download_pdf_by_pmcid", return_value=tmp_path / "a.pdf"
        ) as mock_dl:
            result = client._download_pdf_with_session("1", tmp_path / "a.pdf", fake_session)
        assert result == tmp_path / "a.pdf"
        mock_dl.assert_called_once()
        assert client.session is original  # restored

    def test_pdf_restores_session_even_on_exception(self, client):
        original = client.session
        fake_session = MagicMock()
        with (
            patch.object(client, "download_pdf_by_pmcid", side_effect=RuntimeError("boom")),
            pytest.raises(RuntimeError),
        ):
            client._download_pdf_with_session("1", MagicMock(), fake_session)
        assert client.session is original

    def test_xml_swaps_session(self, client, tmp_path):
        fake_session = MagicMock()
        with patch.object(
            client, "download_xml_by_pmcid", return_value=tmp_path / "a.xml"
        ) as mock_dl:
            result = client._download_xml_with_session("1", tmp_path / "a.xml", fake_session)
        assert result == tmp_path / "a.xml"
        mock_dl.assert_called_once()

    def test_html_swaps_session(self, client, tmp_path):
        fake_session = MagicMock()
        with patch.object(
            client, "download_html_by_pmcid", return_value=tmp_path / "a.html"
        ) as mock_dl:
            result = client._download_html_with_session("1", tmp_path / "a.html", fake_session)
        assert result == tmp_path / "a.html"
        mock_dl.assert_called_once()


class TestParallelSessionIsolation:
    def test_each_worker_requests_through_its_own_session(self, client, tmp_path):
        shared = client.session
        both_started = threading.Barrier(2, timeout=5)
        requests_by_session: dict[int, list[MagicMock]] = {}

        def make_session():
            session = MagicMock()

            def get(url, **_kwargs):
                requests_by_session.setdefault(threading.get_ident(), []).append(session)
                return MagicMock(text="<html></html>")

            session.get.side_effect = get
            session.owner = threading.get_ident()
            return session

        module = "pyeuropepmc.features.fulltext.fulltext_client"
        with (
            patch(f"{module}.Session", side_effect=make_session),
            patch(f"{module}.RateLimiter.wait_if_needed", lambda self: both_started.wait()),
        ):
            results = client.download_fulltext_batch_parallel(
                ["1", "2"], "html", tmp_path, max_workers=2, show_progress=False
            )

        used = {ident: sessions[0].owner for ident, sessions in requests_by_session.items()}
        assert len(used) == 2
        assert all(ident == owner for ident, owner in used.items())
        assert client.session is shared
        assert all(results.values())

    def test_overlapping_workers_leave_the_client_session_alone(self, client, tmp_path):
        shared = client.session
        sessions = {"1": MagicMock(), "2": MagicMock()}
        second_inside, first_finished = threading.Event(), threading.Event()
        seen = {}

        def fake_download(pmcid, output_path, rate_limiter=None):
            if pmcid == "1":
                second_inside.wait(5)
            else:
                second_inside.set()
                first_finished.wait(5)
            seen[pmcid] = client.session

        with patch.object(client, "download_html_by_pmcid", side_effect=fake_download):
            workers = [
                threading.Thread(
                    target=client._download_html_with_session,
                    args=(pmcid, tmp_path / pmcid, session),
                )
                for pmcid, session in sessions.items()
            ]
            for worker in workers:
                worker.start()
            workers[0].join(5)
            first_finished.set()
            workers[1].join(5)

        assert seen == sessions
        assert client.session is shared


_MODULE = "pyeuropepmc.features.fulltext.fulltext_client"
_PDF = b"%PDF-1.4\n" + b"0" * 2000 + b"\n%%EOF\n"
_LISTING = (
    b"<ListBucketResult><CommonPrefixes><Prefix>PMC1.1/</Prefix></CommonPrefixes>"
    b"<CommonPrefixes><Prefix>PMC2.1/</Prefix></CommonPrefixes></ListBucketResult>"
)


class TestParallelWorkerRequests:
    @pytest.mark.parametrize("bucket_has_pdf", [False, True])
    def test_every_pdf_request_uses_the_calling_workers_session(
        self, client, tmp_path, bucket_has_pdf
    ):
        client.email = "someone@example.org"
        both_started = threading.Barrier(2, timeout=5)
        calls: list[tuple[int, int, str]] = []

        def make_session():
            session = MagicMock()
            owner = threading.get_ident()

            def get(url, **_kwargs):
                calls.append((owner, threading.get_ident(), url))
                response = MagicMock(status_code=404, headers={}, content=b"")
                if "list-type" in str(_kwargs.get("params")):
                    response.status_code, response.content = 200, _LISTING
                elif bucket_has_pdf and url.endswith(".1.pdf"):
                    response.status_code = 200
                    response.iter_content.return_value = [_PDF]
                elif url == "https://oa.example.org/paper.pdf":
                    response.status_code = 200
                return response

            session.get.side_effect = get
            return session

        unpaywall = "pyeuropepmc.features.enrich.sources.unpaywall_client.UnpaywallClient"
        with (
            patch(f"{_MODULE}.Session", side_effect=make_session),
            patch(f"{_MODULE}.RateLimiter.wait_if_needed", lambda self: both_started.wait()),
            patch.object(client, "_lookup_doi_for_pmcid", return_value="10.1/x"),
            patch(unpaywall) as unpaywall_client,
            patch("requests.get", side_effect=AssertionError("request outside a session")) as bare,
            patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]),
        ):
            unpaywall_client.return_value.get_best_oa_location.return_value = {
                "url_for_pdf": "https://oa.example.org/paper.pdf"
            }
            client.download_fulltext_batch_parallel(
                ["1", "2"], "pdf", tmp_path, max_workers=2, show_progress=False
            )

        bare.assert_not_called()
        assert len({owner for owner, _, _ in calls}) == 2
        assert all(owner == caller for owner, caller, _ in calls)
        expected = ["pdf=render", "ptpmcrender", ".1.pdf"]
        expected += [".1.json"] if bucket_has_pdf else ["pdf/OA", "oa.example.org"]
        urls = [url for _, _, url in calls]
        for part in expected:
            assert sum(part.lower() in url.lower() for url in urls) == 2, (part, urls)

    def test_each_pmcid_keeps_the_source_of_its_own_xml(self, client, tmp_path):
        both_inside = threading.Barrier(2, timeout=5)

        def rest(pmcid, output_path):
            both_inside.wait()
            if pmcid != "1":
                return False
            output_path.write_text("<article/>")
            return True

        def bulk(pmcid, output_path):
            output_path.write_text("<article/>")
            return True

        with (
            patch.object(client, "_try_xml_rest_api", side_effect=rest),
            patch.object(client, "_try_bulk_xml_download", side_effect=bulk),
            patch(f"{_MODULE}.RateLimiter.wait_if_needed"),
        ):
            client.download_fulltext_batch_parallel(
                ["1", "2"], "xml", tmp_path, max_workers=2, show_progress=False
            )

        assert client.download_stats["xml_sources"] == {
            "1": "europepmc_rest",
            "2": "europepmc_ftp_bulk",
        }

    def test_single_thread_download_sets_last_xml_source(self, client, tmp_path):
        with patch.object(client, "_try_xml_rest_api", return_value=True):
            client.download_xml_by_pmcid("1", tmp_path / "1.xml")

        assert client.last_xml_source == "europepmc_rest"


def _http_error(status_code: int) -> requests.HTTPError:
    resp = MagicMock()
    resp.status_code = status_code
    return requests.HTTPError(response=resp)


class TestHandlePdfHttpError:
    def test_404_raises_full003(self, client):
        with pytest.raises(FullTextError) as exc:
            client._handle_pdf_http_error(_http_error(404), "123")
        assert "not found" in str(exc.value).lower()

    def test_403_raises_full008(self, client):
        with pytest.raises(FullTextError) as exc:
            client._handle_pdf_http_error(_http_error(403), "123")
        assert "access denied" in str(exc.value).lower()

    def test_other_status_raises_full005(self, client):
        with pytest.raises(FullTextError) as exc:
            client._handle_pdf_http_error(_http_error(500), "123")
        assert "500" in str(exc.value)
