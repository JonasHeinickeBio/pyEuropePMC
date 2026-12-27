"""Behaviour of ``FullTextClient.download_fulltext_batch_parallel`` with faked downloads."""

from __future__ import annotations

from collections.abc import Callable
import logging
from pathlib import Path
import threading
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from pyeuropepmc.core.error_codes import ErrorCodes
from pyeuropepmc.core.exceptions import FullTextError
from pyeuropepmc.features.fulltext.fulltext_client import FullTextClient

MODULE = "pyeuropepmc.features.fulltext.fulltext_client"


@pytest.fixture
def client():
    return FullTextClient(enable_cache=False)


def writes_file(pmcid: str, output_path: Path, session: Any, rate_limiter: Any) -> Path:
    output_path.write_bytes(b"12345")
    return output_path


def fake_download(client: FullTextClient, format_type: str, side_effect: Callable[..., Any]):
    return patch.object(client, f"_download_{format_type}_with_session", side_effect=side_effect)


def run(client: FullTextClient, pmcids: list[str], output_dir: Path, **kwargs: Any):
    kwargs.setdefault("show_progress", False)
    kwargs.setdefault("max_workers", 1)
    return client.download_fulltext_batch_parallel(pmcids, output_dir=output_dir, **kwargs)


def in_submission_order():
    """Make the result loop handle futures in the order they were submitted."""
    return patch(f"{MODULE}.as_completed", side_effect=iter)


@pytest.mark.parametrize("format_type", ["pdf", "xml", "html"])
def test_results_paths_and_counters(client, tmp_path, format_type, caplog):
    def download(pmcid, output_path, session, rate_limiter):
        if pmcid == "PMC2":
            return None
        return writes_file(pmcid, output_path, session, rate_limiter)

    target = tmp_path / "new" / "dir"
    with fake_download(client, format_type, download), caplog.at_level(logging.INFO):
        results = run(client, ["PMC1", "PMC2", "3"], target, format_type=format_type)

    assert results == {
        "PMC1": target / f"PMC1.{format_type}",
        "PMC2": None,
        "3": target / f"PMC3.{format_type}",
    }
    stats = client.download_stats
    assert set(stats) == {
        "total_items",
        "format_type",
        "max_workers",
        "start_time",
        "end_time",
        "total_time_seconds",
        "avg_speed",
        "success_rate",
        "worker_stats",
        "global_stats",
    }
    assert stats["total_items"] == 3
    assert stats["format_type"] == format_type
    assert stats["end_time"]
    assert stats["success_rate"] == pytest.approx(2 / 3)
    assert stats["global_stats"] == {
        "total_requests": 3,
        "total_successes": 2,
        "total_failures": 1,
    }
    assert "2 successful, 1 failed" in caplog.text


def test_worker_ids_rotate_and_each_has_a_rate_limiter(client, tmp_path):
    seen: dict[str, int] = {}

    def download(pmcid, output_path, session, rate_limiter):
        seen[pmcid] = rate_limiter.worker_id
        return writes_file(pmcid, output_path, session, rate_limiter)

    with fake_download(client, "pdf", download):
        run(client, ["1", "2", "3"], tmp_path, max_workers=2)

    assert seen == {"1": 0, "2": 1, "3": 0}
    worker_stats = client.download_stats["worker_stats"]
    assert [worker_stats[i]["requests"] for i in (0, 1)] == [2, 1]


def test_output_dir_defaults_to_the_current_directory(client, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with fake_download(client, "pdf", writes_file):
        results = client.download_fulltext_batch_parallel(["1"], show_progress=False)

    assert results == {"1": tmp_path / "PMC1.pdf"}


@pytest.mark.parametrize(
    "error",
    [RuntimeError("boom"), FullTextError(ErrorCodes.FULL005, context={"error": "boom"})],
)
def test_failed_item_does_not_stop_the_others(client, tmp_path, error):
    def download(pmcid, output_path, session, rate_limiter):
        if pmcid == "1":
            raise error
        return writes_file(pmcid, output_path, session, rate_limiter)

    with fake_download(client, "pdf", download):
        results = run(client, ["1", "not-an-id", "3"], tmp_path)

    assert results == {"1": None, "not-an-id": None, "3": tmp_path / "PMC3.pdf"}
    assert client.download_stats["global_stats"] == {
        "total_requests": 3,
        "total_successes": 1,
        "total_failures": 2,
    }


def test_unsupported_format_fails_every_item(client, tmp_path):
    results = run(client, ["1", "2"], tmp_path, format_type="docx")

    assert results == {"1": None, "2": None}
    assert client.download_stats["global_stats"]["total_failures"] == 2


@pytest.mark.parametrize("show_progress", [False, True])
def test_skip_errors_false_raises_after_the_other_items_ran(client, tmp_path, show_progress):
    attempted: list[str] = []

    def download(pmcid, output_path, session, rate_limiter):
        attempted.append(pmcid)
        if pmcid == "1":
            raise RuntimeError("boom")
        return writes_file(pmcid, output_path, session, rate_limiter)

    with (
        fake_download(client, "pdf", download),
        in_submission_order(),
        patch(f"{MODULE}.tqdm"),
        pytest.raises(FullTextError) as raised,
    ):
        run(client, ["1", "2"], tmp_path, skip_errors=False, show_progress=show_progress)

    assert raised.value.error_code == ErrorCodes.FULL001
    assert attempted == ["1", "2"]
    stats = client.download_stats
    # counted once by the worker and once by the result loop
    assert stats["worker_stats"][0]["failures"] == 2
    assert stats["end_time"] == ""
    assert stats["global_stats"]["total_requests"] == 0


@pytest.mark.parametrize("show_progress", [False, True])
def test_unreadable_result_drops_the_remaining_items(client, tmp_path, show_progress):
    """A result that cannot be stat'ed stops collection, although the rest is downloaded."""

    def download(pmcid, output_path, session, rate_limiter):
        if pmcid == "1":
            return output_path
        return writes_file(pmcid, output_path, session, rate_limiter)

    with (
        fake_download(client, "pdf", download),
        in_submission_order(),
        patch(f"{MODULE}.tqdm"),
    ):
        results = run(client, ["1", "2", "3"], tmp_path, show_progress=show_progress)

    assert results == {"1": None}
    assert (tmp_path / "PMC3.pdf").exists()
    assert client.download_stats["global_stats"] == {
        "total_requests": 3,
        "total_successes": 3,
        "total_failures": 1,
    }
    assert client.download_stats["success_rate"] == 1.0


def test_results_are_ordered_by_completion(client, tmp_path):
    with (
        fake_download(client, "pdf", writes_file),
        patch(f"{MODULE}.as_completed", side_effect=lambda futures: reversed(list(futures))),
    ):
        results = run(client, ["1", "2", "3"], tmp_path)

    assert list(results) == ["3", "2", "1"]


def test_keyboard_interrupt_propagates_and_closes_sessions(client, tmp_path):
    session = MagicMock()

    def download(pmcid, output_path, used, rate_limiter):
        raise KeyboardInterrupt

    with (
        fake_download(client, "pdf", download),
        patch(f"{MODULE}.Session", return_value=session),
        pytest.raises(KeyboardInterrupt),
    ):
        run(client, ["1"], tmp_path)

    session.close.assert_called_once_with()


def test_one_session_per_worker_thread_closed_afterwards(client, tmp_path):
    sessions: list[MagicMock] = []
    used: set[tuple[int, int]] = set()
    both_running = threading.Barrier(2, timeout=10)

    def new_session() -> MagicMock:
        sessions.append(MagicMock())
        return sessions[-1]

    def download(pmcid, output_path, session, rate_limiter):
        both_running.wait()
        used.add((threading.get_ident(), id(session)))
        return writes_file(pmcid, output_path, session, rate_limiter)

    with fake_download(client, "pdf", download), patch(f"{MODULE}.Session", new_session):
        run(client, ["1", "2", "3", "4"], tmp_path, max_workers=2)

    assert len(sessions) == 2
    assert len(used) == 2
    for session in sessions:
        session.headers.update.assert_called_once()
        assert "User-Agent" in session.headers.update.call_args.args[0]
        session.close.assert_called_once_with()


def test_progress_bar(client, tmp_path):
    with (
        fake_download(client, "pdf", writes_file),
        in_submission_order(),
        patch(f"{MODULE}.tqdm") as tqdm,
    ):
        run(client, ["1", "2"], tmp_path, show_progress=True)

    tqdm.assert_called_once_with(
        total=2, desc="Parallel Download ( Workers: 1 )", unit="item", dynamic_ncols=True
    )
    pbar = tqdm.return_value.__enter__.return_value
    assert [c.args for c in pbar.update.call_args_list] == [(1,), (1,)]
    postfix = pbar.set_postfix.call_args.args[0]
    assert list(postfix) == ["worker", "success", "failed", "speed"]
    assert (postfix["worker"], postfix["success"], postfix["failed"]) == (0, 2, 0)
    assert postfix["speed"].endswith(" items/s")


def test_no_progress_bar_when_disabled(client, tmp_path):
    with fake_download(client, "pdf", writes_file), patch(f"{MODULE}.tqdm") as tqdm:
        run(client, ["1"], tmp_path)

    tqdm.assert_not_called()
