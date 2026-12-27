from collections.abc import Generator
import contextlib
import logging
import threading
import time
from typing import Any

import backoff
import requests

from pyeuropepmc._useragent import get_user_agent, mask_contact_address

from . import network
from .error_codes import ErrorCodes, error_code_for_status
from .exceptions import APIClientError, ValidationError
from .retry_after import retry_after_of

__all__ = ["BaseAPIClient", "APIClientError", "RETRYABLE_STATUS_CODES", "RETRY_AFTER_MAX_WAIT"]

# A library must not configure logging on behalf of the application importing
# it, so the package logger gets a NullHandler and nothing else. Applications
# that want to see the log output call ``pyeuropepmc.configure_logging()`` or
# configure the ``pyeuropepmc`` logger themselves.
logging.getLogger("pyeuropepmc").addHandler(logging.NullHandler())

# HTTP statuses worth a second attempt. Every other status (404, 403, 400, ...)
# fails the same way however often the request is repeated, so retrying it only
# delays the error the caller is waiting for.
RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({408, 425, 429, 500, 502, 503, 504})

#: Longest ``Retry-After`` a request waits out. A server that asks for more is not asked again:
#: the error is raised with the advice in ``context["retry_after"]`` for the caller to act on.
RETRY_AFTER_MAX_WAIT: float = 30.0

# Transport failures the backoff decorator retries. They have to escape the
# decorated function unchanged -- translating them into APIClientError inside it
# is what used to make the retries unreachable.
_RETRYABLE_EXCEPTIONS = (requests.ConnectionError, requests.Timeout, requests.HTTPError)


def _is_not_retryable(exc: Exception) -> bool:
    """Tell ``backoff`` to give up on HTTP errors that a retry cannot fix."""
    if not isinstance(exc, requests.HTTPError):
        return False
    response = exc.response
    if response is None:
        return True
    if response.status_code not in RETRYABLE_STATUS_CODES:
        return True
    advised = retry_after_of(exc)
    return advised is not None and advised > RETRY_AFTER_MAX_WAIT


def _retry_delays() -> Generator[float, BaseException | None, None]:
    """Seconds to wait between attempts: 1, 2, 4, 8 -- or what the server asked for.

    ``backoff`` sends the exception that caused the retry into the generator; a ``Retry-After``
    on its response replaces the exponential step, since the server knows when it will be ready.
    """
    exc = yield 0.0  # advance past backoff's initial send
    attempt = 0
    while True:
        advised = retry_after_of(exc) if exc is not None else None
        exc = yield advised if advised is not None else float(1 << attempt)
        attempt += 1


def _log_backoff(details: Any) -> None:
    """Log a retry that is about to be made."""
    BaseAPIClient.logger.warning(
        "Backing off %ss after %s tries calling %s for %s",
        details.get("wait", "unknown"),
        details["tries"],
        details["target"].__name__,
        mask_contact_address(details["kwargs"].get("url", "?")),
    )


def _log_giveup(details: Any) -> None:
    """Log a request that has exhausted its retries."""
    BaseAPIClient.logger.error(
        "Giving up after %s tries calling %s for %s",
        details["tries"],
        details["target"].__name__,
        mask_contact_address(details["kwargs"].get("url", "?")),
    )


_retry_on_transport_error = backoff.on_exception(
    _retry_delays,
    _RETRYABLE_EXCEPTIONS,
    max_tries=5,
    jitter=None,
    giveup=_is_not_retryable,
    on_backoff=_log_backoff,
    on_giveup=_log_giveup,
    # backoff's own log lines repeat ours with the exception text, which holds the full URL.
    logger=None,
)


class BaseAPIClient:
    BASE_URL: str = "https://www.ebi.ac.uk/europepmc/webservices/rest/"
    DEFAULT_TIMEOUT: int = 15
    #: One GET exchange at a time per client. ``requests.Session`` is not documented as safe for
    #: concurrent use (cookie jar, redirect cache), so a client that several threads share, as
    #: the MCP server's search client is, sets this. The politeness delay after a request stays
    #: outside the lock, so waiting overlaps between threads.
    serialize_requests: bool = False
    logger = logging.getLogger(__name__)

    def __init__(self, rate_limit_delay: float = 1.0) -> None:
        self.rate_limit_delay: float = rate_limit_delay
        self._request_lock = threading.Lock()
        self.session: requests.Session | None = network.new_session()

        self.session.headers.update({"User-Agent": get_user_agent()})

    def __repr__(self) -> str:
        """Return a string representation of the client."""
        status = "closed" if self.is_closed else "active"
        return (
            f"{self.__class__.__name__}(rate_limit_delay={self.rate_limit_delay}, status={status})"
        )

    @_retry_on_transport_error
    def _send_get(
        self,
        session: requests.Session,
        *,
        url: str,
        params: dict[str, Any] | None,
        stream: bool,
        timeout: float,
    ) -> requests.Response:
        """
        Send one GET request, retrying transport failures.

        Deliberately kept apart from :meth:`_get`: the backoff decorator can
        only see the ``requests`` exceptions while they are still ``requests``
        exceptions, so the translation into :class:`APIClientError` has to
        happen in the caller.
        """
        guard = self._request_lock if self.serialize_requests else contextlib.nullcontext()
        with guard:
            response: requests.Response = session.get(
                url, params=params, timeout=timeout, stream=stream
            )
        response.raise_for_status()
        return response

    def _get(
        self,
        endpoint: str,
        params: dict[str, Any] | None = None,
        stream: bool = False,
        timeout: float | None = None,
    ) -> requests.Response:
        """
        Robust GET request with retries and backoff.
        Raises APIClientError on failure.
        """
        if self.is_closed or self.session is None:
            raise APIClientError(ErrorCodes.FULL007)

        url: str = self.BASE_URL + endpoint
        safe_url = mask_contact_address(url)  # for logs and error context
        try:
            actual_timeout = timeout if timeout is not None else self.DEFAULT_TIMEOUT
            self.logger.debug(
                "GET request to %s with params=%s, stream=%s, timeout=%s",
                safe_url,
                params,
                stream,
                actual_timeout,
            )
            response = self._send_get(
                self.session, url=url, params=params, stream=stream, timeout=actual_timeout
            )
            self.logger.info(
                f"GET request to {safe_url} succeeded with status {response.status_code}"
            )
            return response
        except requests.HTTPError as e:
            # Map HTTP status codes to appropriate error codes
            status_code = e.response.status_code if e.response is not None else "unknown"
            # NET001 only when the status has no code of its own.
            error_code = error_code_for_status(status_code) or ErrorCodes.NET001

            context = {
                "url": safe_url,
                "status_code": status_code,
                "endpoint": mask_contact_address(endpoint),
            }
            self._note_retry_after(context, e)

            self.logger.error("[BaseAPIClient] GET request failed")
            raise APIClientError(error_code, context) from e
        except requests.RequestException as e:
            context = {
                "url": safe_url,
                "error": mask_contact_address(str(e)),
            }
            self.logger.error("[BaseAPIClient] Network request failed")
            raise APIClientError(ErrorCodes.NET001, context) from e
        finally:
            time.sleep(self.rate_limit_delay)

    @staticmethod
    def _note_retry_after(context: dict[str, Any], exc: requests.HTTPError) -> None:
        """Put the server's ``Retry-After`` (seconds) into an error context, when it sent one."""
        advised = retry_after_of(exc)
        if advised is not None:
            context["retry_after"] = advised

    def _get_error_context(self, endpoint: str, status_code: Any) -> str:
        """
        Provide context-specific error descriptions based on endpoint and status code.
        """
        endpoint_lower = endpoint.lower()

        # Handle XML endpoint errors
        if "fulltextxml" in endpoint_lower:
            return self._get_xml_error_context(endpoint, status_code)

        # Handle PDF endpoint errors
        if "pdf=render" in endpoint_lower:
            return self._get_pdf_render_error_context(status_code)

        if "ptpmcrender.fcgi" in endpoint_lower:
            return self._get_pdf_backend_error_context(status_code)

        # Generic error context
        return self._get_generic_error_context(status_code)

    def _get_xml_error_context(self, endpoint: str, status_code: Any) -> str:
        """Get error context for XML endpoints."""
        pmcid = endpoint.split("/")[0].replace("PMC", "")

        # Convert status_code to int for comparison if it's a string
        try:
            status_num = int(status_code) if status_code != "unknown" else 0
        except Exception as e:
            # Use ValidationError for type/format issues
            context = {
                "status_code": status_code,
                "original_exception": str(e),
            }
            raise ValidationError(
                ErrorCodes.VALID002,
                context=context,
                field_name="status_code",
                actual_value=status_code,
            ) from e

        error_messages = {
            404: (
                f"XML full text not available for PMC{pmcid} via REST API. "
                f"This typically means: (1) Article is not open access, "
                f"(2) Article doesn't have XML format available, "
                f"(3) PMC ID is invalid/doesn't exist, or "
                f"(4) Article is only available in bulk archives. "
                f"Attempting bulk FTP archive fallback..."
            ),
            403: (
                f"Access denied for PMC{pmcid} XML content. "
                f"Article may be access-restricted, under embargo, or require special "
                f"permissions. Attempting bulk FTP archive fallback..."
            ),
            500: (
                "Internal server error from Europe PMC REST API. "
                "The service may be temporarily experiencing issues. "
                "Attempting bulk FTP archive fallback..."
            ),
        }
        return error_messages.get(
            status_num,
            f"XML request failed for PMC{pmcid} with status {status_code}. "
            f"Attempting bulk FTP archive fallback...",
        )

    def _get_pdf_render_error_context(self, status_code: Any) -> str:
        """Get error context for PDF render endpoints."""
        error_messages = {
            404: (
                "PDF not available via render endpoint. "
                "Article may not have PDF format or may be access-restricted. "
                "Attempting backend service fallback..."
            ),
            403: (
                "PDF access denied via render endpoint. "
                "Article may be under embargo or require special permissions. "
                "Attempting alternative download methods..."
            ),
            500: (
                "PDF render service experiencing internal errors. "
                "Attempting backend service fallback..."
            ),
        }
        return error_messages.get(
            status_code,
            f"PDF render request failed with status {status_code}. Attempting fallback methods...",
        )

    def _get_pdf_backend_error_context(self, status_code: Any) -> str:
        """Get error context for PDF backend endpoints."""
        error_messages = {
            404: (
                "PDF not available via backend service. "
                "Article may not have PDF format available. "
                "Attempting ZIP archive fallback..."
            ),
            403: (
                "PDF access denied via backend service. "
                "Article may be access-restricted. "
                "Attempting ZIP archive fallback..."
            ),
            500: (
                "PDF backend service experiencing internal errors. "
                "Attempting ZIP archive fallback..."
            ),
        }
        return error_messages.get(
            status_code,
            f"PDF backend request failed with status {status_code}. "
            f"Attempting ZIP archive fallback...",
        )

    def _get_generic_error_context(self, status_code: Any) -> str:
        """Get generic error context for unknown endpoints."""
        error_messages = {
            404: (
                "Resource not found. The requested content may not exist, "
                "may have been moved, or the endpoint URL may be incorrect."
            ),
            403: (
                "Access forbidden. The content may be access-restricted, "
                "require authentication, or your IP may be blocked."
            ),
            500: (
                "Internal server error. The Europe PMC service may be "
                "temporarily experiencing issues. Try again later."
            ),
            429: (
                "Rate limit exceeded. Too many requests sent in a short time. "
                "Please wait before making more requests."
            ),
            502: (
                "Bad gateway. The Europe PMC service may be temporarily unavailable. "
                "Try again in a few minutes."
            ),
            503: (
                "Service unavailable. The Europe PMC service is temporarily down "
                "for maintenance. Try again later."
            ),
        }
        return error_messages.get(
            status_code,
            f"Request failed with HTTP status {status_code}. "
            f"Check the Europe PMC API documentation for more information.",
        )

    @_retry_on_transport_error
    def _send_post(
        self,
        session: requests.Session,
        *,
        url: str,
        data: dict[str, Any],
        headers: dict[str, str] | None,
        timeout: float,
    ) -> requests.Response:
        """Send one POST request, retrying transport failures (see :meth:`_send_get`)."""
        response: requests.Response = session.post(
            url, data=data, headers=headers, timeout=timeout
        )
        response.raise_for_status()
        return response

    def _post(
        self, endpoint: str, data: dict[str, Any], headers: dict[str, str] | None = None
    ) -> requests.Response:
        """
        Robust POST request with retries and backoff.
        Raises APIClientError on failure.
        """
        if self.is_closed or self.session is None:
            raise APIClientError(ErrorCodes.FULL007)

        url: str = self.BASE_URL + endpoint
        safe_url = mask_contact_address(url)  # for logs and error context
        try:
            self.logger.debug(f"POST request to {safe_url} with data={data} and headers={headers}")
            response = self._send_post(
                self.session,
                url=url,
                data=data,
                headers=headers,
                timeout=self.DEFAULT_TIMEOUT,
            )
            self.logger.info(
                f"POST request to {safe_url} succeeded with status {response.status_code}"
            )
            return response
        except requests.HTTPError as e:
            # Map HTTP status codes to appropriate error codes. "is not None":
            # a Response for a 4xx/5xx is falsy (Response.__bool__ is .ok).
            status_code = e.response.status_code if e.response is not None else "unknown"
            # NET001 only when the status has no code of its own.
            error_code = error_code_for_status(status_code) or ErrorCodes.NET001

            context = {
                "url": safe_url,
                "status_code": status_code,
                "endpoint": mask_contact_address(endpoint),
                "method": "POST",
            }
            self._note_retry_after(context, e)

            self.logger.error("[BaseAPIClient] POST request failed")
            raise APIClientError(error_code, context) from e
        except requests.RequestException as e:
            context = {
                "url": safe_url,
                "error": mask_contact_address(str(e)),
                "method": "POST",
            }
            self.logger.error("[BaseAPIClient] Network POST request failed")
            raise APIClientError(ErrorCodes.NET001, context) from e
        finally:
            time.sleep(self.rate_limit_delay)

    def __enter__(self) -> "BaseAPIClient":
        """Enter the runtime context for the context manager."""
        return self

    def __exit__(
        self, exc_type: type | None, exc_val: BaseException | None, exc_tb: object | None
    ) -> None:
        """Exit the runtime context and clean up resources."""
        self.close()

    def close(self) -> None:
        """Close the HTTP session and clean up resources."""
        if hasattr(self, "session") and self.session:
            self.logger.debug("Closing session")
            self.session.close()
            self.session = None  # Mark as closed

    @property
    def is_closed(self) -> bool:
        """Check if the session is closed."""
        return not hasattr(self, "session") or self.session is None
