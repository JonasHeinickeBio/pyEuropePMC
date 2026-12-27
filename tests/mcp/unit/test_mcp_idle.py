"""The idle timeout of the stdio MCP server."""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
from typing import Any
from unittest.mock import MagicMock

import pytest

from pyeuropepmc.mcp import _idle, server as srv

ENV = "PYEUROPEPMC_MCP_IDLE_TIMEOUT"


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_timer_restarts_after_each_request_and_stops_during_one() -> None:
    clock = Clock()
    timer = _idle.IdleTimer(10, clock)
    clock.advance(4)
    assert timer.remaining() == 6

    with timer.request():
        clock.advance(100)
        assert timer.remaining() == 10

    assert timer.remaining() == 10
    clock.advance(10)
    assert timer.remaining() == 0


def test_watch_calls_on_idle_after_the_timeout() -> None:
    clock = Clock()
    idle_at: list[float] = []
    _idle.watch(_idle.IdleTimer(1, clock), lambda: idle_at.append(clock.now), wait=clock.advance)
    assert idle_at == [1]


async def _call_tool(server: Any, name: str) -> None:
    if srv._MCP_SDK_2:
        from mcp import Client

        async with Client(server) as client:
            result = await client.call_tool(name, {})
        assert not result.is_error, result.content
    else:  # pragma: no cover - the "mcp 1.x" CI job
        from mcp.shared.memory import create_connected_server_and_client_session

        async with create_connected_server_and_client_session(server._mcp_server) as client:
            result = await client.call_tool(name, {})
        assert not result.isError, result.content


def test_a_running_tool_call_is_not_counted_as_idle() -> None:
    clock = Clock()
    timer = _idle.IdleTimer(1, clock)
    server = srv.MCPServer("idle-test")
    remaining_during_call: list[float] = []

    @server.tool()
    def slow() -> str:
        clock.advance(100)
        remaining_during_call.append(timer.remaining())
        return "done"

    _idle.track_requests(server, timer, srv._MCP_SDK_2)
    asyncio.run(_call_tool(server, "slow"))

    assert remaining_during_call == [1]
    assert timer.remaining() == 1


def test_option_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV, raising=False)
    assert srv._build_arg_parser().parse_args([]).idle_timeout == 0


def test_option_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV, "900")
    assert srv._build_arg_parser().parse_args([]).idle_timeout == 900
    assert srv._build_arg_parser().parse_args(["--idle-timeout", "5"]).idle_timeout == 5


@pytest.mark.parametrize("value", ["-1", "soon", "nan", "inf"])
def test_unusable_values_are_refused(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.delenv(ENV, raising=False)
    with pytest.raises(SystemExit):
        srv._build_arg_parser().parse_args([f"--idle-timeout={value}"])
    monkeypatch.setenv(ENV, value)
    with pytest.raises(SystemExit):
        srv._build_arg_parser().parse_args([])


@pytest.mark.parametrize(
    ("argv", "started"),
    [
        ([], False),
        (["--idle-timeout", "30"], True),
        (["--idle-timeout", "30", "--transport", "streamable-http"], False),
    ],
)
def test_only_stdio_with_the_option_starts_the_timeout(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    argv: list[str],
    started: bool,
) -> None:
    for name in (ENV, "PYEUROPEPMC_MCP_AUTH_TOKEN", "PYEUROPEPMC_MCP_AUTH_TOKEN_FILE"):
        monkeypatch.delenv(name, raising=False)
    start = MagicMock()
    monkeypatch.setattr(_idle, "start", start)
    monkeypatch.setattr(srv.mcp, "run", MagicMock())

    with caplog.at_level(logging.WARNING, logger="pyeuropepmc.mcp"):
        srv._serve(srv._build_arg_parser().parse_args(argv))

    assert start.called is started
    assert ("idle timeout is ignored" in caplog.text) is ("streamable-http" in argv)


def test_idle_stdio_server_exits_with_status_0() -> None:
    # stdin stays open, so the server cannot leave because of end of input
    env = {**os.environ, "PYEUROPEPMC_MCP_LOG_LEVEL": "INFO"}
    with subprocess.Popen(
        [sys.executable, "-m", "pyeuropepmc.mcp.server", "--idle-timeout", "0.1"],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        env=env,
    ) as process:
        try:
            assert process.wait(timeout=60) == 0
            assert b"no request for 0.1 s: exiting" in process.stderr.read()  # type: ignore[union-attr]
        finally:
            process.kill()
