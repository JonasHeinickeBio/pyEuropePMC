"""
Full text client for Europe PMC API.

This module provides functionality to download and access full text content
from Europe PMC, including PDF, XML, and HTML formats.
"""

import bisect
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager, suppress
from functools import partial
import gzip
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
from threading import Lock, local
import time
from typing import IO, Any, TypedDict, cast
from urllib.parse import urljoin, urlparse
import zipfile
import zlib

from defusedxml import DefusedXmlException
import defusedxml.ElementTree as DefusedET
import requests
from requests import Session
from tqdm import tqdm

from pyeuropepmc._useragent import get_user_agent
from pyeuropepmc.cache.cache import CacheBackend, CacheConfig
from pyeuropepmc.core.base import APIClientError, BaseAPIClient
from pyeuropepmc.core.error_codes import ErrorCodes
from pyeuropepmc.core.exceptions import FullTextError, UnpaywallError
from pyeuropepmc.features.fulltext.oa_pdf import open_public
from pyeuropepmc.features.fulltext.pdf_result import PdfResult, normalize_license
from pyeuropepmc.features.fulltext.supplementary import (
    MAX_SUPPLEMENTARY_BYTES,
    SupplementaryFile,
    extract_members,
    list_members,
)
from pyeuropepmc.features.literature.identifiers import (
    IdentifierResolution,
    IdentifierResolver,
)
from pyeuropepmc.utils.helpers import (
    DownloadTooLarge,
    atomic_download,
    atomic_write,
    copy_capped,
    write_validated,
)

logger = logging.getLogger(__name__)

# Type alias for strategy functions
StrategyFunc = Callable[[], Path | None | bool | str | dict[str, Any]]

# ``<article-id pub-id-type=...>`` values that carry the PMC ID. ``pmcaid`` and
# ``pmcaiid`` are PMC-internal article numbers, not the PMC ID, so they are left out.
_PMCID_ID_TYPES = frozenset({"pmc", "pmcid", "pmcid-ver"})

# Hosts a supplementary download may be redirected to
_EUROPE_PMC_HOSTS = frozenset({"www.ebi.ac.uk", "ftp.ebi.ac.uk", "europepmc.org"})


def _local_name(tag: object) -> str:
    """An element's tag without its ``{namespace}`` part (``""`` for comments/PIs)."""
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _has_pmcid(article: Any, normalized_pmcid: str) -> bool:
    """Whether *article*'s own ``<front>/<article-meta>`` carries the PMC ID.

    Only the article's own front matter counts: a ``<sub-article>`` or a
    ``<related-article>`` describes another document.
    """
    for front in article:
        if _local_name(front.tag) != "front":
            continue
        for meta in front:
            if _local_name(meta.tag) != "article-meta":
                continue
            for article_id in meta:
                if _local_name(article_id.tag) != "article-id":
                    continue
                if article_id.get("pub-id-type", "").lower() not in _PMCID_ID_TYPES:
                    continue
                # "PMC3257301", "3257301" and the versioned "PMC3257301.1" all match.
                value = (article_id.text or "").strip().upper().removeprefix("PMC")
                if value.split(".", 1)[0] == normalized_pmcid:
                    return True
    return False


def _extract_article_xml(stream: IO[bytes] | gzip.GzipFile, normalized_pmcid: str) -> str | None:
    """Return the ``<article>`` with PMC ID *normalized_pmcid* from an XML stream.

    *stream* is a single JATS article or an article set such as a Europe PMC
    open-access bulk archive. It is read incrementally and every other article is
    cleared once it has been checked, so memory use stays near one article.

    Returns
    -------
    str or None
        The article as a standalone XML document, or None if the stream has no
        article with that PMC ID.

    Raises
    ------
    xml.etree.ElementTree.ParseError
        If the stream is not well-formed XML.
    defusedxml.DefusedXmlException
        If the XML uses entity declarations or other constructs defusedxml refuses.
    """
    for _event, element in DefusedET.iterparse(stream, events=("end",)):
        if _local_name(element.tag) != "article":
            continue
        if _has_pmcid(element, normalized_pmcid):
            element.tail = None
            body = DefusedET.tostring(element, encoding="unicode")
            return f'<?xml version="1.0" encoding="UTF-8"?>\n{body}\n'
        element.clear()
    return None


def _display_pmcid(pmcid: str) -> str:
    """Return *pmcid* with exactly one ``PMC`` prefix, whether or not it had one."""
    text = str(pmcid).strip()
    return text if text.upper().startswith("PMC") else f"PMC{text}"


#: Largest XML accepted from a link that Unpaywall reports.
MAX_UNPAYWALL_XML_BYTES = 100 * 1024 * 1024


def _is_foreign(path: Path) -> bool:
    """Whether ``path``, or what it links to, exists and belongs to another user (POSIX)."""
    if not hasattr(os, "getuid") or not os.path.lexists(path):
        return False
    uid = os.getuid()
    return path.lstat().st_uid != uid or (path.exists() and path.stat().st_uid != uid)


def _make_private_dir(path: Path) -> bool:
    """Create ``path`` for the current user alone, or close it to others if it exists.

    Returns ``False`` if it belongs to somebody else. Windows keeps a temporary directory
    per user, so nothing is checked there.
    """
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not hasattr(os, "getuid"):
        return True
    if _is_foreign(path):
        return False
    if path.stat().st_mode & 0o077:
        path.chmod(0o700)
    return True


def looks_like_jats_xml(text: str) -> bool:
    """Heuristic: does *text* look like a JATS / PMC full-text XML document?

    Guards the download chain against caching HTML error pages or JSON error
    bodies that came back with a 200 status.
    """
    if not text:
        return False
    head = text.lstrip()[:2000].lower()
    if head.startswith(("{", "[", "<!doctype html", "<html")):
        return False
    if "<html" in head or "<body onload" in head:
        return False
    # Any XML-ish document that isn't an HTML page: an XML declaration, a JATS
    # <article>/<pmc-articleset>, a BioC <collection>, or just an opening tag.
    return head.startswith("<")


class WorkerStat(TypedDict):
    """TypedDict for worker statistics."""

    requests: int
    failures: int
    successes: int
    time_spent: float


class DownloadStats(TypedDict):
    """TypedDict for download statistics."""

    total_items: int
    format_type: str
    max_workers: int
    start_time: str
    end_time: str
    total_time_seconds: float
    avg_speed: float
    success_rate: float
    worker_stats: dict[int, WorkerStat]
    global_stats: dict[str, int]
    xml_sources: dict[str, str | None]


class ProgressInfo:
    """
    Progress information for batch operations.

    Contains comprehensive progress data for tracking batch downloads
    and long-running operations.
    """

    def __init__(
        self,
        total_items: int,
        current_item: int = 0,
        current_pmcid: str | None = None,
        status: str = "starting",
        successful_downloads: int = 0,
        failed_downloads: int = 0,
        cache_hits: int = 0,
        format_type: str = "unknown",
        start_time: float | None = None,
        current_file_size: int = 0,
        total_downloaded_bytes: int = 0,
    ):
        self.total_items = total_items
        self.current_item = current_item
        self.current_pmcid = current_pmcid
        self.status = status
        self.successful_downloads = successful_downloads
        self.failed_downloads = failed_downloads
        self.cache_hits = cache_hits
        self.format_type = format_type
        self.start_time = start_time or time.time()
        self.current_file_size = current_file_size
        self.total_downloaded_bytes = total_downloaded_bytes

    @property
    def progress_percent(self) -> float:
        """Calculate progress percentage."""
        if self.total_items == 0:
            return 0.0
        return (self.current_item / self.total_items) * 100

    @property
    def elapsed_time(self) -> float:
        """Calculate elapsed time in seconds."""
        return time.time() - self.start_time

    @property
    def estimated_total_time(self) -> float | None:
        """Estimate total time based on current progress."""
        if self.current_item == 0:
            return None
        return (self.elapsed_time / self.current_item) * self.total_items

    @property
    def estimated_remaining_time(self) -> float | None:
        """Estimate remaining time."""
        total_time = self.estimated_total_time
        if total_time is None:
            return None
        return max(0, total_time - self.elapsed_time)

    @property
    def completion_rate(self) -> float:
        """Calculate items completed per second."""
        if self.elapsed_time == 0:
            return 0.0
        return self.current_item / self.elapsed_time

    def to_dict(self) -> dict[str, int | float | str | None]:
        """Convert progress info to dictionary for easy serialization."""
        return {
            "total_items": self.total_items,
            "current_item": self.current_item,
            "current_pmcid": self.current_pmcid,
            "status": self.status,
            "progress_percent": self.progress_percent,
            "successful_downloads": self.successful_downloads,
            "failed_downloads": self.failed_downloads,
            "cache_hits": self.cache_hits,
            "format_type": self.format_type,
            "elapsed_time": self.elapsed_time,
            "estimated_remaining_time": self.estimated_remaining_time,
            "completion_rate": self.completion_rate,
            "current_file_size": self.current_file_size,
            "total_downloaded_bytes": self.total_downloaded_bytes,
        }

    def __str__(self) -> str:
        """Human-readable string representation."""
        parts = [
            f"Progress: {self.current_item}/{self.total_items} ({self.progress_percent:.1f}%)"
        ]
        if self.current_pmcid:
            parts.append(f"Current: {_display_pmcid(self.current_pmcid)}")
        parts.append(f"Status: {self.status}")
        return " - ".join(parts)


class DownloadReport:
    """
    Comprehensive download attempt tracking and reporting system.

    Tracks all download attempts with detailed error information,
    fallback chain results, and provides JSON export for analysis.
    """

    def __init__(self, pmcid: str):
        self.pmcid = pmcid
        self.timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        self.download_attempts: list[dict[str, Any]] = []
        self.fallback_chain: list[dict[str, Any]] = []
        self.overall_status: str = "pending"
        self.successful_method: str | None = None
        self.successful_path: str | None = None
        self.detailed_analysis: dict[str, Any] = {}

    def add_attempt(
        self,
        method: str,
        success: bool,
        path: str | None = None,
        error: str | None = None,
        error_code: str | None = None,
        details: dict[str, Any] | None = None,
        elapsed_seconds: float | None = None,
    ) -> None:
        """Add a download attempt to the report."""
        attempt = {
            "method": method,
            "success": success,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "path": path,
            "error": error,
            "error_code": error_code,
            "details": details or {},
            "elapsed_seconds": elapsed_seconds,
        }
        self.download_attempts.append(attempt)

        if success:
            self.overall_status = "success"
            self.successful_method = method
            self.successful_path = str(path) if path else None

    def add_fallback(self, chain_position: int, method: str, tried: bool, success: bool) -> None:
        """Add fallback chain status."""
        fallback = {
            "position": chain_position,
            "method": method,
            "tried": tried,
            "success": success,
        }
        self.fallback_chain.append(fallback)

    def set_detailed_analysis(self, analysis: dict[str, Any]) -> None:
        """Set detailed analysis data."""
        self.detailed_analysis = analysis

    def to_dict(self) -> dict[str, Any]:
        """Convert report to dictionary for JSON serialization."""
        return {
            "pmcid": self.pmcid,
            "timestamp": self.timestamp,
            "overall_status": self.overall_status,
            "successful_method": self.successful_method,
            "successful_path": self.successful_path,
            "download_attempts": self.download_attempts,
            "fallback_chain": self.fallback_chain,
            "detailed_analysis": self.detailed_analysis,
        }

    def to_json(self, indent: int = 2) -> str:
        """Convert report to JSON string."""
        return json.dumps(self.to_dict(), indent=indent)

    def save(self, output_path: str | Path) -> Path:
        """Save report to JSON file."""
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2)
        return output_path

    def __str__(self) -> str:
        """Human-readable summary."""
        lines = [
            f"Download Report for {self.pmcid}",
            f"Status: {self.overall_status}",
            f"Successful method: {self.successful_method or 'None'}",
            f"Total attempts: {len(self.download_attempts)}",
            "Attempts:",
        ]
        for attempt in self.download_attempts:
            status = "✓" if attempt["success"] else "✗"
            lines.append(f"  {status} {attempt['method']}")
            if attempt["error"]:
                lines.append(f"    Error: {attempt['error'][:100]}")
        return "\n".join(lines)


class RateLimiter:
    """
    Per-worker rate limiter with 80% threshold warnings.

    Tracks requests per second and warns when approaching rate limits.
    Each worker gets its own RateLimiter instance for independent tracking.
    """

    def __init__(self, worker_id: int, max_requests_per_second: float = 1.0):
        self.worker_id = worker_id
        self.max_requests_per_second = max_requests_per_second
        self.request_threshold = int(max_requests_per_second * 0.8)
        if self.request_threshold < 1:
            self.request_threshold = 1
        self.requests_made: int = 0
        self.window_start: float = time.time()
        self.warnings_issued: set[int] = set()
        self.lock = Lock()

    def check_and_record(self) -> bool:
        """
        Check if rate limit is approaching and record a request.

        Returns:
            True if request should proceed, False if rate limited
        """
        with self.lock:
            current_time = time.time()
            elapsed = current_time - self.window_start

            # Reset window if more than 1 second has passed
            if elapsed >= 1.0:
                self.requests_made = 0
                self.window_start = current_time
                elapsed = 0

            self.requests_made += 1

            # Check if approaching threshold (80%)
            if elapsed < 1.0 and self.requests_made >= self.request_threshold:
                warning_key = int(current_time)
                if warning_key not in self.warnings_issued:
                    self.warnings_issued.add(warning_key)
                    logger.warning(
                        f"Worker {self.worker_id} approaching rate limit: "
                        f"{self.requests_made}/{self.request_threshold} req/s "
                        f"(80% threshold)"
                    )
                return False

            return True

    def wait_if_needed(self) -> None:
        """Wait if rate limit is exceeded, enforcing the rate limit."""
        with self.lock:
            current_time = time.time()
            elapsed = current_time - self.window_start

            # Reset window if more than 1 second has passed
            if elapsed >= 1.0:
                self.requests_made = 0
                self.window_start = current_time

            # If we've hit the threshold, wait until the window resets
            if self.requests_made >= self.max_requests_per_second:
                sleep_time = 1.0 - elapsed
                if sleep_time > 0:
                    time.sleep(sleep_time)
                self.requests_made = 0
                self.window_start = time.time()

            self.requests_made += 1

    def get_stats(self) -> dict[str, Any]:
        """Get rate limiter statistics."""
        with self.lock:
            return {
                "worker_id": self.worker_id,
                "requests_made": self.requests_made,
                "window_start": self.window_start,
                "warnings_issued": len(self.warnings_issued),
            }


_PdfTooLarge = DownloadTooLarge


class FullTextClient(BaseAPIClient):
    """
    Client for accessing Europe PMC full text content.

    This client provides methods to download and access full text content
    in various formats (PDF, XML, HTML) with proper error handling and
    access permission management.

    Note: Only XML has a direct REST API endpoint. PDF and HTML use different mechanisms:
    - PDF: Uses render endpoint or backend render service
    - HTML: Uses web interface when available
    - XML: Uses REST API endpoint
    """

    # Europe PMC endpoints
    FULLTEXT_BASE_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/"
    XML_ENDPOINT = "PMC{pmcid}/fullTextXML"

    # PDF endpoints (no direct API)
    PDF_RENDER_URL = "https://europepmc.org/articles/PMC{pmcid}?pdf=render"
    PDF_BACKEND_URL = (
        "https://europepmc.org/backend/ptpmcrender.fcgi?accid=PMC{pmcid}&blobtype=pdf"
    )
    # NCBI's PMC Open Access Subset on AWS open data: one folder per article version,
    # PMC<id>.<version>/PMC<id>.<version>.pdf. Public, no key, and not behind the browser
    # check that europepmc.org puts in front of its PDF pages.
    PMC_CLOUD_URL = "https://pmc-oa-opendata.s3.amazonaws.com"
    # Europe PMC's bulk copy of the open-access PDFs on the EBI FTP server (plain HTTPS, no
    # browser check): one ZIP per article, in a folder per 10,000 PMC IDs (PMC3525259 is in
    # PMCxxxx353, PMC13710763 in PMCxxxx1372), so the URL follows from the ID alone.
    PDF_ZIP_URL = (
        "https://ftp.ebi.ac.uk/pub/databases/pmc/pdf/OA/PMCxxxx{batch:03d}/PMC{pmcid}.zip"
    )

    # europepmc.org answers scripted clients with a Cloudflare browser check (HTTP 403 and a
    # ``cf-mitigated: challenge`` header). It is not passed; once seen, the host's PDF steps
    # are skipped for this long so a batch does not knock on a closed door for every paper.
    CHALLENGE_COOLDOWN_SECONDS = 600
    _challenged_hosts: dict[str, float] = {}
    _challenged_lock = Lock()

    # HTML endpoints (no direct API)
    HTML_ARTICLE_URL_MED = "https://europepmc.org/article/MED/{medid}#free-full-text"
    HTML_ARTICLE_URL_PMC = "https://europepmc.org/article/PMC/{pmcid}#free-full-text"

    # XML bulk download FTP endpoints
    # Bulk XML archives of the open-access subset on the EBI FTP server (plain HTTPS). The same
    # files were served from europepmc.org/ftp/oa/ until that began answering scripted clients
    # with a browser check (HTTP 403).
    FTP_OA_BASE_URL = "https://ftp.ebi.ac.uk/pub/databases/pmc/oa/"
    # Archive naming pattern: PMC{start_id}_{end_id}.xml.gz
    # Archives contain XML files for PMC IDs in the range [start_id, end_id]

    download_stats: DownloadStats

    def __init__(
        self,
        rate_limit_delay: float = 1.0,
        enable_cache: bool = True,
        cache_dir: str | Path | None = None,
        cache_max_age_days: int = 30,
        verify_cached_files: bool = True,
        cache_config: CacheConfig | None = None,
        email: str | None = None,
    ) -> None:
        """
        Initialize the FullTextClient.

        Parameters
        ----------
        rate_limit_delay : float, optional
            Delay in seconds between requests to avoid hitting API rate limits (default is 1.0).
        enable_cache : bool, optional
            Whether to enable file caching to avoid re-downloading existing files
            (default is True).
        cache_dir : str or Path, optional
            Directory to use for caching downloaded files. If None, uses
            ``pyeuropepmc_cache`` in the system temp directory, which is kept private to the
            current user: file caching is turned off if another user owns it. A directory
            given here is used as it is.
        cache_max_age_days : int, optional
            Maximum age in days for cached files before they're considered stale
            (default is 30).
        verify_cached_files : bool, optional
            Whether to verify that cached files are valid and complete (default is True).
        cache_config : CacheConfig, optional
            Configuration for API response caching. If None, response caching is disabled.
            This is separate from file caching which is controlled by enable_cache.
        """
        # Per-thread state: a parallel download worker's session and ``last_xml_source``
        self._worker_local = local()
        super().__init__(rate_limit_delay=rate_limit_delay)

        # Contact e-mail for the Unpaywall "polite pool" (falls back to the
        # UNPAYWALL_EMAIL / CROSSREF_EMAIL env var). Unpaywall requires a real
        # address; without one the Unpaywall fallbacks are skipped.
        self.email = email or os.environ.get("UNPAYWALL_EMAIL") or os.environ.get("CROSSREF_EMAIL")

        # File cache configuration (for downloaded PDF/XML files)
        self.enable_cache = enable_cache
        self.cache_max_age_days = cache_max_age_days
        self.verify_cached_files = verify_cached_files

        self.cache_dir: Path | None = None
        # The default directory is in the shared temp dir, so its owner is checked
        self._default_cache_dir = cache_dir is None
        if enable_cache:
            if cache_dir is None:
                default_dir = Path(tempfile.gettempdir()) / "pyeuropepmc_cache"
                if _make_private_dir(default_dir):
                    self.cache_dir = default_dir
                else:
                    self.enable_cache = False
                    self.logger.warning(
                        f"File cache disabled: {default_dir} belongs to another user. "
                        "Pass cache_dir= to use a directory of your own."
                    )
            else:
                self.cache_dir = Path(cache_dir)
                self.cache_dir.mkdir(parents=True, exist_ok=True)

        if self.cache_dir:
            self.logger.info(f"File cache enabled: {self.cache_dir}")
        else:
            self.logger.info("File cache disabled")

        # API response cache (for availability checks and metadata)
        if cache_config is None:
            cache_config = CacheConfig(enabled=False)

        self._cache = CacheBackend(cache_config)
        cache_status = "enabled" if cache_config.enabled else "disabled"
        self.logger.info(f"API response cache {cache_status}")

    @property
    def session(self) -> Session | None:
        """The HTTP session of the calling thread.

        Inside a worker of :meth:`download_fulltext_batch_parallel` this is that worker's
        own session; everywhere else it is the client's session (``None`` once closed).
        """
        own: Session | None = getattr(self._worker_local, "session", None)
        return own if own is not None else self.__dict__["session"]

    @session.setter
    def session(self, value: Session | None) -> None:
        # Kept under the same name in __dict__ so that patch.object() can restore it
        self.__dict__["session"] = value

    @property
    def _pdf_http(self) -> Any:
        """What the PDF steps send requests through.

        A parallel download worker's own session; outside a worker the ``requests``
        module, so each request opens its own connection.
        """
        own: Session | None = getattr(self._worker_local, "session", None)
        return own if own is not None else requests

    @property
    def last_xml_source(self) -> str | None:
        """Source of the XML from this thread's last :meth:`download_xml_by_pmcid` call.

        ``None`` before the first call and after a failed one. For a parallel batch see
        ``download_stats["xml_sources"]``.
        """
        source: str | None = getattr(self._worker_local, "xml_source", None)
        return source

    @last_xml_source.setter
    def last_xml_source(self, value: str | None) -> None:
        self._worker_local.xml_source = value

    @contextmanager
    def _use_session(self, session: Session) -> Iterator[None]:
        """Make ``session`` the calling thread's session for the duration of the block."""
        previous = getattr(self._worker_local, "session", None)
        self._worker_local.session = session
        try:
            yield
        finally:
            self._worker_local.session = previous

    def __enter__(self) -> "FullTextClient":
        """Enter the runtime context for the context manager."""
        return self

    def __repr__(self) -> str:
        """Return a string representation of the client."""
        return super().__repr__()

    def _get_cache_path(self, pmcid: str, format_type: str) -> Path | None:
        """
        Get the cache file path for a given PMC ID and format.

        Parameters
        ----------
        pmcid : str
            Normalized PMC ID
        format_type : str
            File format ('pdf', 'xml', 'html')

        Returns
        -------
        Path or None
            Cache file path if caching is enabled, None otherwise. Also None if, in the
            default cache directory, the folder or file belongs to another user.
        """
        if not self.enable_cache or not self.cache_dir:
            return None

        # Create format-specific subdirectory
        format_dir = self.cache_dir / format_type
        cache_path = format_dir / f"PMC{pmcid}.{format_type}"
        if not self._default_cache_dir:
            format_dir.mkdir(exist_ok=True)
        elif not _make_private_dir(format_dir) or _is_foreign(cache_path):
            self.logger.warning(f"Not using {cache_path}: it belongs to another user")
            return None
        return cache_path

    def _is_cached_file_valid(self, cache_path: Path) -> bool:
        """
        Check if a cached file is valid and not stale.

        Parameters
        ----------
        cache_path : Path
            Path to the cached file

        Returns
        -------
        bool
            True if file is valid and fresh, False otherwise
        """
        if not cache_path.exists():
            return False

        # Check file size (must be non-empty)
        if cache_path.stat().st_size == 0:
            self.logger.warning(f"Cached file is empty: {cache_path}")
            return False

        # Check file age
        file_age_days = (time.time() - cache_path.stat().st_mtime) / (24 * 3600)
        if file_age_days > self.cache_max_age_days:
            self.logger.info(f"Cached file is stale ({file_age_days:.1f} days): {cache_path}")
            return False

        # Additional format-specific validation if enabled
        if self.verify_cached_files:
            return self._verify_file_format(cache_path)

        return True

    def _verify_file_format(self, file_path: Path) -> bool:
        """
        Verify that a cached file has the expected format and is not corrupted.

        Parameters
        ----------
        file_path : Path
            Path to the file to verify

        Returns
        -------
        bool
            True if file appears to be valid, False otherwise
        """
        try:
            suffix = file_path.suffix.lower()

            # Read first few bytes to check file signature
            with open(file_path, "rb") as f:
                header = f.read(10)

            if suffix == ".pdf":
                # PDF files should start with %PDF
                return header.startswith(b"%PDF")
            elif suffix == ".xml":
                # XML files should start with < (possibly with BOM)
                return b"<" in header[:5]
            elif suffix == ".html":
                # HTML files should contain HTML-like content
                with open(file_path, encoding="utf-8", errors="ignore") as f:
                    content = f.read(500).lower()
                    html_tags = ["<html", "<body", "<div", "<p", "doctype"]
                    return any(tag in content for tag in html_tags)

            return True  # Unknown format, assume valid

        except Exception as e:
            self.logger.warning(f"Failed to verify file format: {file_path}: {e}")
            return False

    def _check_cache_for_file(
        self, pmcid: str, format_type: str, output_path: Path | None = None
    ) -> Path | None:
        """
        Check if file exists in cache and copy to output path if needed.

        Parameters
        ----------
        pmcid : str
            Normalized PMC ID
        format_type : str
            File format ('pdf', 'xml', 'html')
        output_path : Path, optional
            Desired output path. If None, returns cache path directly.

        Returns
        -------
        Path or None
            Path to cached file (either cache location or copied to output_path)
        """
        if not self.enable_cache:
            return None

        cache_path = self._get_cache_path(pmcid, format_type)
        if not cache_path or not self._is_cached_file_valid(cache_path):
            return None

        self.logger.info(f"Found valid cached {format_type.upper()} for PMC{pmcid}: {cache_path}")

        # If output_path is specified and different from cache, copy the file
        if output_path and output_path != cache_path:
            try:
                output_path.parent.mkdir(parents=True, exist_ok=True)
                import shutil

                shutil.copy2(cache_path, output_path)
                self.logger.info(f"Copied cached file to: {output_path}")
                return output_path
            except Exception as e:
                self.logger.warning(f"Failed to copy cached file: {e}")
                return cache_path

        return cache_path

    def _save_to_cache(self, file_path: Path, pmcid: str, format_type: str) -> bool:
        """
        Save a downloaded file to cache.

        Parameters
        ----------
        file_path : Path
            Path to the downloaded file
        pmcid : str
            Normalized PMC ID
        format_type : str
            File format ('pdf', 'xml', 'html')

        Returns
        -------
        bool
            True if successfully cached, False otherwise
        """
        if not self.enable_cache or not file_path.exists():
            return False

        cache_path = self._get_cache_path(pmcid, format_type)
        if not cache_path:
            return False

        try:
            # Don't cache if file is already in cache location
            if file_path.resolve() == cache_path.resolve():
                return True

            # Copy to cache
            import shutil

            shutil.copy2(file_path, cache_path)
            self.logger.info(f"Cached {format_type.upper()} for PMC{pmcid}: {cache_path}")
            return True

        except Exception as e:
            self.logger.warning(f"Failed to cache file: {e}")
            return False

    def clear_cache(self, format_type: str | None = None, max_age_days: int | None = None) -> int:
        """
        Clear cached files based on format and/or age.

        Parameters
        ----------
        format_type : str, optional
            Specific format to clear ('pdf', 'xml', 'html', 'zip'). If None, clears all formats.
        max_age_days : int, optional
            Clear files older than this many days. If None, uses cache_max_age_days.

        Returns
        -------
        int
            Number of files removed
        """
        if not self.enable_cache or not self.cache_dir:
            return 0

        import time

        max_age = max_age_days if max_age_days is not None else self.cache_max_age_days
        cutoff_time = time.time() - (max_age * 24 * 3600)
        removed_count = 0

        formats_to_clear = [format_type] if format_type else ["pdf", "xml", "html", "zip"]

        for fmt in formats_to_clear:
            format_dir = self.cache_dir / fmt
            if not format_dir.exists():
                continue

            for file_path in format_dir.iterdir():
                if file_path.is_file():
                    try:
                        if file_path.stat().st_mtime < cutoff_time:
                            file_path.unlink()
                            removed_count += 1
                            self.logger.debug(f"Removed stale cache file: {file_path}")
                    except Exception as e:
                        self.logger.warning(f"Failed to remove cache file {file_path}: {e}")

        if removed_count > 0:
            self.logger.info(f"Cleared {removed_count} stale cache files")

        return removed_count

    def get_cache_stats(self) -> dict[str, int | str | bool | dict[str, dict[str, int]]]:
        """
        Get statistics about the cache.

        Returns
        -------
        dict
            Cache statistics including file counts and total size
        """
        if not self.enable_cache or not self.cache_dir:
            return {"enabled": False}

        stats: dict[str, int | str | bool | dict[str, dict[str, int]]] = {
            "enabled": True,
            "cache_dir": str(self.cache_dir),
            "total_files": 0,
            "total_size_bytes": 0,
            "formats": {},
        }

        for format_type in ["pdf", "xml", "html", "zip"]:
            format_dir = self.cache_dir / format_type
            if format_dir.exists():
                files = list(format_dir.glob(f"*.{format_type}"))
                count = len(files)
                size = sum(f.stat().st_size for f in files if f.is_file())

                # Type casting to ensure mypy understands the types
                formats_dict = stats["formats"]
                if not isinstance(formats_dict, dict):
                    raise TypeError(f"Expected dict for formats, got {type(formats_dict)}")
                formats_dict[format_type] = {"count": count, "size_bytes": size}

                total_files = stats["total_files"]
                if not isinstance(total_files, int):
                    raise TypeError(f"Expected int for total_files, got {type(total_files)}")
                stats["total_files"] = total_files + count

                total_size = stats["total_size_bytes"]
                if not isinstance(total_size, int):
                    raise TypeError(f"Expected int for total_size_bytes, got {type(total_size)}")
                stats["total_size_bytes"] = total_size + size

        return stats

    def get_file_cache_health(self) -> dict[str, Any]:
        """
        Get file cache health status.

        Returns
        -------
        dict
            Health status and metrics for file cache including disk space,
            file age validation, and directory accessibility.

        Example
        -------
        >>> client = FullTextClient(enable_cache=True)
        >>> health = client.get_file_cache_health()
        >>> print(f"Status: {health['status']}")
        """
        health: dict[str, Any] = {
            "enabled": self.enable_cache,
            "status": "unknown",
            "available": False,
            "disk_space_available": True,
            "directory_writable": False,
            "files_within_age_limit": True,
            "warnings": [],
        }

        if not self.enable_cache:
            health["status"] = "disabled"
            return health

        if not self.cache_dir:
            health["status"] = "unavailable"
            health["warnings"].append("Cache directory not set")
            return health

        # Check directory accessibility
        if not self._check_cache_directory_access(health):
            return health

        # Check disk space
        self._check_disk_space(health)

        # Check file ages
        self._check_file_ages(health)

        # Determine overall status
        self._determine_health_status(health)

        return health

    def _check_cache_directory_access(self, health: dict[str, Any]) -> bool:
        """Check if cache directory exists and is writable."""
        if self.cache_dir is None:
            health["status"] = "error"
            health["warnings"].append("Cache directory is not set")
            return False

        try:
            if not self.cache_dir.exists():
                health["status"] = "error"
                health["warnings"].append("Cache directory does not exist")
                return False

            # Check if directory is writable
            test_file = self.cache_dir / ".health_check"
            test_file.write_text("test")
            test_file.unlink()
            health["directory_writable"] = True
            return True
        except (OSError, PermissionError) as e:
            health["status"] = "error"
            health["warnings"].append(f"Cache directory not writable: {e}")
            return False

    def _check_disk_space(self, health: dict[str, Any]) -> None:
        """Check available disk space."""
        if self.cache_dir is None:
            health["warnings"].append("Cache directory is not set")
            return

        try:
            # `shutil.disk_usage` works on every platform; the previous
            # `os.statvfs` call does not exist on Windows, so this check was
            # silently skipped there rather than performed.
            free_space_mb = shutil.disk_usage(self.cache_dir).free / (1024 * 1024)
            if free_space_mb < 100:
                health["disk_space_available"] = False
                health["warnings"].append(f"Low disk space: {free_space_mb:.1f}MB available")
        except OSError:
            # Unreadable path - nothing useful to report.
            pass

    def _check_file_ages(self, health: dict[str, Any]) -> None:
        """Check if cached files are within age limits."""
        if self.cache_dir is None:
            health["warnings"].append("Cache directory is not set")
            return

        max_age_seconds = self.cache_max_age_days * 24 * 60 * 60
        current_time = time.time()
        stale_files = []

        for format_type in ["pdf", "xml", "html", "zip"]:
            format_dir = self.cache_dir / format_type
            if format_dir.exists():
                for file_path in format_dir.glob(f"*.{format_type}"):
                    if file_path.is_file():
                        file_age = current_time - file_path.stat().st_mtime
                        if file_age > max_age_seconds:
                            stale_files.append(str(file_path))

        if stale_files:
            health["files_within_age_limit"] = False
            health["warnings"].append(f"Found {len(stale_files)} stale files")

    def _determine_health_status(self, health: dict[str, Any]) -> None:
        """Determine overall health status based on checks."""
        try:
            health["available"] = True
            if not health["warnings"]:
                health["status"] = "healthy"
                return

            if any("not writable" in w or "does not exist" in w for w in health["warnings"]):
                health["status"] = "error"
            elif not health["disk_space_available"]:
                health["status"] = "critical"
            else:
                health["status"] = "warning"
        except Exception as e:
            health["status"] = "error"
            health["warnings"].append(f"Health check failed: {e}")
            self.logger.error(f"File cache health check error: {e}")

    def _validate_pmcid(self, pmcid: str) -> str:
        """
        Validate and normalize PMC ID.

        Parameters
        ----------
        pmcid : str
            PMC ID to validate

        Returns
        -------
        str
            Normalized PMC ID

        Raises
        ------
        FullTextError
            If PMC ID is invalid
        """
        self.logger.debug(f"Validating PMC ID: {pmcid}")
        if not pmcid:
            self.logger.error("PMC ID cannot be empty")
            raise FullTextError(ErrorCodes.FULL001, pmcid=pmcid, operation="validation")

        # Remove PMC prefix if present and normalize
        pmcid = str(pmcid).strip()
        if pmcid.upper().startswith("PMC"):
            pmcid = pmcid[3:]

        # Validate that remaining part is numeric
        if not pmcid.isdigit():
            self.logger.error(f"Invalid PMC ID format: {pmcid}")
            raise FullTextError(ErrorCodes.FULL002, pmcid=pmcid, operation="validation")

        self.logger.debug(f"Normalized PMC ID: {pmcid}")
        return pmcid

    def _get_fulltext_url(self, pmcid: str, format_type: str) -> str:
        """
        Construct full text URL for given PMC ID and format.

        Note: Only XML has a direct REST API endpoint.
        PDF and HTML use different mechanisms and are handled separately.

        Parameters
        ----------
        pmcid : str
            PMC ID (without PMC prefix)
        format_type : str
            Format type ('xml' only for this method)

        Returns
        -------
        str
            Full URL for the requested content

        Raises
        ------
        FullTextError
            If format_type is not 'xml'
        """
        self.logger.debug(f"Constructing fulltext URL for PMC ID: {pmcid}, format: {format_type}")

        if format_type == "xml":
            endpoint = self.XML_ENDPOINT.format(pmcid=pmcid)
            url = urljoin(self.FULLTEXT_BASE_URL, endpoint)
            self.logger.debug(f"Constructed XML URL: {url}")
            return url
        else:
            # PDF and HTML don't use the REST API - they have separate methods
            raise FullTextError(
                ErrorCodes.FULL011,
                context={"format_type": format_type},
                format_type=format_type,
                operation="url_construction",
            )

    _identifier_resolver: IdentifierResolver | None = None

    def resolve_identifier(self, identifier: str) -> IdentifierResolution:
        """
        Find the record behind a DOI, PMID, PMCID or arXiv id, to get its PMC ID.

        See :class:`~pyeuropepmc.features.literature.identifiers.IdentifierResolver`.
        ``result.match.pmcid`` is what the full text methods of this client take; it is None
        for a record that is not in PubMed Central.

        Parameters
        ----------
        identifier : str
            DOI, PMID, PMCID or arXiv id.

        Returns
        -------
        IdentifierResolution
            Status ``"resolved"``, ``"ambiguous"``, ``"unresolved"`` or ``"failed"``.

        Raises
        ------
        APIClientError
            If the client is closed.
        """
        if self.is_closed:
            raise APIClientError(ErrorCodes.FULL007)
        if self._identifier_resolver is None:
            self._identifier_resolver = IdentifierResolver(rate_limit_delay=self.rate_limit_delay)
        return self._identifier_resolver.resolve(identifier)

    def check_fulltext_availability(self, pmcid: str) -> dict[str, bool]:
        """
        Check availability of full text formats for a given PMC ID.

        Note:
        - XML availability is checked via REST API
        - PDF availability is checked via render endpoint
        - HTML availability is checked via web interface (both PMC and MED formats supported)

        Parameters
        ----------
        pmcid : str
            PMC ID to check

        Returns
        -------
        Dict[str, bool]
            Dictionary indicating availability of each format

        Raises
        ------
        FullTextError
            If PMC ID is invalid or check fails
        """
        self.logger.info(f"Checking fulltext availability for PMC ID: {pmcid}")
        normalized_pmcid = self._validate_pmcid(pmcid)

        # Check cache first
        cache_key = f"fulltext_availability:{normalized_pmcid}"
        try:
            cached_result = self._cache.get(cache_key)
            if cached_result is not None:
                self.logger.info(f"Cache hit for fulltext availability: PMC{normalized_pmcid}")
                return dict(cached_result)
        except Exception as e:
            self.logger.warning(f"Cache lookup failed: {e}. Proceeding with availability check.")

        availability: dict[str, bool] = {"pdf": False, "xml": False, "html": False}

        # Check XML availability via REST API
        try:
            url = self._get_fulltext_url(normalized_pmcid, "xml")
            self.logger.debug(f"HEAD request to {url}")
            if self.session is None:
                raise FullTextError(ErrorCodes.FULL007, operation="availability_check")
            response = self.session.head(url, timeout=self.DEFAULT_TIMEOUT)
            self.logger.debug(f"HEAD response for {url}: {response.status_code}")
            availability["xml"] = response.status_code == 200
        except requests.RequestException as e:
            self.logger.warning(f"Failed to check XML availability for PMC{normalized_pmcid}: {e}")
            availability["xml"] = False

        # Check PDF availability via render endpoint
        try:
            pdf_url = self.PDF_RENDER_URL.format(pmcid=normalized_pmcid)
            self.logger.debug(f"Checking PDF availability at {pdf_url}")
            if self.session is None:
                raise FullTextError(ErrorCodes.FULL007, operation="availability_check")
            # Use HEAD request first for quick check
            response = self.session.head(pdf_url, timeout=5)
            self.logger.debug(f"HEAD response for {pdf_url}: {response.status_code}")
            availability["pdf"] = (
                response.status_code == 200
                and "application/pdf" in response.headers.get("content-type", "")
            )
        except requests.RequestException as e:
            self.logger.warning(f"Failed to check PDF availability for PMC{normalized_pmcid}: {e}")
            availability["pdf"] = False

        # Check HTML availability via web interface
        try:
            html_url = self.HTML_ARTICLE_URL_PMC.format(pmcid=normalized_pmcid)
            self.logger.debug(f"GET request to check HTML at {html_url}")
            if self.session is None:
                raise FullTextError(ErrorCodes.FULL007, operation="availability_check")
            response = self.session.get(html_url, timeout=5, stream=True)
            self.logger.debug(f"GET response for {html_url}: {response.status_code}")
            availability["html"] = response.status_code == 200
        except requests.RequestException as e:
            self.logger.warning(
                f"Failed to check HTML availability for PMC{normalized_pmcid}: {e}"
            )
            availability["html"] = False

        self.logger.info(f"Availability for PMC{normalized_pmcid}: {availability}")

        # Cache the result
        try:
            self._cache.set(cache_key, availability, tag="fulltext_availability")
        except Exception as e:
            self.logger.warning(f"Failed to cache fulltext availability: {e}")

        return availability

    def _handle_pdf_http_error(self, e: requests.HTTPError, pmcid: str) -> None:
        """Handle HTTP errors during PDF download."""
        self.logger.error(f"HTTP error during PDF download for PMC{pmcid}: {e}")
        if e.response.status_code == 404:
            raise FullTextError(
                ErrorCodes.FULL003,
                context={"status_code": e.response.status_code, "pmcid": pmcid},
                message=f"PDF not found for PMC{pmcid}",
                pmcid=pmcid,
                format_type="pdf",
                operation="download",
            )
        elif e.response.status_code == 403:
            raise FullTextError(
                ErrorCodes.FULL008,
                context={"status_code": e.response.status_code, "pmcid": pmcid},
                message=f"Access denied for PMC{pmcid}",
                pmcid=pmcid,
                format_type="pdf",
                operation="download",
            )
        else:
            raise FullTextError(
                ErrorCodes.FULL005,
                context={"status_code": e.response.status_code, "error": str(e), "pmcid": pmcid},
                message=(
                    f"HTTP error {e.response.status_code} while downloading PDF for PMC{pmcid}"
                ),
                pmcid=pmcid,
                format_type="pdf",
                operation="download",
            )

    def download_pdf_by_pmcid(
        self,
        pmcid: str,
        output_path: str | Path | None = None,
        rate_limiter: RateLimiter | None = None,
        doi: str | None = None,
        max_bytes: int | None = None,
        open_access: bool | None = None,
    ) -> Path | None:
        """
        Download PDF of a paper from Europe PMC using its PMC ID.

        Uses layered fallback strategy with caching to maximize success:
        1. Check cache for existing valid file
        2. Europe PMC render endpoint (?pdf=render)
        3. Backend render service (ptpmcrender.fcgi)
        4. NCBI's PMC Open Access Subset on AWS open data (open-access articles only)
        5. ZIP archive from Europe PMC's bulk OA PDF collection (ftp.ebi.ac.uk)
        6. Unpaywall API via DOI lookup (final fallback)

        Parameters
        ----------
        pmcid : str
            PMC ID of the paper (with or without 'PMC' prefix)
        output_path : str or Path, optional
            Path where to save the PDF file
        rate_limiter : RateLimiter, optional
            Rate limiter to use for network requests
        doi : str, optional
            The paper's DOI, for the Unpaywall step. Looked up from Europe PMC when
            omitted; pass it when the caller already has it, which saves that request.
        max_bytes : int, optional
            Largest PDF to accept from any step. A source that serves more is abandoned
            while downloading (or from its declared size) and the next step is tried.
        open_access : bool, optional
            Whether Europe PMC lists the article as open access (``isOpenAccess``). When
            ``False`` the two steps that only hold open-access articles are skipped: in a
            check of 100 papers neither had a PDF for any of the 7 that were not.

        Returns
        -------
        Path or None
            Path to downloaded PDF file if successful and valid, None if failed

        Raises
        ------
        FullTextError
            If PMC ID is invalid
        """
        result = self.download_pdf_with_provenance(
            pmcid, output_path, rate_limiter, doi=doi, max_bytes=max_bytes, open_access=open_access
        )
        return result.path if result else None

    def download_pdf_with_provenance(
        self,
        pmcid: str,
        output_path: str | Path | None = None,
        rate_limiter: RateLimiter | None = None,
        doi: str | None = None,
        max_bytes: int | None = None,
        open_access: bool | None = None,
    ) -> PdfResult | None:
        """
        Like :meth:`download_pdf_by_pmcid`, and also say where the file came from.

        Returns
        -------
        PdfResult or None
            The saved file with the name of the step that produced it (``cache``,
            ``europepmc_render``, ``europepmc_backend``, ``pmc_open_data``,
            ``europepmc_ftp_zip`` or ``unpaywall``), the URL it was fetched from, the
            licence that step reported (normalized; often ``None``) and whether its MD5
            matched the published one. A file served from the cache carries the origin
            recorded when it was first downloaded, with ``from_cache`` set; if that record
            is missing the source is just ``cache``. ``None`` when every step failed.
        """
        normalized_pmcid = self._validate_pmcid(pmcid)
        if output_path is None:
            output_path = Path(f"PMC{normalized_pmcid}.pdf")
        else:
            output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        self.logger.info(f"Starting PDF download for PMC{normalized_pmcid}")

        # Check cache first
        cached_file = self._check_cache_for_file(normalized_pmcid, "pdf", output_path)
        if cached_file:
            self.logger.info(f"Using cached PDF for PMC{normalized_pmcid}")
            return self._cached_pdf_result(normalized_pmcid, cached_file)

        # Rate limit before network requests
        if rate_limiter is not None:
            rate_limiter.wait_if_needed()

        provenance: dict[str, Any] = {}
        render_url = self.PDF_RENDER_URL.format(pmcid=normalized_pmcid)
        backend_url = self.PDF_BACKEND_URL.format(pmcid=normalized_pmcid)
        steps: list[tuple[str, bool, Callable[[], bool]]] = [
            (
                "europepmc_render",
                False,
                lambda: self._try_pdf_endpoint(
                    render_url, output_path, "render endpoint", max_bytes, provenance
                ),
            ),
            (
                "europepmc_backend",
                False,
                lambda: self._try_pdf_endpoint(
                    backend_url, output_path, "backend service", max_bytes, provenance
                ),
            ),
            (
                "pmc_open_data",
                True,
                lambda: self._try_pdf_from_pmc_cloud(
                    normalized_pmcid, output_path, max_bytes, provenance
                ),
            ),
            (
                "europepmc_ftp_zip",
                True,
                lambda: self._try_pdf_from_zip(
                    normalized_pmcid, output_path, max_bytes, provenance
                ),
            ),
            (
                "unpaywall",
                False,
                lambda: self._try_unpaywall_pdf(
                    normalized_pmcid,
                    output_path,
                    doi=doi,
                    max_bytes=max_bytes,
                    provenance=provenance,
                ),
            ),
        ]
        for name, open_access_only, step in steps:
            if open_access_only and open_access is False:
                self.logger.debug(f"Skipping {name} for PMC{normalized_pmcid}: not open access")
                continue
            provenance.clear()
            if step():
                result = PdfResult(
                    output_path,
                    name,
                    url=provenance.get("url"),
                    license=normalize_license(provenance.get("license")),
                    md5_verified=bool(provenance.get("md5_verified")),
                )
                if self._save_to_cache(output_path, normalized_pmcid, "pdf"):
                    self._write_pdf_provenance(normalized_pmcid, result)
                return result

        self.logger.info(f"PDF not available or invalid for PMC{normalized_pmcid}")
        return None

    def _pdf_provenance_path(self, normalized_pmcid: str) -> Path | None:
        """Where the record of a cached PDF's origin lives, beside (not inside) the cache."""
        if not self.enable_cache or not self.cache_dir:
            return None
        folder = self.cache_dir / "pdf-provenance"
        if not self._default_cache_dir:
            folder.mkdir(exist_ok=True)
        elif not _make_private_dir(folder):
            return None
        return folder / f"PMC{normalized_pmcid}.json"

    @staticmethod
    def _sha256_of(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
        return digest.hexdigest()

    def _write_pdf_provenance(self, normalized_pmcid: str, result: PdfResult) -> None:
        """Remember where a PDF just put in the cache came from (best effort)."""
        record_path = self._pdf_provenance_path(normalized_pmcid)
        if record_path is None:
            return
        try:
            record = {
                "sha256": self._sha256_of(result.path),
                "source": result.source,
                "url": result.url,
                "license": result.license,
                "md5_verified": result.md5_verified,
            }
            with atomic_write(record_path, "w") as handle:
                json.dump(record, handle)
        except (OSError, TypeError, ValueError) as e:
            self.logger.debug(f"Could not record the origin of PMC{normalized_pmcid}: {e}")

    def _cached_pdf_result(self, normalized_pmcid: str, path: Path) -> PdfResult:
        """A cache hit, with the origin recorded when it was downloaded if that is still valid.

        The record is used only if it names this very file (same SHA-256); otherwise all
        that is known is that it came from the cache.
        """
        unknown = PdfResult(path, "cache", from_cache=True)
        record_path = self._pdf_provenance_path(normalized_pmcid)
        try:
            if record_path is None or not record_path.exists():
                return unknown
            record = json.loads(record_path.read_text())
            if record.get("sha256") != self._sha256_of(path) or not record.get("source"):
                return unknown
            return PdfResult(
                path,
                str(record["source"]),
                url=record.get("url"),
                license=record.get("license"),
                md5_verified=bool(record.get("md5_verified")),
                from_cache=True,
            )
        except (OSError, ValueError, AttributeError):
            return unknown

    def download_pdf_by_doi(
        self,
        doi: str,
        output_path: str | Path,
        max_bytes: int | None = None,
        skip: tuple[str, ...] = (),
    ) -> PdfResult | None:
        """
        Download an open PDF of a paper by its DOI, for papers that are not in PubMed Central.

        Asks arXiv (for arXiv DOIs), Unpaywall (needs this client's e-mail), OpenAlex and
        Semantic Scholar for links to open copies and takes the first that serves a PDF.
        Links must point to public hosts; see :mod:`pyeuropepmc.features.fulltext.oa_pdf`.

        Parameters
        ----------
        doi : str
            The DOI, without ``doi:`` or URL prefix
        output_path : str or Path
            Where to save the file
        max_bytes : int, optional
            Largest PDF to accept
        skip : tuple of str, optional
            Sources not to ask, e.g. ``("unpaywall",)`` after the PMC chain already did

        Returns
        -------
        PdfResult or None
            The saved file, the source that supplied it (``arxiv``, ``unpaywall``,
            ``openalex`` or ``semantic_scholar``), the link and the licence that source
            reported for it; ``None`` when no source had a PDF.
        """
        from pyeuropepmc.features.fulltext.oa_pdf import download_pdf_by_doi

        return download_pdf_by_doi(
            doi, output_path, email=self.email, max_bytes=max_bytes, skip=skip
        )

    def download_xml_by_pmcid(
        self,
        pmcid: str,
        output_path: str | Path | None = None,
        rate_limiter: RateLimiter | None = None,
        doi: str | None = None,
        extra_strategies: bool = True,
    ) -> Path:
        """
        Download full-text XML for a paper, Europe PMC first.

        Chain (each step cached on success):

        1. local file cache
        2. Europe PMC REST API (``fullTextXML``)
        3. Europe PMC FTP OA bulk archives
        4. Europe PMC ``fulltextRepo`` endpoint
        5. *extra* open sources (``extra_strategies=True``): NCBI PMC OA
           service, NCBI efetch, BioC-PMC, DOI content negotiation, bioRxiv
           — see :mod:`pyeuropepmc.features.fulltext.xml_strategies`
        6. Unpaywall via DOI (only with a contact ``email``)

        The name of the step that produced the file is recorded on
        ``self.last_xml_source``, which is kept per thread.

        Parameters
        ----------
        pmcid : str
            PMC ID (with or without the ``PMC`` prefix).
        output_path : str or Path, optional
            Where to save the XML (default: ``PMC{pmcid}.xml`` in the cwd).
        rate_limiter : RateLimiter, optional
            Rate limiter applied before the network steps.
        doi : str, optional
            DOI for the DOI-keyed steps (negotiation / bioRxiv / Unpaywall).
            Looked up from Europe PMC when omitted and those steps are reached.
        extra_strategies : bool, optional
            Run the non-Europe-PMC strategies before the Unpaywall fallback
            (default: ``True``).

        Raises
        ------
        FullTextError
            If the PMC ID is invalid or no source yields XML.
        """
        self.logger.info(f"Starting XML download for PMC ID: {pmcid}")
        normalized_pmcid = self._validate_pmcid(pmcid)
        self.last_xml_source = None

        output_path = (
            Path(f"PMC{normalized_pmcid}.xml") if output_path is None else Path(output_path)
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)

        cached_file = self._check_cache_for_file(normalized_pmcid, "xml", output_path)
        if cached_file:
            self.logger.info(f"Using cached XML for PMC{normalized_pmcid}")
            self.last_xml_source = "cache"
            return cached_file

        if rate_limiter is not None:
            rate_limiter.wait_if_needed()

        # --- Europe PMC first ------------------------------------------------
        epmc_steps = (
            ("europepmc_rest", self._try_xml_rest_api),
            ("europepmc_ftp_bulk", self._try_bulk_xml_download),
            ("europepmc_fulltext_repo", self._try_fulltext_repo),
        )
        for name, step in epmc_steps:
            if step(normalized_pmcid, output_path):
                self._save_to_cache(output_path, normalized_pmcid, "xml")
                self.last_xml_source = name
                return output_path

        # The remaining steps key on the DOI. Look it up once here instead of
        # once per step, and only if a step will use it: Unpaywall is skipped
        # without a contact e-mail.
        if doi is None and (extra_strategies or self.email):
            doi = self._lookup_doi_for_pmcid(normalized_pmcid)

        # --- extra open sources -------------------------------------------
        if extra_strategies and self._try_extra_xml_strategies(normalized_pmcid, doi, output_path):
            self._save_to_cache(output_path, normalized_pmcid, "xml")
            return output_path

        # --- Unpaywall last ----------------------------------------------
        if self._try_unpaywall_xml(normalized_pmcid, output_path, doi=doi):
            self._save_to_cache(output_path, normalized_pmcid, "xml")
            self.last_xml_source = "unpaywall"
            return output_path

        raise FullTextError(
            ErrorCodes.FULL003,
            context={"all_methods_failed": True},
            pmcid=normalized_pmcid,
        )

    def _lookup_doi_for_pmcid(self, normalized_pmcid: str) -> str | None:
        """Best-effort PMCID -> DOI via Europe PMC (used by the DOI-keyed steps)."""
        try:
            from pyeuropepmc.features.literature.article import ArticleClient

            ac = ArticleClient(rate_limit_delay=self.rate_limit_delay)
            try:
                # Europe PMC's id for a PMC article carries the prefix: "3525259" finds nothing
                details = ac.get_article_details(
                    "PMC", f"PMC{normalized_pmcid}", result_type="lite"
                )
            finally:
                ac.close()
            doi = (details.get("result") or {}).get("doi") if isinstance(details, dict) else None
            return str(doi) if doi else None
        except Exception as exc:  # noqa: BLE001
            self.logger.debug("DOI lookup failed for PMC%s: %s", normalized_pmcid, exc)
            return None

    def _try_extra_xml_strategies(
        self, normalized_pmcid: str, doi: str | None, output_path: Path
    ) -> bool:
        """Run the pluggable non-Europe-PMC XML strategies."""
        from pyeuropepmc.features.fulltext.xml_strategies import FetchContext, run_strategies

        ctx = FetchContext(
            pmcid=normalized_pmcid,
            doi=doi or self._lookup_doi_for_pmcid(normalized_pmcid),
            session=self.session,
            timeout=self.DEFAULT_TIMEOUT,
            email=self.email,
        )
        text, winner = run_strategies(ctx)
        if not text:
            return False
        try:
            with atomic_write(output_path, "w", encoding="utf-8") as f:
                f.write(text)
        except OSError as e:
            self.logger.error(
                "Failed to save XML from %s for PMC%s: %s", winner, normalized_pmcid, e
            )
            return False
        self.last_xml_source = winner
        self.logger.info("Downloaded XML via '%s' strategy for PMC%s", winner, normalized_pmcid)
        return True

    def _try_xml_rest_api(self, normalized_pmcid: str, output_path: Path) -> bool:
        """
        Try to download XML using REST API.

        Parameters
        ----------
        normalized_pmcid : str
            Normalized PMC ID
        output_path : Path
            Output file path

        Returns
        -------
        bool
            True if successful, False otherwise
        """
        try:
            self.logger.info(f"Downloading XML for PMC{normalized_pmcid}")

            # Use the correct endpoint format: PMC{id}/fullTextXML
            endpoint = f"PMC{normalized_pmcid}/fullTextXML"
            response = self._get(endpoint)
            self.logger.debug(f"XML download response headers: {response.headers}")

            if not looks_like_jats_xml(response.text):
                self.logger.warning(
                    "REST API for PMC%s returned a non-XML body (%s); not caching",
                    normalized_pmcid,
                    response.headers.get("content-type", "?"),
                )
                return False

            # Write XML content to file using atomic write
            with atomic_write(output_path, "w", encoding="utf-8") as f:
                f.write(response.text)

            self.logger.info(f"Successfully downloaded XML to {output_path}")
            return True

        except APIClientError as e:
            self._handle_xml_rest_api_error(e, normalized_pmcid)
            return False
        except requests.RequestException as e:
            self._handle_xml_network_error(e, normalized_pmcid)
            return False
        except OSError as e:
            self._handle_xml_io_error(e, normalized_pmcid)
            return False

    def _handle_xml_rest_api_error(self, e: APIClientError, normalized_pmcid: str) -> None:
        """Handle REST API errors during XML download."""
        error_msg = str(e)
        self.logger.warning(f"REST API failed for PMC{normalized_pmcid}: {error_msg}")

    def _handle_xml_network_error(
        self, e: requests.RequestException, normalized_pmcid: str
    ) -> None:
        """Handle network errors during XML download."""
        error_msg = f"Network error while downloading XML for PMC{normalized_pmcid}: {e}"
        self.logger.warning(error_msg)

    def _handle_xml_io_error(self, e: IOError, normalized_pmcid: str) -> None:
        """Handle I/O errors during XML download."""
        self.logger.error(f"File system error while saving XML for PMC{normalized_pmcid}: {e}")
        raise FullTextError(
            ErrorCodes.FULL009, context={"error_details": str(e)}, pmcid=normalized_pmcid
        )

    def download_xml_by_pmcid_bulk(
        self, pmcid: str, output_path: str | Path | None = None
    ) -> Path:
        """
        Download XML full text from Europe PMC FTP OA bulk archives only.

        This method downloads from the Europe PMC FTP OA archives (.xml.gz files)
        without trying the REST API first. Useful when you specifically want to
        use the bulk download method or when the REST API is unavailable.

        Parameters
        ----------
        pmcid : str
            PMC ID of the paper (with or without 'PMC' prefix)
        output_path : str or Path, optional
            Path where to save the XML file. If None, saves to current directory
            with filename 'PMC{pmcid}.xml'

        Returns
        -------
        Path
            Path to the downloaded XML file, which holds only the requested article

        Raises
        ------
        FullTextError
            If PMC ID is invalid or XML not available in bulk archives
        """
        self.logger.info(f"Starting bulk XML download for PMC ID: {pmcid}")
        normalized_pmcid = self._validate_pmcid(pmcid)

        # Determine output path
        if output_path is None:
            output_path = Path(f"PMC{normalized_pmcid}.xml")
        else:
            output_path = Path(output_path)

        # Ensure output directory exists
        output_path.parent.mkdir(parents=True, exist_ok=True)

        if self._try_bulk_xml_download(normalized_pmcid, output_path):
            return output_path
        else:
            raise FullTextError(
                ErrorCodes.FULL003,
                context={"details": "Not found in bulk FTP archives"},
                pmcid=normalized_pmcid,
            )

    def get_fulltext_content(self, pmcid: str, format_type: str = "xml") -> str:
        """
        Get full text content as string (for XML/HTML formats).

        Parameters
        ----------
        pmcid : str
            PMC ID of the paper
        format_type : str, optional
            Format type ('xml' or 'html', default is 'xml')

        Returns
        -------
        str
            Full text content as string

        Raises
        ------
        FullTextError
            If PMC ID is invalid, content not available, or retrieval fails
        """
        self.logger.info(f"Retrieving fulltext content for PMC ID: {pmcid}, format: {format_type}")
        if format_type not in ["xml", "html"]:
            raise FullTextError(
                ErrorCodes.FULL004,
                context={"provided_format": format_type},
                format_type=format_type,
            )

        normalized_pmcid = self._validate_pmcid(pmcid)

        try:
            # Use the correct endpoint format: PMC{id}/fullText{FORMAT}
            endpoint = f"PMC{normalized_pmcid}/fullText{format_type.upper()}"
            self.logger.info(f"Retrieving {format_type.upper()} content for PMC{normalized_pmcid}")

            response = self._get(endpoint)
            self.logger.debug(f"Fulltext content response headers: {response.headers}")
            return str(response.text)
        except APIClientError as e:
            # _get has already turned the requests exception into APIClientError;
            # a closed client is a usage error, not a failed retrieval.
            if e.error_code == ErrorCodes.FULL007:
                raise
            status_code = e.context.get("status_code")
            self.logger.error(
                "Request for %s of PMC%s failed: %s", format_type.upper(), normalized_pmcid, e
            )
            if status_code == 404:
                raise FullTextError(
                    ErrorCodes.FULL003, pmcid=normalized_pmcid, format_type=format_type
                ) from e
            if status_code == 403:
                raise FullTextError(ErrorCodes.FULL008, pmcid=normalized_pmcid) from e
            raise FullTextError(
                ErrorCodes.FULL005,
                context={"status_code": status_code, "error": str(e)},
                pmcid=normalized_pmcid,
                format_type=format_type,
            ) from e

    def _download_pdf_with_session(
        self,
        pmcid: str,
        output_path: Path,
        session: Session,
        rate_limiter: RateLimiter | None = None,
    ) -> Path | None:
        """
        Download PDF using a specific session.

        Parameters
        ----------
        pmcid : str
            PMC ID of the paper (with or without 'PMC' prefix)
        output_path : Path
            Path where to save the PDF file
        session : Session
            Session to use for download
        rate_limiter : RateLimiter, optional
            Rate limiter to use for network requests

        Returns
        -------
        Path or None
            Path to downloaded PDF file if successful and valid, None if failed
        """
        with self._use_session(session):
            return self.download_pdf_by_pmcid(pmcid, output_path, rate_limiter)

    def _download_xml_with_session(
        self,
        pmcid: str,
        output_path: Path,
        session: Session,
        rate_limiter: RateLimiter | None = None,
    ) -> Path | None:
        """
        Download XML using a specific session.

        Parameters
        ----------
        pmcid : str
            PMC ID of the paper (with or without 'PMC' prefix)
        output_path : Path
            Path where to save the XML file
        session : Session
            Session to use for download
        rate_limiter : RateLimiter, optional
            Rate limiter to use for network requests

        Returns
        -------
        Path or None
            Path to downloaded XML file if successful, None if failed
        """
        with self._use_session(session):
            return self.download_xml_by_pmcid(pmcid, output_path, rate_limiter)

    def _download_html_with_session(
        self,
        pmcid: str,
        output_path: Path,
        session: Session,
        rate_limiter: RateLimiter | None = None,
    ) -> Path | None:
        """
        Download HTML using a specific session.

        Parameters
        ----------
        pmcid : str
            PMC ID of the paper (with or without 'PMC' prefix)
        output_path : Path
            Path where to save the HTML file
        session : Session
            Session to use for download
        rate_limiter : RateLimiter, optional
            Rate limiter to use for network requests

        Returns
        -------
        Path or None
            Path to downloaded HTML file if successful, None if failed
        """
        with self._use_session(session):
            return self.download_html_by_pmcid(pmcid, output_path, rate_limiter)

    def _process_batch_download_item(
        self,
        pmcid: str,
        format_type: str,
        output_dir: Path,
        progress: ProgressInfo,
        skip_errors: bool,
    ) -> Path | None:
        """
        Process a single item in batch download with progress tracking.

        Parameters
        ----------
        pmcid : str
            PMC ID to download
        format_type : str
            Format type ('pdf', 'xml', 'html')
        output_dir : Path
            Output directory
        progress : ProgressInfo
            Progress tracking object
        skip_errors : bool
            Whether to skip errors or raise them

        Returns
        -------
        Path or None
            Path to downloaded file or None if failed
        """
        try:
            self.logger.debug(f"Processing batch download for PMC ID: {pmcid}")
            normalized_pmcid = self._validate_pmcid(pmcid)

            # Check cache first to update cache hit statistics
            if self.enable_cache:
                cache_path = self._get_cache_path(normalized_pmcid, format_type)
                if cache_path and self._is_cached_file_valid(cache_path):
                    progress.cache_hits += 1

            # Download the file based on format
            result = self._download_single_by_format(
                pmcid, format_type, output_dir, normalized_pmcid
            )

            # Update progress statistics
            self._update_progress_after_download(result, progress, normalized_pmcid, format_type)

            return result

        except FullTextError as e:
            return self._handle_batch_download_error(e, pmcid, format_type, progress, skip_errors)

    def _download_single_by_format(
        self, pmcid: str, format_type: str, output_dir: Path, normalized_pmcid: str
    ) -> Path | None:
        """Download single file by format type."""
        if format_type == "pdf":
            output_path = output_dir / f"PMC{normalized_pmcid}.pdf"
            return self.download_pdf_by_pmcid(pmcid, output_path)
        elif format_type == "xml":
            output_path = output_dir / f"PMC{normalized_pmcid}.xml"
            return self.download_xml_by_pmcid(pmcid, output_path)
        elif format_type == "html":
            output_path = output_dir / f"PMC{normalized_pmcid}.html"
            return self.download_html_by_pmcid(pmcid, output_path)
        else:
            raise FullTextError(
                ErrorCodes.FULL010,
                context={"provided_format": format_type},
                format_type=format_type,
            )

    def _update_progress_after_download(
        self,
        result: Path | None,
        progress: ProgressInfo,
        normalized_pmcid: str,
        format_type: str,
    ) -> None:
        """Update progress statistics after download."""
        if result:
            progress.successful_downloads += 1
            file_size = result.stat().st_size
            progress.current_file_size = file_size
            progress.total_downloaded_bytes += file_size
            progress.status = f"completed PMC{normalized_pmcid}"

            self.logger.info(
                f"Successfully downloaded {format_type.upper()} for PMC{normalized_pmcid}"
            )
        else:
            progress.failed_downloads += 1
            progress.status = f"failed PMC{normalized_pmcid}"

    def _handle_batch_download_error(
        self,
        error: FullTextError,
        pmcid: str,
        format_type: str,
        progress: ProgressInfo,
        skip_errors: bool,
    ) -> Path | None:
        """Handle errors during batch download."""
        progress.failed_downloads += 1
        progress.status = f"error {_display_pmcid(pmcid)}: {str(error)[:50]}..."

        self.logger.error(f"Failed to download {format_type.upper()} for {pmcid}: {error}")
        if skip_errors:
            return None
        else:
            raise error

    def download_fulltext_batch(
        self,
        pmcids: list[str],
        format_type: str = "pdf",
        output_dir: str | Path | None = None,
        skip_errors: bool = True,
        progress_callback: Callable[[ProgressInfo], None] | None = None,
        progress_update_interval: float = 1.0,
    ) -> dict[str, Path | None]:
        """
        Download full text content for multiple PMC IDs with progress tracking.

        Parameters
        ----------
        pmcids : List[str]
            List of PMC IDs to download
        format_type : str, optional
            Format type ('pdf', 'xml', or 'html', default is 'pdf')
        output_dir : str or Path, optional
            Directory to save files. If None, uses current directory
        skip_errors : bool, optional
            If True, continue downloading other files when one fails (default is True)
        progress_callback : callable, optional
            Function to call with progress updates. Receives ProgressInfo object.
        progress_update_interval : float, optional
            Minimum seconds between progress callback calls (default is 1.0)

        Returns
        -------
        Dict[str, Optional[Path]]
            Dictionary mapping PMC IDs to downloaded file paths (or None if failed)

        Raises
        ------
        FullTextError
            If skip_errors is False and any download fails
        """
        self.logger.info(f"Starting batch download for PMC IDs: {pmcids}, format: {format_type}")
        output_dir = Path.cwd() if output_dir is None else Path(output_dir)

        output_dir.mkdir(parents=True, exist_ok=True)

        # Initialize progress tracking
        progress = ProgressInfo(total_items=len(pmcids), format_type=format_type)

        last_callback_time = 0.0
        results = {}

        # Initial progress callback
        if progress_callback:
            progress.status = "initialized"
            progress_callback(progress)
            last_callback_time = time.time()

        for i, pmcid in enumerate(pmcids):
            # Update progress
            progress.current_item = i + 1
            progress.current_pmcid = pmcid
            progress.status = f"downloading {_display_pmcid(pmcid)}"

            # Call progress callback if enough time has passed
            current_time = time.time()
            if progress_callback and current_time - last_callback_time >= progress_update_interval:
                progress_callback(progress)
                last_callback_time = current_time

            # Process individual download
            result = self._process_batch_download_item(
                pmcid, format_type, output_dir, progress, skip_errors
            )
            results[pmcid] = result

        # Final progress callback
        if progress_callback:
            progress.status = "completed"
            progress_callback(progress)

        self.logger.info(
            f"Batch download completed: {progress.successful_downloads} successful, "
            f"{progress.failed_downloads} failed, {progress.cache_hits} cache hits"
        )
        return results

    def get_html_article_url(self, pmcid: str, medid: str | None = None) -> str:
        """
        Get HTML article URL for a given PMC ID or MED ID.

        Parameters
        ----------
        pmcid : str
            PMC ID (with or without 'PMC' prefix)
        medid : str, optional
            MED ID if available (takes precedence over PMC ID)

        Returns
        -------
        str
            URL to the HTML article page
        """
        normalized_pmcid = self._validate_pmcid(pmcid)

        if medid:
            return self.HTML_ARTICLE_URL_MED.format(medid=medid)
        else:
            return self.HTML_ARTICLE_URL_PMC.format(pmcid=normalized_pmcid)

    def download_html_by_pmcid(
        self,
        pmcid: str,
        output_path: str | Path | None = None,
        rate_limiter: RateLimiter | None = None,
    ) -> Path | None:
        """
        Download HTML full text of a paper from Europe PMC using its PMC ID.

        Uses caching to avoid re-downloading existing files.

        Parameters
        ----------
        pmcid : str
            PMC ID of the paper (with or without 'PMC' prefix)
        output_path : str or Path, optional
            Path where to save the HTML file
        rate_limiter : RateLimiter, optional
            Rate limiter to use for network requests

        Returns
        -------
        Path or None
            Path to downloaded HTML file if successful, None if failed

        Raises
        ------
        FullTextError
            If PMC ID is invalid or HTML not available
        """
        normalized_pmcid = self._validate_pmcid(pmcid)

        if output_path is None:
            output_path = Path(f"PMC{normalized_pmcid}.html")
        else:
            output_path = Path(output_path)

        output_path.parent.mkdir(parents=True, exist_ok=True)

        # Check cache first
        cached_file = self._check_cache_for_file(normalized_pmcid, "html", output_path)
        if cached_file:
            self.logger.info(f"Using cached HTML for PMC{normalized_pmcid}")
            return cached_file

        # Rate limit before network request
        if rate_limiter is not None:
            rate_limiter.wait_if_needed()

        try:
            html_url = self.get_html_article_url(normalized_pmcid)
            if self.session is None:
                raise FullTextError(ErrorCodes.FULL007, operation="html_download")

            response = self.session.get(html_url, timeout=self.DEFAULT_TIMEOUT)
            response.raise_for_status()

            # Write HTML content to file using atomic write
            with atomic_write(output_path, "w", encoding="utf-8") as f:
                f.write(response.text)

            self.logger.info(f"Successfully downloaded HTML to {output_path}")
            self._save_to_cache(output_path, normalized_pmcid, "html")
            return output_path

        except requests.RequestException as e:
            self.logger.error(f"Failed to download HTML for PMC{normalized_pmcid}: {e}")
            return None
        except OSError as e:
            self.logger.error(
                f"File system error while saving HTML for PMC{normalized_pmcid}: {e}"
            )
            raise FullTextError(
                ErrorCodes.FULL009, context={"error_details": str(e)}, pmcid=normalized_pmcid
            ) from e

    def download_supplementary_files(
        self,
        pmcid: str,
        output_dir: str | Path | None = None,
        max_bytes: int = MAX_SUPPLEMENTARY_BYTES,
    ) -> list[SupplementaryFile]:
        """
        Download the supplementary files of an open-access article.

        Europe PMC serves them as one ZIP (``PMC{id}/supplementaryFiles``, inline images
        included), which is unpacked into ``output_dir``. With the file cache enabled the
        ZIP is cached and reused.

        Parameters
        ----------
        pmcid : str
            PMC ID of the paper (with or without 'PMC' prefix)
        output_dir : str or Path, optional
            Folder for the files, created if needed. Default: ``PMC{id}_supplementary``
            in the current directory. A file of the same name is replaced.
        max_bytes : int, optional
            Largest ZIP to accept, and largest total of the unpacked files
            (default 500 MiB).

        Returns
        -------
        list[SupplementaryFile]
            Path, file name and content type of each saved file.

        Raises
        ------
        FullTextError
            ``FULL001``/``FULL002`` for an invalid PMC ID; ``FULL003`` if there are no
            supplementary files (HTTP 404, or an empty archive); ``FULL008`` if access is
            denied (HTTP 403); ``FULL005`` if the request fails, the answer is not a
            usable ZIP or it is over ``max_bytes``; ``FULL009`` if writing fails.
        APIClientError
            ``FULL007`` if the client is closed and the ZIP is not cached.
        """
        return self._save_supplementary(pmcid, None, output_dir, max_bytes)

    def download_supplementary_file(
        self,
        pmcid: str,
        filename: str,
        output_dir: str | Path | None = None,
        max_bytes: int = MAX_SUPPLEMENTARY_BYTES,
    ) -> SupplementaryFile:
        """
        Download one supplementary file of an open-access article.

        Europe PMC has no request for a single file here: the whole ZIP is fetched (or
        taken from the file cache) and only ``filename`` is written. Parameters and
        errors are those of :meth:`download_supplementary_files`; ``filename`` is the
        base name of the file, and ``FULL003`` is also raised if the archive has no
        file of that name.
        """
        return self._save_supplementary(pmcid, filename, output_dir, max_bytes)[0]

    def _save_supplementary(
        self,
        pmcid: str,
        filename: str | None,
        output_dir: str | Path | None,
        max_bytes: int,
    ) -> list[SupplementaryFile]:
        """Fetch the supplementary ZIP and unpack all of it, or only ``filename``."""
        normalized_pmcid = self._validate_pmcid(pmcid)
        target = Path(output_dir or f"PMC{normalized_pmcid}_supplementary")

        def error(code: ErrorCodes, message: str) -> FullTextError:
            return FullTextError(
                code,
                message=f"PMC{normalized_pmcid}: {message}",
                context={"pmcid": normalized_pmcid},
            )

        try:
            with tempfile.TemporaryDirectory() as staging:
                archive_path = self._check_cache_for_file(normalized_pmcid, "zip")
                if archive_path is None or not zipfile.is_zipfile(archive_path):
                    archive_path = Path(staging) / "supplementary.zip"
                    self._fetch_supplementary_zip(normalized_pmcid, archive_path, max_bytes)
                    self._save_to_cache(archive_path, normalized_pmcid, "zip")

                with zipfile.ZipFile(archive_path) as archive:
                    members = list_members(archive)
                    if filename is not None:
                        if filename not in members:
                            raise error(
                                ErrorCodes.FULL003,
                                f"no supplementary file {filename!r}; "
                                f"the archive holds {sorted(members)}",
                            )
                        members = {filename: members[filename]}
                    if not members:
                        raise error(ErrorCodes.FULL003, "the supplementary archive is empty")
                    return extract_members(archive, members, target, max_bytes)
        except APIClientError as e:
            if e.error_code == ErrorCodes.FULL007:
                raise
            if e.error_code == ErrorCodes.HTTP404:
                raise error(
                    ErrorCodes.FULL003,
                    "no supplementary files (the article has none or is not open access)",
                ) from e
            if e.context.get("status_code") == 403:
                raise error(ErrorCodes.FULL008, "access to supplementary files denied") from e
            raise error(ErrorCodes.FULL005, f"supplementary request failed: {e}") from e
        except DownloadTooLarge as e:
            raise error(
                ErrorCodes.FULL005, f"supplementary files are over {max_bytes} bytes"
            ) from e
        # RuntimeError: an encrypted member; NotImplementedError: unknown compression
        except (
            requests.RequestException,
            zipfile.BadZipFile,
            zlib.error,
            ValueError,
            RuntimeError,
            NotImplementedError,
        ) as e:
            raise error(ErrorCodes.FULL005, f"unusable supplementary download: {e}") from e
        except OSError as e:
            raise error(ErrorCodes.FULL009, f"could not write supplementary files: {e}") from e

    def _fetch_supplementary_zip(self, normalized_pmcid: str, path: Path, max_bytes: int) -> None:
        """Stream the supplementary ZIP of one article to ``path``."""
        response = self._get(
            f"PMC{normalized_pmcid}/supplementaryFiles",
            params={"includeInlineImage": "true"},
            stream=True,
            timeout=60,
        )
        try:
            # requests follows redirects, so check where the bytes come from
            final = urlparse(response.url)
            if final.scheme not in ("http", "https") or final.hostname not in _EUROPE_PMC_HOSTS:
                raise ValueError(f"redirected outside Europe PMC, to {response.url}")
            declared = str(response.headers.get("content-length", ""))
            if declared.isdigit() and int(declared) > max_bytes:
                raise DownloadTooLarge(max_bytes)
            with open(path, "wb") as sink:
                copy_capped(response.iter_content(chunk_size=65536), sink, max_bytes)
        finally:
            response.close()
        if not zipfile.is_zipfile(path):
            raise ValueError("the response is not a ZIP archive")

    def _validate_pdf_content(self, file_path: Path) -> bool:
        """
        Validate that a downloaded file is a valid PDF.

        Parameters
        ----------
        file_path : Path
            Path to the downloaded file

        Returns
        -------
        bool
            True if file is a valid PDF, False otherwise
        """
        try:
            if not file_path.exists() or file_path.stat().st_size < 100:
                self.logger.warning(f"PDF file too small or doesn't exist: {file_path}")
                return False

            # Check PDF header
            with open(file_path, "rb") as f:
                header = f.read(4)
                if header != b"%PDF":
                    self.logger.warning(f"Invalid PDF header in {file_path}: {header!r}")
                    return False

            # Check file size (PDF should be at least a few KB for valid content)
            file_size = file_path.stat().st_size
            if file_size < 1024:  # Less than 1KB is likely not a valid PDF
                self.logger.warning(
                    f"PDF file suspiciously small ({file_size} bytes): {file_path}"
                )
                return False

            self.logger.debug(f"PDF validation passed for {file_path} ({file_size} bytes)")
            return True

        except Exception as e:
            self.logger.error(f"Error validating PDF {file_path}: {e}")
            return False

    @classmethod
    def _in_challenge_cooldown(cls, host: str) -> bool:
        """Whether ``host`` showed a browser check less than the cooldown ago."""
        with cls._challenged_lock:
            return cls._challenged_hosts.get(host, 0.0) > time.monotonic()

    @classmethod
    def _note_challenge(cls, host: str, response: Any) -> None:
        """Start the cooldown of ``host`` when ``response`` is Cloudflare's browser check."""
        if response.status_code == 403 and (
            str(response.headers.get("cf-mitigated", "")).lower() == "challenge"
        ):
            with cls._challenged_lock:
                already = cls._challenged_hosts.get(host, 0.0) > time.monotonic()
                cls._challenged_hosts[host] = time.monotonic() + cls.CHALLENGE_COOLDOWN_SECONDS
            if not already:
                logger.warning(
                    f"{host} is showing a browser check to scripted clients; skipping its PDF "
                    f"pages for {cls.CHALLENGE_COOLDOWN_SECONDS // 60} minutes"
                )

    def _try_pdf_endpoint(
        self,
        url: str,
        output_path: Path,
        endpoint_name: str,
        max_bytes: int | None = None,
        provenance: dict[str, Any] | None = None,
    ) -> bool:
        """
        Try downloading PDF from a specific endpoint with validation.

        Parameters
        ----------
        url : str
            URL to download from
        output_path : Path
            Where to save the file
        endpoint_name : str
            Name of the endpoint for logging

        Returns
        -------
        bool
            True if download successful and valid, False otherwise
        """
        host = urlparse(url).netloc
        if self._in_challenge_cooldown(host):
            self.logger.debug(f"Skipping {endpoint_name}: {host} is showing a browser check")
            return False
        try:
            self.logger.debug(f"Trying PDF download from {endpoint_name}: {url}")

            # Use atomic download with validation
            success = atomic_download(
                url=url,
                target_path=output_path,
                session_getter=lambda: self._pdf_http,
                validator=self._validate_pdf_content,
                content_type_check="application/pdf",
                max_bytes=max_bytes,
                on_response=lambda response: self._note_challenge(host, response),
                timeout=15,
            )

            if success:
                self.logger.info(f"Downloaded valid PDF via {endpoint_name}: {output_path}")
                if provenance is not None:
                    provenance["url"] = url
                return True
            else:
                return False

        except requests.RequestException as e:
            self.logger.error(f"Network error downloading from {endpoint_name}: {e}")
            return False
        except Exception as e:
            self.logger.error(f"Error downloading from {endpoint_name}: {e}")
            return False

    def _pmc_cloud_versions(self, normalized_pmcid: str) -> list[int]:
        """Version numbers of the article's folders in the PMC open-data bucket, newest first."""
        from pyeuropepmc.core.xml_parsing import parse_xml

        response = self._pdf_http.get(
            self.PMC_CLOUD_URL,
            params={"list-type": "2", "delimiter": "/", "prefix": f"PMC{normalized_pmcid}."},
            timeout=15,
        )
        if response.status_code != 200:
            return []
        root = parse_xml(response.content, what="The PMC open-data listing")
        pattern = re.compile(rf"PMC{normalized_pmcid}\.(\d+)/")
        versions = []
        for element in root.iter():
            # "PMC123.2/" -> 2; the listing's own <Prefix>PMC123.</Prefix> has no version
            match = pattern.fullmatch((element.text or "").strip())
            if match and element.tag.rsplit("}", 1)[-1] == "Prefix":
                versions.append(int(match.group(1)))
        return sorted(versions, reverse=True)

    def _pmc_cloud_metadata(self, normalized_pmcid: str, version: int) -> dict[str, Any]:
        """The article's ``PMC<id>.<v>.json`` in the bucket: licence and PDF checksum.

        ``{}`` when it is missing or unreadable; the PDF is then kept without either.
        """
        key = f"PMC{normalized_pmcid}.{version}/PMC{normalized_pmcid}.{version}.json"
        try:
            response = self._pdf_http.get(f"{self.PMC_CLOUD_URL}/{key}", timeout=15)
            data = response.json() if response.status_code == 200 else {}
        except (requests.RequestException, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _md5_of(path: Path) -> str:
        digest = hashlib.md5(usedforsecurity=False)  # a published checksum, not a defence
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
        return digest.hexdigest()

    def _pmc_cloud_accepts(
        self,
        normalized_pmcid: str,
        version: int,
        key: str,
        checked: dict[str, Any],
        staged: Path,
    ) -> bool:
        """Whether the staged bucket PDF is a valid PDF that matches its published MD5.

        Runs on the downloaded temporary file, before it can replace anything. Fills
        ``checked`` with the article's licence code and whether an MD5 was published.
        """
        if not self._validate_pdf_content(staged):
            return False
        metadata = self._pmc_cloud_metadata(normalized_pmcid, version)
        published = re.findall(r"md5=([0-9a-fA-F]{32})", str(metadata.get("pdf_url", "")))
        if published and self._md5_of(staged) != published[0].lower():
            self.logger.warning(f"{key} does not match its published MD5; discarded")
            return False
        checked.update(license=metadata.get("license_code"), md5=bool(published))
        return True

    def _try_pdf_from_pmc_cloud(
        self,
        normalized_pmcid: str,
        output_path: Path,
        max_bytes: int | None = None,
        provenance: dict[str, Any] | None = None,
    ) -> bool:
        """
        Try the PDF in NCBI's PMC Open Access Subset on AWS open data.

        Only open-access articles are in the subset; the newest version that has a PDF is
        taken. The article's metadata file supplies the licence and the PDF's MD5; a file
        that does not match its published MD5 is damaged and counts as "not here". Any
        failure means "not here", so the next step of the chain runs.
        """
        try:
            for version in self._pmc_cloud_versions(normalized_pmcid):
                key = f"PMC{normalized_pmcid}.{version}/PMC{normalized_pmcid}.{version}.pdf"
                url = f"{self.PMC_CLOUD_URL}/{key}"
                # Checked on the staged file, before it can replace one already at output_path
                checked: dict[str, Any] = {}

                if not atomic_download(
                    url=url,
                    target_path=output_path,
                    session_getter=lambda: self._pdf_http,
                    validator=partial(
                        self._pmc_cloud_accepts, normalized_pmcid, version, key, checked
                    ),
                    max_bytes=max_bytes,
                    timeout=30,
                ):
                    continue
                if provenance is not None:
                    provenance.update(
                        url=url, license=checked["license"], md5_verified=checked["md5"]
                    )
                self.logger.info(f"Downloaded valid PDF from the PMC open-data bucket: {key}")
                return True
        except Exception as e:  # noqa: BLE001 - a failing source must not stop the chain
            self.logger.debug(f"PMC open-data bucket gave no PDF for PMC{normalized_pmcid}: {e}")
        return False

    def _try_pdf_from_zip(
        self,
        normalized_pmcid: str,
        output_path: Path,
        max_bytes: int | None = None,
        provenance: dict[str, Any] | None = None,
    ) -> bool:
        """
        Try the article's ZIP in Europe PMC's bulk copy of the open-access PDFs.

        The archive is spooled to an anonymous temporary file, never held in memory, and
        abandoned once it passes ``max_bytes``; the PDF inside is extracted the same way.

        Parameters
        ----------
        normalized_pmcid : str
            Normalized PMC ID (without PMC prefix)
        output_path : Path
            Where to save the file
        max_bytes : int, optional
            Largest archive and largest PDF to accept

        Returns
        -------
        bool
            True if download successful and valid, False otherwise
        """
        try:
            batch = -(-int(normalized_pmcid) // 10_000)
            zip_url = self.PDF_ZIP_URL.format(batch=batch, pmcid=normalized_pmcid)
            self.logger.debug(f"Trying PDF download from ZIP archive: {zip_url}")
            response = self._get_pdf_zip(zip_url)
            try:
                if response.status_code != 200:
                    self.logger.debug(f"ZIP archive returned status {response.status_code}")
                    return False
                declared = str(response.headers.get("content-length", ""))
                if max_bytes is not None and declared.isdigit() and int(declared) > max_bytes:
                    self.logger.debug(f"ZIP for PMC{normalized_pmcid} is over {max_bytes} bytes")
                    return False
                with tempfile.TemporaryFile() as spool:
                    self._copy_capped(response.iter_content(chunk_size=65536), spool, max_bytes)
                    spool.seek(0)
                    saved = self._extract_pdf_from_zip(
                        spool, normalized_pmcid, output_path, max_bytes
                    )
                    if saved and provenance is not None:
                        provenance["url"] = zip_url
                    return saved
            finally:
                response.close()
        except _PdfTooLarge:
            self.logger.debug(f"ZIP or PDF for PMC{normalized_pmcid} is over {max_bytes} bytes")
            return False
        except Exception as e:
            self.logger.error(
                f"Error downloading or extracting ZIP for PMC{normalized_pmcid}: {e}"
            )
            return False

    def _get_pdf_zip(self, url: str) -> requests.Response:
        """GET the ZIP, once more after a dropped or timed-out connection.

        ftp.ebi.ac.uk often needs 10 s or more before it sends the first byte, and now and
        then longer than the 60 s read timeout allows.
        """
        get = cast("Callable[..., requests.Response]", self._pdf_http.get)
        try:
            return get(url, stream=True, timeout=(15, 60))
        except (requests.ConnectionError, requests.Timeout):
            return get(url, stream=True, timeout=(15, 60))

    def _extract_pdf_from_zip(
        self, archive: IO[bytes], normalized_pmcid: str, output_path: Path, max_bytes: int | None
    ) -> bool:
        """Save the first PDF in ``archive`` to ``output_path`` if it is a valid PDF."""
        with zipfile.ZipFile(archive) as zf:
            pdf_names = [name for name in zf.namelist() if name.lower().endswith(".pdf")]
            if not pdf_names:
                self.logger.debug(f"No PDF found in ZIP for PMC{normalized_pmcid}")
                return False
            member = zf.getinfo(pdf_names[0])
            if max_bytes is not None and member.file_size > max_bytes:
                raise _PdfTooLarge(max_bytes)
            # The size in the header is the archive's claim: the bytes read are what count
            temp_path = output_path.with_suffix(".tmp")
            try:
                with zf.open(member) as source, open(temp_path, "wb") as sink:
                    self._copy_capped(iter(lambda: source.read(65536), b""), sink, max_bytes)
                if not self._validate_pdf_content(temp_path):
                    return False
                temp_path.rename(output_path)
            finally:
                temp_path.unlink(missing_ok=True)
        self.logger.info(f"Downloaded valid PDF via OA ZIP: {output_path}")
        return True

    _bulk_ranges: list[tuple[int, int]] | None = None  # set per client once listed
    _BULK_ARCHIVE_NAME = re.compile(r"PMC(\d+)_PMC(\d+)\.xml\.gz")

    def _bulk_archive_ranges(self) -> list[tuple[int, int]]:
        """The ID ranges of the bulk archives on the server, sorted; ``[]`` when unreadable.

        Each archive holds about 10,000 IDs but the bounds are irregular
        (``PMC3010001_PMC3019986.xml.gz``), so they are read from the folder listing, once
        per client. A failed read is not remembered: the next call asks again.
        """
        if self._bulk_ranges is not None:
            return self._bulk_ranges
        try:
            response = requests.get(self.FTP_OA_BASE_URL, timeout=30)
        except requests.RequestException as e:
            self.logger.debug(f"Could not list the bulk archives: {e}")
            return []
        if response.status_code != 200:
            self.logger.debug(f"Bulk archive listing answered HTTP {response.status_code}")
            return []
        found = {
            (int(a), int(b)) for a, b in self._BULK_ARCHIVE_NAME.findall(response.text) if a <= b
        }
        self._bulk_ranges = sorted(found)
        return self._bulk_ranges

    def _determine_bulk_archive_range(self, pmcid: int) -> tuple[int, int] | None:
        """
        Find the bulk archive that holds the given PMC ID.

        Parameters
        ----------
        pmcid : int
            Numeric PMC ID

        Returns
        -------
        tuple[int, int] or None
            ``(start_id, end_id)`` of the archive, or ``None`` when no archive covers the ID
            (not open access, too new, or the listing could not be read)
        """
        ranges = self._bulk_archive_ranges()
        index = bisect.bisect_right(ranges, (pmcid, float("inf"))) - 1
        if index >= 0 and ranges[index][0] <= pmcid <= ranges[index][1]:
            return ranges[index]
        return None

    def _try_bulk_xml_download(self, pmcid: str, output_path: Path) -> bool:
        """
        Try to download XML from Europe PMC FTP OA bulk archives.

        Parameters
        ----------
        pmcid : str
            Numeric PMC ID (without PMC prefix)
        output_path : Path
            Path where to save the XML file

        Returns
        -------
        bool
            True if successfully downloaded and extracted, False otherwise
        """
        try:
            pmcid_int = int(pmcid)
            archive_range = self._determine_bulk_archive_range(pmcid_int)

            if not archive_range:
                self.logger.debug(f"Could not determine archive range for PMC{pmcid}")
                return False

            start_id, end_id = archive_range
            archive_name = f"PMC{start_id}_PMC{end_id}.xml.gz"
            archive_url = urljoin(self.FTP_OA_BASE_URL, archive_name)

            self.logger.debug(f"Trying to download bulk archive: {archive_url}")

            # Download the gzipped archive
            response = requests.get(archive_url, timeout=60, stream=True)
            if response.status_code != 200:
                self.logger.debug(
                    f"Bulk archive not found: {archive_url} (status: {response.status_code})"
                )
                return False

            # Create temporary file for the archive. Closing it (delete=False)
            # before reopening it by name for gzip.open() is required on
            # Windows, which refuses a second handle on a file still open
            # elsewhere; the fd is cleaned up in `finally`.
            temp_fd, temp_name = tempfile.mkstemp()
            try:
                with os.fdopen(temp_fd, "wb") as temp_file:
                    for chunk in response.iter_content(chunk_size=8192):
                        if chunk:
                            temp_file.write(chunk)

                # An archive holds many articles; keep only the requested one.
                try:
                    with gzip.open(temp_name, "rb") as gz_file:
                        article_xml = _extract_article_xml(gz_file, pmcid)
                except gzip.BadGzipFile:
                    self.logger.debug(f"Invalid gzip file: {archive_url}")
                    return False
                except (DefusedET.ParseError, DefusedXmlException, EOFError) as e:
                    self.logger.debug(f"Unreadable bulk archive {archive_url}: {e}")
                    return False
            finally:
                os.unlink(temp_name)

            if article_xml is None:
                self.logger.debug(f"PMC{pmcid} not found in bulk archive {archive_name}")
                return False

            with atomic_write(output_path, "w", encoding="utf-8") as f:
                f.write(article_xml)

            self.logger.info(f"Successfully downloaded XML from bulk archive: {archive_name}")
            return True

        except (OSError, requests.RequestException, ValueError) as e:
            self.logger.debug(f"Error during bulk XML download for PMC{pmcid}: {e}")
            return False

    def _try_fulltext_repo(self, normalized_pmcid: str, output_path: Path) -> bool:
        """
        Try to download XML using Europe PMC fulltextRepo endpoint.

        Parameters
        ----------
        normalized_pmcid : str
            Normalized PMC ID
        output_path : Path
            Output file path

        Returns
        -------
        bool
            True if successful, False otherwise
        """
        try:
            # _get prepends BASE_URL, so the endpoint must be relative to it.
            endpoint = f"PMC{normalized_pmcid}/fulltextRepo"
            self.logger.info(f"Trying fulltextRepo endpoint: {self.BASE_URL}{endpoint}")

            response = self._get(endpoint, timeout=30)
            self.logger.debug(f"fulltextRepo response: {response.status_code}")

            if response.status_code != 200:
                self.logger.debug(f"fulltextRepo returned status {response.status_code}")
                return False

            if not looks_like_jats_xml(response.text):
                self.logger.debug(
                    "fulltextRepo for PMC%s returned a non-XML body", normalized_pmcid
                )
                return False

            with atomic_write(output_path, "w", encoding="utf-8") as f:
                f.write(response.text)

            self.logger.info(f"Successfully downloaded XML from fulltextRepo: {output_path}")
            return True

        except APIClientError as e:
            self.logger.warning(f"fulltextRepo API failed for PMC{normalized_pmcid}: {e}")
            return False
        except requests.RequestException as e:
            self.logger.warning(
                f"Network error during fulltextRepo download for PMC{normalized_pmcid}: {e}"
            )
            return False
        except OSError as e:
            self.logger.error(f"File system error while saving XML for PMC{normalized_pmcid}: {e}")
            return False

    def _try_unpaywall_xml(
        self, normalized_pmcid: str, output_path: Path, doi: str | None = None
    ) -> bool:
        """
        Try to download XML using Unpaywall API via DOI lookup.

        Parameters
        ----------
        normalized_pmcid : str
            Normalized PMC ID
        output_path : Path
            Output file path
        doi : str, optional
            The article's DOI; looked up from Europe PMC when omitted

        Returns
        -------
        bool
            True if successful, False otherwise. A failed DOI lookup counts as
            "not found" rather than raising, like every other step of the chain.
        """
        # Unpaywall refuses requests without a contact address, so there is no
        # point in spending a Europe PMC request on the DOI without one.
        if not self.email:
            self.logger.debug(
                "Skipping Unpaywall XML fallback for PMC%s — no contact email "
                "(pass email= or set UNPAYWALL_EMAIL)",
                normalized_pmcid,
            )
            return False

        try:
            doi = doi or self._lookup_doi_for_pmcid(normalized_pmcid)
            if not doi:
                self.logger.debug(f"No DOI found for PMC{normalized_pmcid} in article details")
                return False

            self.logger.info(f"Looking up DOI in Unpaywall: {doi}")

            from pyeuropepmc.features.enrich.sources.unpaywall_client import UnpaywallClient

            unpaywall = UnpaywallClient(email=self.email, rate_limit_delay=0.6)

            best_location = unpaywall.get_best_oa_location(doi)
            if best_location is None:
                self.logger.debug(f"No OA location found via Unpaywall for DOI {doi}")
                return False

            # This is the *XML* fallback — only follow a link that yields XML.
            download_url = best_location.get("url_for_pdf") or best_location.get("url")
            if not download_url:
                self.logger.debug(f"No usable URL in Unpaywall location for DOI {doi}")
                return False

            self.logger.info(f"Downloading from Unpaywall: {download_url}")
            response = open_public(download_url, timeout=30, http=self._pdf_http, stream=True)
            if response is None:
                self.logger.warning(f"Refused the Unpaywall link for DOI {doi}: {download_url}")
                return False
            try:
                response.raise_for_status()
                content_type = response.headers.get("content-type", "").lower()
                text = (
                    self._read_capped_text(response, MAX_UNPAYWALL_XML_BYTES)
                    if "xml" in content_type
                    else ""
                )
            finally:
                response.close()

            if not looks_like_jats_xml(text):
                self.logger.debug(
                    "Unpaywall link for DOI %s is not XML (%s) — leaving it for the PDF chain",
                    doi,
                    content_type or "?",
                )
                return False

            with atomic_write(output_path, "w", encoding="utf-8") as f:
                f.write(text)

            if output_path.exists() and output_path.stat().st_size > 0:
                self.logger.info(f"Successfully downloaded XML from Unpaywall: {output_path}")
                return True
            self.logger.warning(f"Unpaywall XML download produced an empty file: {output_path}")
            return False

        except (UnpaywallError, APIClientError) as e:
            self.logger.warning(f"Unpaywall API error for PMC{normalized_pmcid}: {e}")
            return False
        except requests.RequestException as e:
            self.logger.warning(
                f"Network error during Unpaywall download for PMC{normalized_pmcid}: {e}"
            )
            return False
        except DownloadTooLarge:
            self.logger.warning(f"Unpaywall XML for PMC{normalized_pmcid} was too large")
            return False
        except OSError as e:
            self.logger.error(
                f"File system error while saving Unpaywall download for PMC{normalized_pmcid}: {e}"
            )
            return False

    _copy_capped = staticmethod(copy_capped)

    def _read_capped_text(self, response: Any, max_bytes: int) -> str:
        """The body of a streamed response as text; ``DownloadTooLarge`` past ``max_bytes``."""
        body = io.BytesIO()
        self._copy_capped(response.iter_content(chunk_size=65536), body, max_bytes)
        try:
            return body.getvalue().decode(response.encoding or "utf-8", errors="replace")
        except LookupError:  # the server named a charset Python does not know
            return body.getvalue().decode("utf-8", errors="replace")

    @staticmethod
    def _save_pdf_stream(
        response: Any,
        output_path: Path,
        max_bytes: int | None,
        validator: Callable[[Path], bool] | None = None,
    ) -> bool:
        """Write a streamed response to ``output_path`` if it passes, else change nothing.

        Returns ``False`` when the response declares, or turns out to have, more than
        ``max_bytes`` (``None`` means no limit), or when ``validator`` rejects the staged
        file. A file already at ``output_path`` is replaced only by content that passed.
        """
        declared = str(response.headers.get("content-length", ""))
        if max_bytes is not None and declared.isdigit() and int(declared) > max_bytes:
            response.close()
            return False
        saved = write_validated(
            response.iter_content(chunk_size=8192), output_path, max_bytes, validator
        )
        if not saved:
            response.close()
        return saved

    def _try_unpaywall_pdf(
        self,
        normalized_pmcid: str,
        output_path: Path,
        doi: str | None = None,
        max_bytes: int | None = None,
        provenance: dict[str, Any] | None = None,
    ) -> bool:
        """
        Try to download PDF using Unpaywall API via DOI lookup.

        Parameters
        ----------
        normalized_pmcid : str
            Normalized PMC ID
        output_path : Path
            Output file path
        doi : str, optional
            The article's DOI; looked up from Europe PMC when omitted

        Returns
        -------
        bool
            True if successful, False otherwise. A failed DOI lookup counts as
            "not found" rather than raising, like every other step of the chain.
        """
        if not self.email:
            self.logger.debug(
                "Skipping Unpaywall PDF fallback for PMC%s — no contact email",
                normalized_pmcid,
            )
            return False

        try:
            doi = doi or self._lookup_doi_for_pmcid(normalized_pmcid)
            if not doi:
                self.logger.debug(f"No DOI found for PMC{normalized_pmcid} in article details")
                return False

            self.logger.info(f"Looking up DOI in Unpaywall for PDF: {doi}")

            from pyeuropepmc.features.enrich.sources.unpaywall_client import UnpaywallClient

            unpaywall = UnpaywallClient(email=self.email, rate_limit_delay=0.6)

            # Try to get OA location with PDF
            best_location = unpaywall.get_best_oa_location(doi)

            if best_location is None:
                self.logger.debug(f"No OA location found via Unpaywall for DOI {doi}")
                return False

            url_for_pdf = best_location.get("url_for_pdf")
            url = best_location.get("url")

            download_url = url_for_pdf or url

            if not download_url:
                self.logger.debug(f"No PDF URL found in Unpaywall location for DOI {doi}")
                return False

            # Check if it's actually a PDF URL
            download_url_lower = download_url.lower()
            if "pdf" not in download_url_lower and "full" not in download_url_lower:
                self.logger.debug(f"Unpaywall URL doesn't appear to be PDF: {download_url}")
                return False

            self.logger.info(f"Downloading PDF from Unpaywall: {download_url}")

            # Download the PDF from Unpaywall
            response = open_public(download_url, timeout=30, http=self._pdf_http, stream=True)
            if response is None:
                self.logger.warning(f"Refused the Unpaywall link for DOI {doi}: {download_url}")
                return False
            try:
                response.raise_for_status()

                # Validate content type
                content_type = response.headers.get("content-type", "").lower()
                if "pdf" not in content_type and "application" not in content_type:
                    self.logger.warning(f"Unexpected content type from Unpaywall: {content_type}")
                    return False

                if not self._save_pdf_stream(
                    response, output_path, max_bytes, self._validate_pdf_content
                ):
                    self.logger.warning(
                        f"Unpaywall PDF for PMC{normalized_pmcid} was too large or not a valid PDF"
                    )
                    return False
            finally:
                response.close()

            self.logger.info(f"Successfully downloaded PDF from Unpaywall: {output_path}")
            if provenance is not None:
                provenance.update(url=download_url, license=best_location.get("license"))
            return True

        except (UnpaywallError, APIClientError) as e:
            self.logger.warning(f"Unpaywall API error for PMC{normalized_pmcid}: {e}")
            return False
        except requests.RequestException as e:
            self.logger.warning(
                f"Network error during Unpaywall download for PMC{normalized_pmcid}: {e}"
            )
            return False
        except OSError as e:
            self.logger.error(
                f"File system error while saving Unpaywall PDF for PMC{normalized_pmcid}: {e}"
            )
            return False

    def search_and_download_fulltext(
        self,
        query: str,
        format_type: str = "pdf",
        max_results: int = 10,
        output_dir: str | Path | None = None,
        only_available: bool = True,
    ) -> dict[str, Path | None]:
        """
        End-to-end workflow: search papers and download full text content.

        This method combines search functionality with full text download,
        automatically filtering for papers that have the requested format available.

        Parameters
        ----------
        query : str
            Search query for Europe PMC
        format_type : str, optional
            Format to download ('pdf', 'xml', or 'html', default is 'pdf')
        max_results : int, optional
            Maximum number of papers to process (default is 10)
        output_dir : str or Path, optional
            Directory to save files. If None, uses current directory
        only_available : bool, optional
            If True, only process papers where the format is available (default is True)

        Returns
        -------
        Dict[str, Optional[Path]]
            Dictionary mapping PMC IDs to downloaded file paths (or None if failed)

        Raises
        ------
        FullTextError
            If format_type is invalid or search fails
        """
        self._validate_search_download_params(format_type, output_dir)
        output_dir = self._prepare_output_directory(output_dir)

        pmcids = self._search_for_pmcids(query, max_results)
        if not pmcids:
            return {}

        if only_available:
            pmcids = self._filter_available_pmcids(pmcids, format_type)

        return self._download_by_format(pmcids, format_type, output_dir)

    def _validate_search_download_params(
        self, format_type: str, output_dir: str | Path | None
    ) -> None:
        """Validate parameters for search and download."""
        if format_type not in ["pdf", "xml", "html"]:
            raise FullTextError(
                ErrorCodes.FULL004,
                context={"provided_format": format_type},
                format_type=format_type,
            )

    def _prepare_output_directory(self, output_dir: str | Path | None) -> Path:
        """Prepare and create output directory."""
        output_dir = Path.cwd() if output_dir is None else Path(output_dir)

        output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir

    def _search_for_pmcids(self, query: str, max_results: int) -> list[str]:
        """Search for papers and extract PMC IDs."""
        from pyeuropepmc.features.literature.search import SearchClient

        self.logger.info(f"Starting search and download for query: '{query}'")

        search_client = SearchClient(rate_limit_delay=self.rate_limit_delay)
        try:
            search_results = search_client.search(query, pageSize=max_results)
            papers = self._extract_papers_from_results(search_results)
            return self._extract_pmcids_from_papers(papers)
        finally:
            search_client.close()

    def _extract_papers_from_results(
        self, search_results: dict[str, Any] | list[dict[str, Any]] | str
    ) -> list[dict[str, Any]]:
        """Extract papers list from search results."""
        if isinstance(search_results, dict) and "resultList" in search_results:
            result_list = search_results["resultList"].get("result", [])
            return result_list if isinstance(result_list, list) else []
        elif isinstance(search_results, list):
            return search_results
        else:
            self.logger.warning("Unexpected search result format")
            return []

    def _extract_pmcids_from_papers(self, papers: list[dict[str, Any]]) -> list[str]:
        """Extract PMC IDs from papers list."""
        pmcids = []
        for paper in papers:
            pmcid = paper.get("pmcid") if isinstance(paper, dict) else None
            if pmcid:  # Europe PMC sends "pmcid": null for records without a PMC ID
                pmcids.append(pmcid.replace("PMC", ""))
        return pmcids

    def _filter_available_pmcids(self, pmcids: list[str], format_type: str) -> list[str]:
        """Filter PMC IDs to only include those with available content."""
        available_pmcids = []
        for pmcid in pmcids:
            try:
                availability = self.check_fulltext_availability(pmcid)
                if availability.get(format_type, False):
                    available_pmcids.append(pmcid)
            except Exception as e:
                self.logger.warning(f"Failed to check availability for PMC{pmcid}: {e}")
                continue

        self.logger.info(f"Found {len(available_pmcids)} papers with {format_type} available")
        return available_pmcids

    def _download_by_format(
        self, pmcids: list[str], format_type: str, output_dir: Path
    ) -> dict[str, Path | None]:
        """Download content by format type."""
        if format_type in ["pdf", "xml"]:
            return self.download_fulltext_batch(pmcids, format_type, output_dir)

        # HTML format
        results = {}
        for pmcid in pmcids:
            try:
                output_path = output_dir / f"PMC{pmcid}.html"
                result = self.download_html_by_pmcid(pmcid, output_path)
                results[pmcid] = result
            except Exception as e:
                self.logger.error(f"Failed to download HTML for PMC{pmcid}: {e}")
                results[pmcid] = None
        return results

    # API Response Cache Management Methods

    def get_api_cache_stats(self) -> dict[str, Any]:
        """
        Get API response cache statistics.

        Note: This is for API response caching only. File caching statistics
        are available via get_cache_stats().

        Returns:
            Dict containing API response cache stats (size, eviction stats, etc.)
        """
        try:
            return self._cache.get_stats()
        except Exception as e:
            self.logger.warning(f"Failed to get API cache stats: {e}")
            return {}

    def get_api_cache_health(self) -> dict[str, Any]:
        """
        Get API response cache health status.

        Returns:
            Dict containing cache health metrics (hit rate, miss rate, errors)
        """
        try:
            return self._cache.get_health()
        except Exception as e:
            self.logger.warning(f"Failed to get API cache health: {e}")
            return {}

    def clear_api_cache(self) -> bool:
        """
        Clear all API response cached data.

        Note: This only clears API response cache. Downloaded files in the
        file cache directory are not affected. Use clear_cache() to manage
        file cache.

        Returns:
            True if cache was cleared successfully, False otherwise
        """
        try:
            return self._cache.clear()
        except Exception as e:
            self.logger.warning(f"Failed to clear API cache: {e}")
            return False

    def invalidate_fulltext_cache(self, pmcid: str | None = None) -> int:
        """
        Invalidate cached fulltext availability data matching the pattern.

        Args:
            pmcid: Optional PMC ID filter. Only the entry of that exact ID is
                removed: "PMC123" leaves "PMC1234" cached.

        Returns:
            Number of cache entries invalidated
        """
        try:
            if pmcid:
                # Normalize PMCID; availability keys end in the bare number.
                normalized = pmcid.replace("PMC", "")
                pattern = f"*:{normalized}"
            else:
                pattern = "*"

            return self._cache.invalidate_pattern(pattern)
        except Exception as e:
            self.logger.warning(f"Failed to invalidate fulltext cache: {e}")
            return 0

    def close(self) -> None:
        """
        Close the client and cleanup resources including API response cache.

        Note: This doesn't remove downloaded files from the file cache directory.
        """
        try:
            self._cache.close()
        except Exception as e:
            self.logger.warning(f"Error closing API response cache: {e}")
        if self._identifier_resolver is not None:
            self._identifier_resolver.close()
        super().close()

    def export_results(
        self,
        results: list[dict[str, Any]],
        format: str = "dataframe",
        path: str | None = None,
        **kwargs: Any,
    ) -> Any:
        """
        Export fulltext results using the specified format.

        Args:
            results: List of result dicts to export
            format: Export format ('dataframe', 'csv', 'excel', 'json', 'markdown')
            path: Optional file path for file-based exports
            **kwargs: Additional options for export (e.g., pretty for JSON)

        Returns:
            Exported data (DataFrame, str, bytes, etc.)
        """
        from pyeuropepmc.utils import export

        if format == "dataframe":
            return export.to_dataframe(results)
        elif format == "csv":
            return export.to_csv(results, path)
        elif format == "excel":
            return export.to_excel(results, path)
        elif format == "json":
            return export.to_json(results, path, **kwargs)
        elif format == "markdown":
            return export.to_markdown_table(results)
        else:
            raise ValueError(f"Unsupported export format: {format}")

    def analyze_download(
        self,
        pmcid: str,
        output_dir: str | Path | None = None,
        run_all_strategies: bool = False,
    ) -> DownloadReport:
        """
        Run comprehensive download analysis for a single PMCID.

        Tests all available download strategies and generates a detailed
        report tracking each attempt, fallback chain execution, and
        error details.

        Parameters
        ----------
        pmcid : str
            PMC ID to analyze
        output_dir : str or Path, optional
            Directory to save analysis report. If None, saves to current directory
        run_all_strategies : bool, default False
            If True, runs all 6 strategies (REST XML, REST PDF, FTP XML,
            FTP PDF, fulltextRepo, Search). If False, uses the built-in
            fallback chain in download methods.

        Returns
        -------
        DownloadReport
            Comprehensive report with all download attempts, results, and analysis

        Examples
        --------
        >>> client = FullTextClient()
        >>> report = client.analyze_download("PMC11537498")
        >>> print(report)
        >>> report.save("analysis_report.json")
        """
        report = DownloadReport(pmcid)
        self.logger.info(f"Starting download analysis for {pmcid}")

        try:
            normalized_pmcid = self._validate_pmcid(pmcid)
        except Exception as e:
            report.add_attempt(
                method="validation",
                success=False,
                error=str(e),
                error_code="VALIDATION_FAILED",
            )
            report.overall_status = "failed"
            if output_dir:
                # The ID did not validate, so there is no normalised form to name the file by.
                file_stem = re.sub(r"[^A-Za-z0-9_-]", "_", str(pmcid))
                report.save(Path(output_dir) / f"{file_stem}_analysis.json")
            return report

        output_dir_path = Path(output_dir) if output_dir else Path.cwd()
        output_dir_path.mkdir(parents=True, exist_ok=True)

        if run_all_strategies:
            report = self._analyze_all_strategies(report, normalized_pmcid, output_dir_path)
        else:
            report = self._analyze_fallback_chain(report, normalized_pmcid, output_dir_path)

        self.logger.info(f"Download analysis complete for {pmcid}: {report.overall_status}")

        if output_dir:
            output_path = output_dir_path / f"PMC{normalized_pmcid}_analysis.json"
            report.save(output_path)
            self.logger.info(f"Analysis saved to: {output_path}")

        return report

    def _analyze_all_strategies(
        self, report: DownloadReport, normalized_pmcid: str, output_dir: Path
    ) -> DownloadReport:
        """Run all 6 download strategies and record results."""

        client = FullTextClient(enable_cache=False, rate_limit_delay=self.rate_limit_delay)

        strategies: list[tuple[str, StrategyFunc]] = [
            (
                "REST XML",
                lambda: client.download_xml_by_pmcid(
                    normalized_pmcid, output_dir / f"PMC{normalized_pmcid}.xml"
                ),
            ),
            (
                "REST PDF",
                lambda: client.download_pdf_by_pmcid(
                    normalized_pmcid, output_dir / f"PMC{normalized_pmcid}.pdf"
                ),
            ),
            (
                "FTP XML",
                lambda: client.download_xml_by_pmcid_bulk(
                    normalized_pmcid, output_dir / f"PMC{normalized_pmcid}_ftp.xml"
                ),
            ),
            (
                "fulltextRepo",
                lambda: self._try_fulltext_repo_analysis(normalized_pmcid, output_dir),
            ),
            ("Search HTML/PDF", lambda: self._try_search_analysis(normalized_pmcid)),
            (
                "Unpaywall (via download)",
                lambda: client.download_xml_by_pmcid(
                    normalized_pmcid, output_dir / f"PMC{normalized_pmcid}_unpaywall.xml"
                ),
            ),
        ]

        for i, (name, strategy_func) in enumerate(strategies, 1):
            self.logger.info(f"[{i}/{len(strategies)}] Testing strategy: {name}")
            start_time = time.time()

            try:
                result = strategy_func()
                elapsed = time.time() - start_time

                if result:
                    if isinstance(result, str | Path):
                        path = str(result)
                        success = True
                        error = None
                    elif isinstance(result, bool):
                        path = None
                        success = result
                        error = None
                    else:
                        path = str(result) if result else None
                        success = bool(result)
                        error = None
                else:
                    path = None
                    success = False
                    error = "No result returned"

                report.add_attempt(
                    method=name,
                    success=success,
                    path=path,
                    elapsed_seconds=elapsed,
                )
                report.add_fallback(i, name, True, success)

                if success:
                    self.logger.info(f"  ✓ SUCCESS: {name}")
                else:
                    self.logger.warning(f"  ✗ FAILED: {name} - {error}")

            except FullTextError as e:
                elapsed = time.time() - start_time
                report.add_attempt(
                    method=name,
                    success=False,
                    error=str(e),
                    error_code=str(e.error_code) if hasattr(e, "error_code") else "FULLTEXT_ERROR",
                    elapsed_seconds=elapsed,
                )
                report.add_fallback(i, name, True, False)
                self.logger.warning(f"  ✗ FAILED: {name} - {e}")
            except Exception as e:
                elapsed = time.time() - start_time
                report.add_attempt(
                    method=name,
                    success=False,
                    error=str(e),
                    error_code="UNEXPECTED_ERROR",
                    elapsed_seconds=elapsed,
                )
                report.add_fallback(i, name, True, False)
                self.logger.error(f"  ✗ ERROR: {name} - {e}")

        return report

    def _try_fulltext_repo_analysis(self, normalized_pmcid: str, output_dir: Path) -> Path | None:
        """Analyze fulltextRepo endpoint without caching."""
        try:
            url = f"https://www.ebi.ac.uk/europepmc/webservices/rest/PMC{normalized_pmcid}/fulltextRepo"
            response = requests.get(url, timeout=30)
            if response.status_code == 200:
                output_path = output_dir / f"PMC{normalized_pmcid}_fulltextrepo.xml"
                with open(output_path, "w", encoding="utf-8") as f:
                    f.write(response.text)
                return output_path
        except Exception:
            self.logger.debug(
                f"Exception in _try_fulltext_repo_analysis for PMC{normalized_pmcid}",
                exc_info=True,
            )
        return None

    def _try_search_analysis(self, normalized_pmcid: str) -> dict[str, Any] | None:
        """Analyze search API for full-text URLs."""
        try:
            from pyeuropepmc.features.literature.search import SearchClient

            search_client = SearchClient(rate_limit_delay=self.rate_limit_delay)
            try:
                results = search_client.search(f"PMC{normalized_pmcid}", result_type="core")
                if isinstance(results, dict) and results.get("hitCount", 0) > 0:
                    records = results.get("resultList", {}).get("result", [])
                    if records:
                        return {"found": True, "record": records[0]}
            finally:
                search_client.close()
        except Exception:
            self.logger.debug(
                f"Exception in _try_search_analysis for PMC{normalized_pmcid}",
                exc_info=True,
            )
        return None

    def _analyze_fallback_chain(
        self, report: DownloadReport, normalized_pmcid: str, output_dir: Path
    ) -> DownloadReport:
        """Analyze the built-in fallback chain execution."""
        fallback_methods = [
            ("cache", False),
            ("rest_xml", True),
            ("bulk_xml", True),
            ("fulltextRepo", True),
            ("unpaywall_xml", True),
        ]

        for position, (method_name, should_try) in enumerate(fallback_methods, 1):
            if not should_try:
                continue

            report.add_fallback(position, method_name, True, False)

            result: Path | None
            try:
                if method_name == "rest_xml":
                    start_time = time.time()
                    result = self.download_xml_by_pmcid(
                        normalized_pmcid, output_dir / f"PMC{normalized_pmcid}.xml"
                    )
                    elapsed = time.time() - start_time
                    if result:
                        report.add_attempt(
                            method=method_name,
                            success=True,
                            path=str(result),
                            elapsed_seconds=elapsed,
                        )
                        report.add_fallback(position, method_name, True, True)
                        return report
                elif method_name == "bulk_xml":
                    start_time = time.time()
                    result = self.download_xml_by_pmcid_bulk(
                        normalized_pmcid, output_dir / f"PMC{normalized_pmcid}_bulk.xml"
                    )
                    elapsed = time.time() - start_time
                    if result:
                        report.add_attempt(
                            method=method_name,
                            success=True,
                            path=str(result),
                            elapsed_seconds=elapsed,
                        )
                        report.add_fallback(position, method_name, True, True)
                        return report
                elif method_name == "fulltextRepo":
                    start_time = time.time()
                    result = self._try_fulltext_repo_analysis(normalized_pmcid, output_dir)
                    elapsed = time.time() - start_time
                    if result:
                        report.add_attempt(
                            method=method_name,
                            success=True,
                            path=str(result),
                            elapsed_seconds=elapsed,
                        )
                        report.add_fallback(position, method_name, True, True)
                        return report
                elif method_name == "unpaywall_xml":
                    start_time = time.time()
                    result = self.download_xml_by_pmcid(
                        normalized_pmcid, output_dir / f"PMC{normalized_pmcid}_unpaywall.xml"
                    )
                    elapsed = time.time() - start_time
                    if result:
                        report.add_attempt(
                            method=method_name,
                            success=True,
                            path=str(result),
                            elapsed_seconds=elapsed,
                        )
                        report.add_fallback(position, method_name, True, True)
                        return report
            except FullTextError as e:
                elapsed = time.time() - start_time
                report.add_attempt(
                    method=method_name,
                    success=False,
                    error=str(e),
                    error_code=str(e.error_code) if hasattr(e, "error_code") else "FULLTEXT_ERROR",
                    elapsed_seconds=elapsed,
                )
                self.logger.warning(f"Fallback method failed: {method_name} - {e}")
            except Exception as e:
                elapsed = time.time() - start_time
                report.add_attempt(
                    method=method_name,
                    success=False,
                    error=str(e),
                    error_code="UNEXPECTED_ERROR",
                    elapsed_seconds=elapsed,
                )
                self.logger.error(f"Fallback method error: {method_name} - {e}")

        report.overall_status = "failed"
        return report

    def download_fulltext_batch_parallel(  # noqa: C901
        self,
        pmcids: list[str],
        format_type: str = "pdf",
        output_dir: str | Path | None = None,
        skip_errors: bool = True,
        max_workers: int | None = None,
        show_progress: bool = True,
        verbose: bool = False,
    ) -> dict[str, Path | None]:
        """
        Download full text content for multiple PMC IDs using parallel execution.

        Uses ThreadPoolExecutor for concurrent downloads with rate limiting and
        progress tracking. Each worker has its own rate limiter and its own HTTP session;
        the client's ``session`` is not reassigned, so the client can still be used from
        other threads while the batch runs. For ``format_type="xml"``,
        ``download_stats["xml_sources"]`` maps each PMC ID to the source of its file
        (``None`` if it failed).

        Parameters
        ----------
        pmcids : List[str]
            List of PMC IDs to download
        format_type : str, optional
            Format type ('pdf', 'xml', or 'html', default is 'pdf')
        output_dir : str or Path, optional
            Directory to save files. If None, uses current directory
        skip_errors : bool, optional
            If True, continue downloading other files when one fails (default is True)
        max_workers : int, optional
            Number of parallel workers. If None, auto-detects CPU cores
            and uses min(cpu_count(), 8). Range: 1-8
        show_progress : bool, optional
            If True, display tqdm progress bar (default is True)
        verbose : bool, optional
            If True, enable verbose logging (default is False)

        Returns
        -------
        Dict[str, Optional[Path]]
            Dictionary mapping PMC IDs to downloaded file paths (or None if failed)

        Raises
        ------
        FullTextError
            If skip_errors is False and any download fails

        Examples
        --------
        >>> client = FullTextClient()
        >>> results = client.download_fulltext_batch_parallel(pmcids)
        >>> results = client.download_fulltext_batch_parallel(pmcids, max_workers=4)
        >>> print(client.download_stats)
        """
        if not pmcids:
            self.logger.warning("No PMC IDs provided for download")
            self.download_stats = {
                "total_items": 0,
                "format_type": format_type,
                "max_workers": 1,
                "start_time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "end_time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "total_time_seconds": 0.0,
                "avg_speed": 0.0,
                "success_rate": 0.0,
                "worker_stats": {
                    0: {"requests": 0, "failures": 0, "successes": 0, "time_spent": 0.0}
                },
                "global_stats": {"total_requests": 0, "total_failures": 0, "total_successes": 0},
                "xml_sources": {},
            }
            return {}

        self.logger.info(
            f"Starting parallel batch download for {len(pmcids)} PMC IDs, "
            f"format: {format_type}, workers: {max_workers or 'auto'}"
        )
        output_dir = Path.cwd() if output_dir is None else Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        # Auto-detect workers if not specified
        if max_workers is None:
            cpu_count = os.cpu_count() or 4
            max_workers = min(cpu_count, 8)
        else:
            max_workers = max(1, min(max_workers, 8))

        self.logger.info(f"Using {max_workers} parallel workers")

        # Initialize rate limiters for each worker
        rate_limiters = {
            i: RateLimiter(worker_id=i, max_requests_per_second=1.0) for i in range(max_workers)
        }

        # Initialize locks for thread-safe updates
        stats_lock = Lock()
        progress_lock = Lock()
        session_registry_lock = Lock()
        session_registry: dict[tuple[int, int], Session] = {}

        # Track errors for early termination
        error_occurred = False

        # Thread-local storage for worker sessions
        thread_local = local()

        def get_thread_key() -> tuple[int, int]:
            """Get a unique key combining worker_id and thread_id."""
            return (thread_id_counter[0], threading.get_ident())

        thread_id_counter: list[int] = [0]

        # Initialize statistics tracking
        self.download_stats = {
            "total_items": len(pmcids),
            "format_type": format_type,
            "max_workers": max_workers,
            "start_time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "worker_stats": {
                i: {"requests": 0, "failures": 0, "successes": 0, "time_spent": 0.0}
                for i in range(max_workers)
            },
            "global_stats": {"total_requests": 0, "total_failures": 0, "total_successes": 0},
            "end_time": "",
            "total_time_seconds": 0.0,
            "avg_speed": 0.0,
            "success_rate": 0.0,
            "xml_sources": {},
        }

        if verbose:
            logger.debug(f"Rate limiters initialized for {max_workers} workers")

        results: dict[str, Path | None] = {}
        progress_info = ProgressInfo(total_items=len(pmcids), format_type=format_type)
        progress_info.start_time = time.time()

        def get_worker_session(worker_id: int) -> Session:
            """Get or create a thread-local session for the current worker."""
            thread_key = get_thread_key()
            if not hasattr(thread_local, "session") or thread_local.session is None:
                new_session = Session()
                new_session.headers.update({"User-Agent": get_user_agent()})
                thread_local.session = new_session
                with session_registry_lock:
                    session_registry[thread_key] = new_session
            thread_session: Session = thread_local.session
            return thread_session

        def cleanup_sessions() -> None:
            """Close all sessions in the registry."""
            with session_registry_lock:
                for session in session_registry.values():
                    with suppress(Exception):
                        session.close()
                session_registry.clear()

        try:

            def worker_download(args: tuple[int, str]) -> tuple[str, Path | None, dict[str, Any]]:
                """Worker function to download a single item."""
                worker_id, pmcid = args
                rate_limiter = rate_limiters[worker_id]
                worker_start = time.time()
                result = None
                error_info = None

                try:
                    if format_type == "xml":
                        self.download_stats["xml_sources"][pmcid] = None
                    # Validate and download using thread-local session
                    normalized_pmcid = self._validate_pmcid(pmcid)

                    # Each worker thread has its own session
                    session = get_worker_session(worker_id)

                    try:
                        if format_type == "pdf":
                            output_path = output_dir / f"PMC{normalized_pmcid}.pdf"
                            result = self._download_pdf_with_session(
                                pmcid, output_path, session, rate_limiter
                            )
                        elif format_type == "xml":
                            output_path = output_dir / f"PMC{normalized_pmcid}.xml"
                            result = self._download_xml_with_session(
                                pmcid, output_path, session, rate_limiter
                            )
                            # Per thread, so this is the call made just above
                            self.download_stats["xml_sources"][pmcid] = self.last_xml_source
                        elif format_type == "html":
                            output_path = output_dir / f"PMC{normalized_pmcid}.html"
                            result = self._download_html_with_session(
                                pmcid, output_path, session, rate_limiter
                            )
                        else:
                            raise FullTextError(ErrorCodes.FULL010, format_type=format_type)
                    except FullTextError:
                        raise
                    except Exception as e:
                        raise FullTextError(ErrorCodes.FULL001, context={"error": str(e)}) from e

                except FullTextError as e:
                    worker_time = time.time() - worker_start
                    with stats_lock:
                        self.download_stats["worker_stats"][worker_id]["requests"] += 1
                        self.download_stats["worker_stats"][worker_id]["time_spent"] += worker_time
                        self.download_stats["worker_stats"][worker_id]["failures"] += 1

                    error_info = {"worker_id": worker_id, "elapsed": worker_time, "error": str(e)}
                    if not skip_errors:
                        raise
                    return pmcid, None, error_info

                worker_time = time.time() - worker_start
                with stats_lock:
                    self.download_stats["worker_stats"][worker_id]["requests"] += 1
                    self.download_stats["worker_stats"][worker_id]["time_spent"] += worker_time
                    if result:
                        self.download_stats["worker_stats"][worker_id]["successes"] += 1
                    else:
                        self.download_stats["worker_stats"][worker_id]["failures"] += 1

                file_size = result.stat().st_size if result else 0
                result_dict = {
                    "worker_id": worker_id,
                    "elapsed": worker_time,
                    "file_size": file_size,
                }
                return pmcid, result, result_dict

            # Use ThreadPoolExecutor for parallel downloads
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                if show_progress:
                    with tqdm(
                        total=len(pmcids),
                        desc=f"Parallel Download ( Workers: {max_workers} )",
                        unit="item",
                        dynamic_ncols=True,
                    ) as pbar:
                        futures = {
                            executor.submit(worker_download, (i % max_workers, pmcid)): (i, pmcid)
                            for i, pmcid in enumerate(pmcids)
                        }

                        for future in as_completed(futures):
                            if skip_errors and error_occurred:
                                continue

                            i, pmcid = futures[future]
                            try:
                                worker_pmcid, result, stats = future.result()
                                with progress_lock:
                                    if result:
                                        progress_info.successful_downloads += 1
                                        if result.exists():
                                            size = result.stat().st_size
                                            progress_info.total_downloaded_bytes += size
                                    else:
                                        progress_info.failed_downloads += 1

                                progress_info.current_item = i + 1
                                progress_info.current_pmcid = worker_pmcid
                                results[worker_pmcid] = result

                                pbar.update(1)
                                pbar.set_postfix(
                                    {
                                        "worker": stats["worker_id"],
                                        "success": progress_info.successful_downloads,
                                        "failed": progress_info.failed_downloads,
                                        "speed": f"{progress_info.completion_rate:.2f} items/s",
                                    }
                                )

                            except Exception as e:
                                _, pmcid_from_future = futures[future]
                                worker_id = futures[future][0]
                                self.logger.error(
                                    f"Worker {worker_id} error for {pmcid_from_future}: {e}"
                                )
                                error_occurred = True
                                with progress_lock:
                                    progress_info.failed_downloads += 1
                                    ws = self.download_stats["worker_stats"]
                                    if isinstance(ws, dict) and worker_id in ws:
                                        ws[worker_id]["failures"] += 1
                                results[pmcid_from_future] = None
                                if not skip_errors:
                                    raise

                else:
                    futures = {
                        executor.submit(worker_download, (i % max_workers, pmcid)): (i, pmcid)
                        for i, pmcid in enumerate(pmcids)
                    }

                    for future in as_completed(futures):
                        if skip_errors and error_occurred:
                            continue

                        i, pmcid = futures[future]
                        try:
                            worker_pmcid, result, stats = future.result()
                            with progress_lock:
                                if result:
                                    progress_info.successful_downloads += 1
                                    if result.exists():
                                        progress_info.total_downloaded_bytes += (
                                            result.stat().st_size
                                        )
                                else:
                                    progress_info.failed_downloads += 1

                            progress_info.current_item = i + 1
                            progress_info.current_pmcid = worker_pmcid
                            results[worker_pmcid] = result

                        except Exception as e:
                            _, pmcid_from_future = futures[future]
                            worker_id = futures[future][0]
                            self.logger.error(
                                f"Worker {worker_id} error for {pmcid_from_future}: {e}"
                            )
                            error_occurred = True
                            with progress_lock:
                                progress_info.failed_downloads += 1
                                ws = self.download_stats["worker_stats"]
                                if isinstance(ws, dict) and worker_id in ws:
                                    ws[worker_id]["failures"] += 1
                            results[pmcid_from_future] = None
                            if not skip_errors:
                                raise

        finally:
            cleanup_sessions()

        # Update global statistics
        self.download_stats["end_time"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self.download_stats["total_time_seconds"] = time.time() - progress_info.start_time
        total_time: float = self.download_stats["total_time_seconds"]
        avg_speed: float = len(pmcids) / total_time if total_time > 0 else 0
        self.download_stats["avg_speed"] = avg_speed

        global_stats: dict[str, int] = self.download_stats["global_stats"]
        worker_stats: dict[int, WorkerStat] = self.download_stats["worker_stats"]
        for worker_id in range(max_workers):
            worker_stat = worker_stats[worker_id]
            global_stats["total_requests"] += worker_stat["requests"]
            global_stats["total_failures"] += worker_stat["failures"]
            global_stats["total_successes"] += worker_stat["successes"]

        total_successes = global_stats["total_successes"]
        success_rate: float = total_successes / len(pmcids) if len(pmcids) > 0 else 0.0
        self.download_stats["success_rate"] = success_rate

        self.logger.info(
            f"Parallel batch download completed: "
            f"{progress_info.successful_downloads} successful, "
            f"{progress_info.failed_downloads} failed, "
            f"avg speed: {self.download_stats['avg_speed']:.2f} items/s"
        )

        # Clean up thread-local sessions
        if hasattr(thread_local, "session") and thread_local.session is not None:
            with suppress(Exception):
                thread_local.session.close()

        return results

    def _update_worker_stats(
        self, lock: Lock, worker_id: int, worker_time: float, result: Path | None, is_success: bool
    ) -> None:
        """Update worker statistics in a thread-safe manner.

        Parameters
        ----------
        lock : Lock
            Thread lock for synchronization
        worker_id : int
            Worker ID
        worker_time : float
            Time spent in worker
        result : Path or None
            Download result
        is_success : bool
            Whether this was a success
        """
        with lock:
            self.download_stats["worker_stats"][worker_id]["requests"] += 1
            self.download_stats["worker_stats"][worker_id]["time_spent"] += worker_time
            if is_success:
                if result:
                    self.download_stats["worker_stats"][worker_id]["successes"] += 1
                else:
                    self.download_stats["worker_stats"][worker_id]["failures"] += 1
            else:
                self.download_stats["worker_stats"][worker_id]["failures"] += 1
