"""
Common base class for API clients.

Provides shared infrastructure for HTTP session management, retries, caching,
and resource cleanup. This base class is designed to be inherited by specialized
clients for enrichment, search, and other API interactions.

Intended for use with external APIs (CrossRef, OpenAlex, PubMed, etc.).
For Europe PMC internal services, use `pyeuropepmc.core.base.BaseAPIClient` instead.
"""

import logging
import threading
import time
from typing import Any

import requests
from urllib3.util import Retry

from pyeuropepmc._useragent import get_user_agent
from pyeuropepmc.cache.cache import CacheBackend, CacheConfig
from pyeuropepmc.core import network

logger = logging.getLogger(__name__)

__all__ = ["BaseHTTPClient", "BaseAPIClient", "get_user_agent"]


class BaseHTTPClient:
    """
    Common base class for API clients.

    Provides shared functionality including:
    - HTTP session management
    - Retry configuration via the session adapter (which also falls back from a dead IPv6 address)
    - Response caching
    - Context manager support
    - Resource cleanup

    This is a minimal base class focused on common infrastructure.
    Specialized clients should extend this with their specific functionality.

    Attributes
    ----------
    base_url : str
        Base URL for the API
    rate_limit_delay : float
        Delay between requests in seconds
    timeout : int
        Request timeout in seconds
    """

    def __init__(
        self,
        base_url: str,
        rate_limit_delay: float = 1.0,
        timeout: int = 15,
        cache_config: CacheConfig | None = None,
        user_agent: str | None = None,
        api_key_missing: bool = False,
    ) -> None:
        """
        Initialize the API client.

        Parameters
        ----------
        base_url : str
            Base URL for the API
        rate_limit_delay : float, optional
            Delay between requests in seconds (default: 1.0)
        timeout : int, optional
            Request timeout in seconds (default: 15)
        cache_config : CacheConfig, optional
            Cache configuration. If None, caching is disabled.
        user_agent : str, optional
            Custom User-Agent header. If None, uses default.
        api_key_missing : bool, optional
            Whether API key is missing (affects rate limiting behavior).
            If True, uses 3x more conservative rate limiting.
        """
        self.base_url = base_url.rstrip("/")
        self.rate_limit_delay = rate_limit_delay
        self.timeout = timeout
        self.api_key_missing = api_key_missing
        self._throttle_lock = threading.Lock()
        self._next_request_at = 0.0
        self.session = requests.Session()

        # Set default user agent
        if user_agent is None:
            user_agent = get_user_agent()
        self.session.headers.update({"User-Agent": user_agent})

        # Configure retries for common transient errors
        retry_strategy = Retry(
            total=3,
            status_forcelist=[500, 502, 503, 504],
            allowed_methods=["HEAD", "GET", "OPTIONS", "POST"],
            backoff_factor=1,
            raise_on_status=False,
            # urllib3 honours a server-supplied `Retry-After` by sleeping
            # INSIDE session.get(), where the caller's `timeout` cannot reach
            # it. A service answering 429 with `Retry-After: 60` therefore cost
            # 3 x 60s per request regardless of timeout - measured at 180s for
            # a client constructed with timeout=5, which is what killed the
            # DOAJ functional tests at pytest's 120s cap.
            # 429 is handled by the retry loop in features/search/base.py,
            # which applies the same backoff against an overall deadline, so
            # this only removes a duplicate and unbounded wait.
            respect_retry_after_header=False,
        )
        network.mount(self.session, max_retries=retry_strategy)

        # Initialize cache
        if cache_config is None:
            cache_config = CacheConfig(enabled=False)
        self._cache = CacheBackend(cache_config)

        logger.info(
            "%s initialized with cache %s",
            self.__class__.__name__,
            "enabled" if cache_config.enabled else "disabled",
        )

    def _wait_turn(self) -> None:
        """Block until ``rate_limit_delay`` seconds have passed since the previous request of
        this client started, whichever thread made it.

        Each caller reserves the next free slot under a lock, so requests from several threads
        leave ``rate_limit_delay`` apart instead of together. The first request does not wait.
        """
        with self._throttle_lock:
            now = time.monotonic()
            start = max(now, self._next_request_at)
            self._next_request_at = start + max(0.0, self.rate_limit_delay)
        if start > now:
            time.sleep(start - now)

    def _set_email_header(self, email: str, header: str = "mailto") -> None:
        """
        Add email to headers for polite pool access.

        Many APIs (CrossRef, DataCite, OpenAlex) offer faster response times
        for requests that include an email address for contact purposes.

        Parameters
        ----------
        email : str
            Email address for polite pool
        header : str, optional
            Header name (default: 'mailto' for CrossRef, 'User-Agent' for DataCite/OpenAlex)
        """
        if email:
            if header == "User-Agent":
                # For APIs that include email in User-Agent
                current_ua = str(self.session.headers.get("User-Agent", ""))
                if email not in current_ua:
                    self.session.headers.update(
                        {"User-Agent": f"{current_ua.rstrip('; ')}; mailto:{email}"}
                    )
            else:
                # For APIs with dedicated email header
                self.session.headers.update({header: email})
            logger.info("Enabled polite pool with a contact address")

    # ------------------------------------------------------------------
    # Context manager
    # ------------------------------------------------------------------

    def __enter__(self) -> "BaseHTTPClient":
        """Enter context manager."""
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Exit context manager and clean up resources."""
        self.close()

    def close(self) -> None:
        """Close the client and release resources (idempotent)."""
        if self.session is not None:
            self.session.close()
        if self._cache:
            self._cache.close()


# Backward-compat alias: this class was originally named ``BaseAPIClient`` (it
# clashed with the unrelated ``pyeuropepmc.core.base.BaseAPIClient``).
BaseAPIClient = BaseHTTPClient
