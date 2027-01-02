"""bioRxiv / medRxiv source, offline, against recorded api.biorxiv.org responses."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import logging
from pathlib import Path
import threading
from typing import Any
from unittest.mock import patch

import pytest
import requests

from pyeuropepmc.core.exceptions import APIClientError, ParsingError
from pyeuropepmc.features.search import UnifiedSearch, registry
from pyeuropepmc.features.search.sources.biorxiv import BioRxivClient, MedRxivClient
from pyeuropepmc.models.literature import LiteratureResult

FIXTURES = Path(__file__).parents[3] / "fixtures" / "biorxiv"
WINDOW = {"date_from": "2026-12-01", "date_to": "2026-12-02"}


def _fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _response(body: Any, status: int = 200) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response._content = (body if isinstance(body, str) else json.dumps(body)).encode()
    return response


def _listing(records: int):
    """A fake ``session.get`` over an interval of ``records`` preprints, oldest first."""

    def get(url: str, **kwargs: Any) -> requests.Response:
        cursor = int(url.split("/")[-2])
        page = [
            {"doi": f"10.1101/{i}", "title": f"paper number{i}", "version": "1"}
            for i in range(cursor, min(cursor + 30, records))
        ]
        message = {"status": "ok", "total": str(records)}
        return _response({"messages": [message], "collection": page})

    return get


def _cursors(get: Any) -> list[int]:
    return [int(c.args[0].split("/")[-2]) for c in get.call_args_list]


@pytest.fixture
def client() -> BioRxivClient:
    return BioRxivClient(rate_limit_delay=0)


class TestNormalisation:
    def test_recorded_record(self, client: BioRxivClient) -> None:
        body = _fixture("details_interval.json")
        with patch.object(client.session, "get", return_value=_response(body)) as get:
            results = client.search("urothelial immunotherapy", **WINDOW)

        assert get.call_args.args[0] == (
            "https://api.biorxiv.org/details/biorxiv/2026-12-01/2026-12-02/0/json"
        )
        assert get.call_args.kwargs["timeout"] == 60
        [paper] = results
        assert paper.doi == "10.64898/2026.11.29.769938"
        assert paper.source == "biorxiv"
        assert paper.source_id == paper.doi
        assert paper.journal == "bioRxiv"
        assert paper.publication_year == 2026
        assert paper.authors is not None
        assert paper.authors[0].name == "Tantour, M."
        assert paper.abstract is not None
        assert paper.extra_metadata == {
            "preprint_server": "bioRxiv",
            "date": "2026-12-01",
            "version": "1",
            "category": body["collection"][0]["category"],
            "license": "cc_by",
            "published_doi": None,
        }

    def test_every_word_must_match_the_start_of_a_word(self, client: BioRxivClient) -> None:
        with patch.object(
            client.session, "get", return_value=_response(_fixture("details_interval.json"))
        ):
            assert client.search("urothelial martini", **WINDOW) == []
            assert client.search("rothelial", **WINDOW) == []
            assert len(client.search("UROTHEL", **WINDOW)) == 1


class TestDoiLookup:
    def test_latest_version_with_published_doi(self) -> None:
        client = MedRxivClient(rate_limit_delay=0)
        body = _response(_fixture("details_doi.json"))
        with patch.object(client.session, "get", return_value=body) as get:
            paper = client.get_paper("https://doi.org/10.1101/2020.09.09.20191205v2")

        assert get.call_args.args[0] == (
            "https://api.biorxiv.org/details/medrxiv/10.1101/2020.09.09.20191205/na/json"
        )
        assert paper is not None
        assert paper.source == "medrxiv"
        assert paper.journal == "medRxiv"
        assert paper.extra_metadata is not None
        assert paper.extra_metadata["version"] == "2"
        assert paper.extra_metadata["date"] == "2020-09-11"
        assert paper.extra_metadata["published_doi"] == "10.1038/s41467-021-21444-5"

    @pytest.mark.parametrize("query", ["10.1101/339747", "doi:10.1101/339747"])
    def test_search_for_a_doi_skips_the_window(self, client: BioRxivClient, query: str) -> None:
        body = _response(_fixture("details_doi.json"))
        with patch.object(client.session, "get", return_value=body) as get:
            assert len(client.search(query)) == 1
        assert get.call_args.args[0].endswith("details/biorxiv/10.1101/339747/na/json")

    def test_unknown_doi(self, client: BioRxivClient) -> None:
        body = _response(_fixture("no_posts.json"))
        with patch.object(client.session, "get", return_value=body):
            assert client.get_paper("10.1101/000000") is None
            assert client.search("10.1101/000000") == []

    def test_not_a_doi_makes_no_request(self, client: BioRxivClient) -> None:
        with patch.object(client.session, "get") as get:
            assert client.get_paper("PMC123") is None
        get.assert_not_called()


class TestPagination:
    def test_reads_newest_pages_first(self, client: BioRxivClient) -> None:
        with patch.object(client.session, "get", side_effect=_listing(75)) as get:
            results = client.search("paper", limit=100, **WINDOW)

        assert _cursors(get) == [0, 45, 30]
        assert [r.doi for r in results] == [f"10.1101/{i}" for i in reversed(range(75))]

    def test_stops_at_the_limit(self, client: BioRxivClient) -> None:
        with patch.object(client.session, "get", side_effect=_listing(300)) as get:
            results = client.search("paper", limit=5, **WINDOW)

        assert _cursors(get) == [0, 270]
        assert [r.doi for r in results] == [f"10.1101/{i}" for i in (299, 298, 297, 296, 295)]

    def test_page_cap(self, client: BioRxivClient, caplog: pytest.LogCaptureFixture) -> None:
        with (
            patch.object(client.session, "get", side_effect=_listing(5000)) as get,
            caplog.at_level(logging.WARNING),
        ):
            results = client.search("paper", limit=10_000, **WINDOW)

        assert get.call_count == BioRxivClient.MAX_PAGES
        # 19 newest pages plus the first one, which tells the total.
        assert len(results) == 20 * 30
        assert results[0].doi == "10.1101/4999"
        assert "page cap of 20 reached" in caplog.text

    def test_one_result_per_doi_newest_version(self, client: BioRxivClient) -> None:
        records = [{"doi": "10.1101/1", "title": "cells", "version": v} for v in ("1", "2")]
        body = _response({"messages": [{"status": "ok", "total": 2}], "collection": records})
        with patch.object(client.session, "get", return_value=body):
            [paper] = client.search("cells", **WINDOW)
        assert paper.extra_metadata is not None
        assert paper.extra_metadata["version"] == "2"


class TestWindow:
    def test_default_is_the_thirty_days_before_date_to(self, client: BioRxivClient) -> None:
        body = _response(_fixture("no_posts.json"))
        with patch.object(client.session, "get", return_value=body) as get:
            assert client.search("cells", date_to="2026-12-31") == []
        assert "/2026-12-01/2026-12-31/0/json" in get.call_args.args[0]

    @pytest.mark.parametrize(
        "window",
        [{"date_from": "12/01/2026"}, {"date_from": "2026-12-02", "date_to": "2026-12-01"}],
    )
    def test_bad_window(self, client: BioRxivClient, window: dict[str, str]) -> None:
        with patch.object(client.session, "get") as get, pytest.raises(ValueError):
            client.search("cells", **window)
        get.assert_not_called()


class TestFailures:
    def test_http_error(self, client: BioRxivClient) -> None:
        with (
            patch.object(client.session, "get", return_value=_response("oops", 500)),
            pytest.raises(APIClientError),
        ):
            client.search("cells", **WINDOW)

    @pytest.mark.parametrize(
        "body",
        [
            {},
            [],
            {"messages": [], "collection": []},
            {"messages": [{"status": "ok"}], "collection": "x"},
            {"messages": [{"status": "ok"}], "collection": ["x"]},
            {
                "messages": [{"status": "Both dates must be in yyyy-mm-dd format"}],
                "collection": [],
            },
        ],
    )
    def test_malformed_payload(self, client: BioRxivClient, body: Any) -> None:
        with (
            patch.object(client.session, "get", return_value=_response(body)),
            pytest.raises(ParsingError, match="Unexpected bioRxiv API response"),
        ):
            client.search("cells", **WINDOW)

    def test_non_json_is_reported_by_unified_search(self) -> None:
        with (
            patch("requests.Session.get", return_value=_response("<html>")),
            UnifiedSearch(sources=["biorxiv"], rate_limit_delay=0) as searcher,
        ):
            results, report = searcher.search("cells")
        assert results == []
        assert "biorxiv" in report.metadata["source_errors"]


class _OtherSource:
    def search(self, query: str, limit: int = 25) -> list[LiteratureResult]:
        return [
            LiteratureResult(
                doi="https://doi.org/10.64898/2026.11.29.769938",
                title="Same preprint",
                source="europepmc",
                source_id="PPR1",
            )
        ]


class TestRegistration:
    @pytest.mark.parametrize(
        ("name", "cls"), [("biorxiv", BioRxivClient), ("medrxiv", MedRxivClient)]
    )
    def test_registered(self, name: str, cls: type) -> None:
        assert type(registry.load_source(name, timeout=5)) is cls
        assert registry.source_capabilities(name) == {"search", "get_paper", "date_filter"}

    def test_dedup_with_another_source(self) -> None:
        body = _response(_fixture("details_interval.json"))
        with (
            UnifiedSearch(sources=["europepmc", "biorxiv"], rate_limit_delay=0) as searcher,
            patch("requests.Session.get", return_value=body) as get,
        ):
            searcher._clients = {"europepmc": _OtherSource()}
            results, report = searcher.search(
                '"urothelial" AND immunotherapy', sort="date", diagnostics=True, **WINDOW
            )

        assert "/2026-12-01/2026-12-02/0/json" in get.call_args.args[0]
        assert report.duplicates_removed == 1
        [paper] = results
        assert paper.matched_sources == ["europepmc", "biorxiv"]  # type: ignore[attr-defined]
        assert report.metadata["source_status"]["biorxiv"]["sort"] is None


class TestHistoricalDateRanges:
    def test_unbounded_pagination_scans_full_historical_window(
        self, client: BioRxivClient
    ) -> None:
        with patch.object(client.session, "get", side_effect=_listing(750)) as get:
            results = client.search(
                "paper",
                limit=1000,
                date_from="2014-01-01",
                date_to="2014-01-31",
                max_pages=None,
            )

        assert get.call_count == 25
        assert len(results) == 750
        assert "/2014-01-01/2014-01-31/" in get.call_args_list[0].args[0]
        assert client.last_search_info is not None
        assert client.last_search_info["truncated"] is False
        assert client.last_search_info["unread_records"] == 0
        assert client.last_search_info["pages_fetched"] == 25
        assert client.last_search_info["total_records"] == 750

    def test_custom_max_pages_init_and_override(self) -> None:
        client = BioRxivClient(rate_limit_delay=0, max_pages=3)
        with patch.object(client.session, "get", side_effect=_listing(300)) as get:
            results = client.search(
                "paper",
                limit=1000,
                date_from="2015-01-01",
                date_to="2015-01-31",
            )
        assert get.call_count == 3
        assert len(results) == 90
        assert client.last_search_info is not None
        assert client.last_search_info["truncated"] is True
        assert client.last_search_info["unread_records"] == 210

        with patch.object(client.session, "get", side_effect=_listing(300)) as get:
            full = client.search(
                "paper",
                limit=1000,
                date_from="2015-01-01",
                date_to="2015-01-31",
                max_pages=None,
            )
        assert get.call_count == 10
        assert len(full) == 300
        assert client.last_search_info["truncated"] is False

    @pytest.mark.parametrize("bad", [0, 1, -1, True, 1.5])
    def test_invalid_max_pages_raises(self, bad: Any) -> None:
        with pytest.raises(ValueError, match="max_pages"):
            BioRxivClient(max_pages=bad)
        client = BioRxivClient(rate_limit_delay=0)
        with (
            patch.object(client.session, "get") as get,
            pytest.raises(ValueError, match="max_pages"),
        ):
            client.search("paper", max_pages=bad)
        get.assert_not_called()

    def test_max_pages_two_reads_newest_page_and_single_page_interval_fetches_once(
        self, client: BioRxivClient
    ) -> None:
        with patch.object(client.session, "get", side_effect=_listing(90)) as get:
            results = client.search("paper", limit=5, max_pages=2, **WINDOW)
        assert _cursors(get) == [0, 60]
        assert [r.doi for r in results] == [f"10.1101/{i}" for i in (89, 88, 87, 86, 85)]

        with patch.object(client.session, "get", side_effect=_listing(20)) as get:
            single = client.search("paper", limit=25, max_pages=2, **WINDOW)
        assert _cursors(get) == [0]
        assert len(single) == 20
        assert client.last_search_info is not None
        assert client.last_search_info["stop_reason"] == "complete"
        assert client.last_search_info["unread_records"] == 0

    @pytest.mark.parametrize("middle_response", [("<html>", 200), ("not found", 404)])
    def test_failed_middle_page_raises_parsing_error(
        self, client: BioRxivClient, middle_response: tuple[str, int]
    ) -> None:
        listing = _listing(90)
        body, status = middle_response

        def fake_get(url: str, **kwargs: Any) -> requests.Response:
            if int(url.split("/")[-2]) == 30:
                return _response(body, status)
            return listing(url, **kwargs)

        with (
            patch.object(client.session, "get", side_effect=fake_get),
            pytest.raises(ParsingError, match="Unexpected bioRxiv API response"),
        ):
            client.search("paper", limit=100, max_pages=None, **WINDOW)
        assert client.last_search_info is None

    def test_non_json_middle_page_is_reported_as_error_by_unified_search(self) -> None:
        listing = _listing(90)

        def fake_get(url: str, **kwargs: Any) -> requests.Response:
            if int(url.split("/")[-2]) == 30:
                return _response("<html>", 200)
            return listing(url, **kwargs)

        with (
            patch("requests.Session.get", side_effect=fake_get),
            UnifiedSearch(sources=["biorxiv"], rate_limit_delay=0) as searcher,
        ):
            results, report = searcher.search(
                "paper", limit=100, max_pages=None, diagnostics=True, **WINDOW
            )

        assert results == []
        assert "biorxiv" in report.metadata["source_errors"]
        row = report.metadata["source_status"]["biorxiv"]
        assert row["status"] == "error"
        assert "search_info" not in row

    @pytest.mark.parametrize(
        ("total", "limit", "max_pages", "scanned", "unread", "truncated", "stop_reason"),
        [
            (90, 30, 2, 30, 60, False, "limit_reached"),
            (90, 5, 20, 5, 85, False, "limit_reached"),
            (90, 40, 2, 40, 50, True, "page_cap"),
            (75, 100, None, 75, 0, False, "complete"),
        ],
    )
    def test_coverage_metadata_across_exit_paths(
        self,
        client: BioRxivClient,
        total: int,
        limit: int,
        max_pages: int | None,
        scanned: int,
        unread: int,
        truncated: bool,
        stop_reason: str,
    ) -> None:
        with patch.object(client.session, "get", side_effect=_listing(total)):
            client.search("paper", limit=limit, max_pages=max_pages, **WINDOW)

        info = client.last_search_info
        assert info is not None
        assert info["records_scanned"] == scanned
        assert info["unread_records"] == unread
        assert info["truncated"] is truncated
        assert info["stop_reason"] == stop_reason

    def test_unified_search_concurrent_search_info_isolated(self) -> None:
        barrier = threading.Barrier(2, timeout=5)

        def fake_get(url: str, **kwargs: Any) -> requests.Response:
            cursor = int(url.split("/")[-2])
            if cursor == 0:
                barrier.wait()
            if "/2014-01-01/2014-01-31/" in url:
                total = 90
                posted = "2014-01-15"
            else:
                total = 30
                posted = "2020-05-05"
            page = [
                {
                    "doi": f"10.1101/{posted}-{i}",
                    "title": "concurrent paper",
                    "date": posted,
                    "version": "1",
                }
                for i in range(cursor, min(cursor + 30, total))
            ]
            return _response(
                {"messages": [{"status": "ok", "total": str(total)}], "collection": page}
            )

        with (
            UnifiedSearch(
                sources=["biorxiv"], rate_limit_delay=0, source_concurrency=2
            ) as searcher,
            patch("requests.Session.get", side_effect=fake_get),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            fut_a = pool.submit(
                searcher.search,
                "concurrent",
                limit=100,
                date_from="2014-01-01",
                date_to="2014-01-31",
                max_pages=2,
                diagnostics=True,
            )
            fut_b = pool.submit(
                searcher.search,
                "concurrent",
                limit=100,
                date_from="2020-05-01",
                date_to="2020-05-10",
                max_pages=None,
                diagnostics=True,
            )
            _, report_a = fut_a.result()
            _, report_b = fut_b.result()

        info_a = report_a.metadata["source_status"]["biorxiv"]["search_info"]
        assert info_a["requested_date_from"] == "2014-01-01"
        assert info_a["requested_date_to"] == "2014-01-31"
        assert info_a["pages_fetched"] == 2
        assert info_a["truncated"] is True
        assert info_a["unread_records"] == 30
        assert info_a["stop_reason"] == "page_cap"

        info_b = report_b.metadata["source_status"]["biorxiv"]["search_info"]
        assert info_b["requested_date_from"] == "2020-05-01"
        assert info_b["requested_date_to"] == "2020-05-10"
        assert info_b["pages_fetched"] == 1
        assert info_b["truncated"] is False
        assert info_b["unread_records"] == 0
        assert info_b["stop_reason"] == "complete"

    def test_clamps_date_from_before_launch_date(self) -> None:
        bio = BioRxivClient(rate_limit_delay=0)
        body = _response(_fixture("no_posts.json"))
        with patch.object(bio.session, "get", return_value=body) as get:
            assert bio.search("paper", date_from="2010-01-01", date_to="2014-01-01") == []
        assert "/2013-11-07/2014-01-01/0/json" in get.call_args.args[0]
        assert bio.last_search_info is not None
        assert bio.last_search_info["date_clamped"] is True
        assert bio.last_search_info["requested_date_from"] == "2010-01-01"
        assert bio.last_search_info["date_from"] == "2013-11-07"

        med = MedRxivClient(rate_limit_delay=0)
        with patch.object(med.session, "get", return_value=body) as get:
            assert med.search("paper", date_from="2018-01-01", date_to="2019-07-01") == []
        assert "/2019-06-06/2019-07-01/0/json" in get.call_args.args[0]
        assert med.last_search_info is not None
        assert med.last_search_info["date_clamped"] is True

    def test_window_entirely_before_launch_makes_no_request(self) -> None:
        med = MedRxivClient(rate_limit_delay=0)
        with patch.object(med.session, "get") as get:
            results = med.search("paper", date_from="2018-01-01", date_to="2019-06-05")
        get.assert_not_called()
        assert results == []
        assert med.last_search_info is not None
        assert med.last_search_info["before_min_date"] is True
        assert med.last_search_info["pages_fetched"] == 0

    def test_inclusive_date_boundary_and_out_of_range_filtering(
        self, client: BioRxivClient
    ) -> None:
        records = [
            {"doi": "10.1101/before", "title": "alpha", "date": "2013-11-06", "version": "1"},
            {"doi": "10.1101/start", "title": "alpha", "date": "2013-11-07", "version": "1"},
            {"doi": "10.1101/end", "title": "alpha", "date": "2013-11-08", "version": "1"},
            {"doi": "10.1101/after", "title": "alpha", "date": "2013-11-09", "version": "1"},
        ]
        body = _response({"messages": [{"status": "ok", "total": 4}], "collection": records})
        with patch.object(client.session, "get", return_value=body):
            results = client.search("alpha", date_from="2013-11-07", date_to="2013-11-08")
        assert [r.doi for r in results] == ["10.1101/end", "10.1101/start"]

    def test_accepts_date_objects_and_rejects_datetime(self, client: BioRxivClient) -> None:
        from datetime import date, datetime

        body = _response(_fixture("no_posts.json"))
        with patch.object(client.session, "get", return_value=body) as get:
            client.search("alpha", date_from=date(2019, 1, 1), date_to=date(2019, 1, 1))
        assert "/2019-01-01/2019-01-01/0/json" in get.call_args.args[0]

        with pytest.raises(ValueError, match="datetime"):
            client.search(
                "alpha",
                date_from=datetime(2019, 1, 1, 0, 0),
                date_to="2019-01-02",
            )

    def test_category_filter_forwarded_as_query_param(self, client: BioRxivClient) -> None:
        body = _response(_fixture("no_posts.json"))
        with patch.object(client.session, "get", return_value=body) as get:
            client.search(
                "alpha",
                date_from="2020-01-01",
                date_to="2020-01-02",
                category="cell biology",
            )
        assert get.call_args.kwargs["params"] == {"category": "cell_biology"}

    def test_unified_search_reports_coverage_info_per_server(self) -> None:
        def fake_get(url: str, **kwargs: Any) -> requests.Response:
            return _response(
                {
                    "messages": [{"status": "ok", "total": "90"}],
                    "collection": [
                        {
                            "doi": f"10.1101/{i}",
                            "title": "long covid",
                            "date": "2019-07-01",
                            "version": "1",
                        }
                        for i in range(30)
                    ],
                }
            )

        with (
            UnifiedSearch(sources=["biorxiv", "medrxiv"], rate_limit_delay=0) as searcher,
            patch("requests.Session.get", side_effect=fake_get) as get,
        ):
            _, report = searcher.search(
                "long covid",
                limit=200,
                date_from="2018-01-01",
                date_to="2019-12-31",
                max_pages=2,
                diagnostics=True,
            )

        urls = [c.args[0] for c in get.call_args_list]
        assert any("/biorxiv/2018-01-01/2019-12-31/" in u for u in urls)
        assert any("/medrxiv/2019-06-06/2019-12-31/" in u for u in urls)

        status = report.metadata["source_status"]
        json.dumps(status)
        assert status["biorxiv"]["search_info"]["date_clamped"] is False
        assert status["medrxiv"]["search_info"]["date_clamped"] is True
        assert status["biorxiv"]["search_info"]["truncated"] is True
        assert status["biorxiv"]["search_info"]["pages_fetched"] == 2
        assert status["biorxiv"]["search_info"]["unread_records"] == 30

    def test_unknown_category_raises(self, client: BioRxivClient) -> None:
        message = {"status": "ok", "total": 1, "category": "all"}
        body = _response({"messages": [message], "collection": [{"title": "alpha"}]})
        with (
            patch.object(client.session, "get", return_value=body),
            pytest.raises(ValueError, match="unknown bioRxiv category 'cell_biol'"),
        ):
            client.search("alpha", category="cell_biol", **WINDOW)
        assert client.last_search_info is None

    def test_echoed_category_is_accepted(self, client: BioRxivClient) -> None:
        message = {"status": "ok", "total": 1, "category": "cell biology"}
        record = {"doi": "10.1101/1", "title": "alpha", "version": "1"}
        body = _response({"messages": [message], "collection": [record]})
        with patch.object(client.session, "get", return_value=body):
            assert len(client.search("alpha", category="Cell Biology", **WINDOW)) == 1

    @pytest.mark.parametrize("first_response", [("<html>", 200), ("not found", 404)])
    def test_failed_first_page_raises(
        self, client: BioRxivClient, first_response: tuple[str, int]
    ) -> None:
        with (
            patch.object(client.session, "get", return_value=_response(*first_response)),
            pytest.raises(ParsingError, match="Unexpected bioRxiv API response"),
        ):
            client.search("paper", **WINDOW)
        assert client.last_search_info is None

    def test_overridden_max_pages_constant_applies(self, client: BioRxivClient) -> None:
        client.MAX_PAGES = 3
        with patch.object(client.session, "get", side_effect=_listing(3000)) as get:
            client.search("paper", limit=10_000, **WINDOW)
        assert get.call_count == 3

    def test_unified_search_calls_an_overridden_search(self) -> None:
        class Empty(BioRxivClient):
            def search(
                self, query: str, limit: int = 25, sort: str | None = None, **kwargs: Any
            ) -> list[LiteratureResult]:
                return []

        with (
            UnifiedSearch(sources=["biorxiv"], rate_limit_delay=0) as searcher,
            patch.object(searcher, "_get_or_init_clients", return_value={"biorxiv": Empty()}),
            patch("requests.Session.get") as get,
        ):
            results, _ = searcher.search("paper", **WINDOW)
        assert results == []
        get.assert_not_called()

    def test_empty_date_strings_mean_not_set(self, client: BioRxivClient) -> None:
        body = _response(_fixture("no_posts.json"))
        with patch.object(client.session, "get", return_value=body) as get:
            client.search("alpha", date_from="", date_to="")
        assert client.last_search_info is not None
        start = client.last_search_info["date_from"]
        end = client.last_search_info["date_to"]
        assert f"/{start}/{end}/0/json" in get.call_args.args[0]

    def test_doi_lookup_reports_the_same_keys(self, client: BioRxivClient) -> None:
        body = _response(_fixture("no_posts.json"))
        with patch.object(client.session, "get", return_value=body):
            client.search("alpha", **WINDOW)
            window_keys = set(client.last_search_info or {})
            client.search("10.1101/339747")
        assert client.last_search_info is not None
        assert set(client.last_search_info) == window_keys | {"mode"}
        assert client.last_search_info["date_clamped"] is None
