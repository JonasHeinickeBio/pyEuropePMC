"""Idle timeout of the stdio MCP server: exit when no request has arrived for a while.

The process leaves with ``os._exit``. The SDK reads stdin in a worker thread that cannot be
cancelled, so a normal shutdown would wait for the client to close the pipe.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterator
import contextlib
import logging
import os
import sys
import threading
import time
from typing import Any

logger = logging.getLogger("pyeuropepmc.mcp")


class IdleTimer:
    """Time since the last request ended; it does not run while a request is in progress."""

    def __init__(self, timeout: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.timeout = timeout
        self._clock = clock
        self._lock = threading.Lock()
        self._active = 0
        self._since = clock()

    @contextlib.contextmanager
    def request(self) -> Iterator[None]:
        with self._lock:
            self._active += 1
        try:
            yield
        finally:
            with self._lock:
                self._active -= 1
                self._since = self._clock()

    def remaining(self) -> float:
        """Seconds until the timeout; zero or less means the server has been idle that long."""
        with self._lock:
            if self._active:
                return self.timeout
            return self._since + self.timeout - self._clock()


def track_requests(server: Any, timer: IdleTimer, sdk2: bool) -> None:
    """Report every request of an ``MCPServer`` (SDK 2.x) or ``FastMCP`` (1.x) to ``timer``."""
    if sdk2:

        async def middleware(ctx: Any, call_next: Callable[[Any], Awaitable[Any]]) -> Any:
            with timer.request():
                return await call_next(ctx)

        server._lowlevel_server.middleware.append(middleware)
        return

    def tracked(handler: Callable[[Any], Awaitable[Any]]) -> Callable[[Any], Awaitable[Any]]:
        async def wrapper(request: Any) -> Any:
            with timer.request():
                return await handler(request)

        return wrapper

    handlers = server._mcp_server.request_handlers  # pragma: no cover - the "mcp 1.x" CI job
    for request_type, handler in list(handlers.items()):  # pragma: no cover
        handlers[request_type] = tracked(handler)


def watch(
    timer: IdleTimer,
    on_idle: Callable[[], None],
    wait: Callable[[float], None] = time.sleep,
) -> None:
    """Block until ``timer`` runs out, then call ``on_idle``."""
    while (remaining := timer.remaining()) > 0:
        wait(remaining)
    on_idle()


def _exit_idle(timeout: float) -> None:
    logger.info("no request for %g s: exiting", timeout)
    logging.shutdown()
    sys.stderr.flush()
    os._exit(0)


def start(server: Any, timeout: float, sdk2: bool) -> None:
    """Exit the process with status 0 once ``server`` has been idle for ``timeout`` seconds."""
    timer = IdleTimer(timeout)
    track_requests(server, timer, sdk2)
    threading.Thread(
        target=watch,
        args=(timer, lambda: _exit_idle(timeout)),
        name="mcp-idle-timeout",
        daemon=True,
    ).start()
