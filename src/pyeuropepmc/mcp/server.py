"""
MCP server for pyeuropepmc — unified literature search, citation graph traversal,
clinical trials, full-text indexing, figure extraction, bibliography tooling, and
optional LLM-powered analysis.

Built on the official Model Context Protocol Python SDK (``mcp``), so it gets
spec-compliant error semantics, concurrent async tool execution, and a choice of
transports — this single server works equally well wired into Claude Desktop over
stdio, or exposed to remote/non-Claude agents over streamable HTTP or SSE.

Usage:
    pyeuropepmc-mcp                              # stdio transport (default)
    pyeuropepmc-mcp --transport streamable-http  # network transport for remote agents
    python -m pyeuropepmc.mcp.server --help

Environment variables (fallbacks for the CLI flags below):
    PYEUROPEPMC_MCP_TRANSPORT   stdio | sse | streamable-http (default: stdio)
    PYEUROPEPMC_MCP_HOST        bind host for sse/streamable-http (default: 127.0.0.1)
    PYEUROPEPMC_MCP_PORT        bind port for sse/streamable-http (default: 8000)
    PYEUROPEPMC_MCP_LOG_LEVEL   DEBUG | INFO | WARNING | ERROR (default: INFO)
    PYEUROPEPMC_MCP_AUTH_TOKEN  bearer token(s) the HTTP transports require, comma separated
    PYEUROPEPMC_MCP_AUTH_TOKEN_FILE  file with one token per line (same as --auth-token-file)
    PYEUROPEPMC_MCP_DOWNLOAD_DIR  where download_papers_pdf saves PDFs
                                (default: ~/Downloads/pyeuropepmc)
    PYEUROPEPMC_MCP_IDLE_TIMEOUT  seconds without a request after which the stdio
                                  server exits (default: 0, off)

Resources (templates; a client attaches them without a tool call):
        epmc://paper/{pmcid}             — Markdown full text, same limits as get_paper_fulltext
        epmc://paper/{pmcid}/references  — Parsed reference list as JSON
        epmc://paper/{pmcid}/outline     — Section titles, block counts and sizes as JSON

Prompts (workflows that name this server's own tools):
        literature_review(topic, years, max_papers)   critical_appraisal(pmcid)
        citation_trace(pmid, direction)

Tools:
    Core:
        unified_search       — Search across PubMed, arXiv, Semantic Scholar, OpenAlex,
                                ClinicalTrials.gov (auto-deduped)
        search_papers        — [Legacy] single-source Europe PMC search
        count_papers         — Hit count for a query (with the same filters)
        analyze_search       — Years, citations, journals, authors, types, countries, open access,
                                funders of a search, each labelled exact or sample
        get_paper_details    — Paper metadata by ID (via Europe PMC)
        search_authors       — Author search (via Europe PMC)

    Citation:
        get_paper_citations  — Forward citations (cited-by)
        get_paper_references — Reference list (backward citations)
        citation_snowball    — Recursive citation graph walking (forward/backward/both)
        analyze_citations    — LLM-powered citation context analysis
        compare_citations    — LLM-powered paper comparison
        summarize_citations  — LLM-powered citation summary

    Clinical trials:
        clinical_trial_search — Search ClinicalTrials.gov by condition, intervention, or keyword

    Full-text & figures:
        fulltext_index_query  — Search local SQLite FTS5 full-text index
        get_paper_fulltext    — Structured full text of an open-access paper
        paper_figures         — Figures, tables and supplementary files of a PMC article
        epmc_status           — Is Europe PMC up? Probes the endpoints this server uses
        cache_status          — Entries, hits and misses of the server's caches (counts only)
        clear_cache           — Empty one of the in-memory caches
        validate_query        — Check a Europe PMC query for the mistakes it silently accepts
        build_query           — Build a query from structured input
        translate_query       — Rewrite a query for PubMed and other databases
        evaluate_query        — Recall of a query against papers you already know
        export_papers         — BibTeX, RIS, CSL-JSON, CSV, JSON or Markdown for a query/ids
        get_papers_batch      — Metadata of many papers (PMIDs, PMCIDs, DOIs) in one call
        get_papers_fulltext_batch — Full text of several open-access papers within a budget
        find_open_access      — Free copies of a paper via Unpaywall (needs UNPAYWALL_EMAIL)
        download_papers_pdf   — Save PDFs on the server's disk (PYEUROPEPMC_MCP_DOWNLOAD_DIR)
        get_paper_annotations — Text-mined genes, chemicals, diseases, ... of a paper
        find_papers_by_entity — Papers in which an entity (gene, chemical, ...) is mentioned
        get_paper_data_links  — Datasets, accessions and database records linked to a paper
        get_paper_lab_links   — Links to a paper from third-party providers (BioStudies, ...)
        enrich_paper          — Impact, funding, affiliations, open access, retractions of a paper
        pico_decompose        — Question to PICO/PICOS/PICOT/SPIDER elements and a checked query
        tag_paper_sentences   — A paper's body sentences by rhetorical role (method, result, ...)
        mesh_expand           — MeSH headings, tree numbers and entry terms for search terms

    Screening & review:
        paper_screening       — PRISMA-compliant automated screening
        literature_review     — LLM-generated literature reviews
        research_question_analysis — Expand & analyze research questions (LLM)
        preprint_analysis     — Preprint quality assessment (LLM)
        knowledge_graph       — Build knowledge graphs (LLM)

    Bibliography:
        bib_parse_string  ref_resolve_doi   ref_resolve_pmid
        bib_validate      bib_to_ris        bib_to_csl
        bib_merge
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from collections.abc import Awaitable, Callable, Iterator
import contextlib
import datetime
from functools import partial, wraps
from importlib.metadata import PackageNotFoundError, version as _pkg_version
from importlib.util import find_spec
import json
import logging
import math
import os
from pathlib import Path
import re
import sys
import threading
import time
from typing import Annotated, Any, Generic, Literal, TypeVar, cast

import anyio
from mcp.types import ToolAnnotations
from pydantic import Field
import requests

from pyeuropepmc import SearchClient, __version__ as _package_version
from pyeuropepmc.cache.cache import CacheConfig
from pyeuropepmc.core import network
from pyeuropepmc.core.error_codes import ErrorCodes
from pyeuropepmc.core.exceptions import (
    EuropePMCError,
    FullTextError,
    ParsingError,
    UnpaywallError,
)
from pyeuropepmc.features.fulltext.utils.flat_blocks import escape_markdown
from pyeuropepmc.features.literature.annotations import AnnotationsClient
from pyeuropepmc.features.literature.article import ArticleClient
from pyeuropepmc.mcp import (
    _analytics as an,
    _annotations as ann,
    _auth as au,
    _batch as bm,
    _enrich as en,
    _export as ex,
    _fulltext as ft,
    _idle as idle,
    _links as lk,
    _mesh as mm,
    _openaccess as oa,
    _pdf as pdf,
    _pico as pc,
    _prompts as pr,
    _query as qm,
    _rhetoric as rh,
    _status as st,
)

# The pyeuropepmc modules below import without any extra: each one loads its
# optional libraries lazily. A flag that only records whether the module
# imported is therefore True in a bare install, and it is no evidence that a
# tool will work. Flags for tools that need an extra check that extra itself.

# Part of the core install
try:
    from pyeuropepmc.features.search import UnifiedSearch

    UNIFIED_AVAILABLE = True
except ImportError:
    UNIFIED_AVAILABLE = False

try:
    from pyeuropepmc.features.citations.walker import CitationWalker, SnowballingStrategy

    CITATION_WALKER_AVAILABLE = True
except ImportError:
    CITATION_WALKER_AVAILABLE = False

try:
    from pyeuropepmc.features.search import ClinicalTrialsClient

    CLINICAL_TRIALS_AVAILABLE = True
except ImportError:
    CLINICAL_TRIALS_AVAILABLE = False

try:
    from pyeuropepmc.features.fulltext import index as fulltext_index
    from pyeuropepmc.features.fulltext.index import FullTextIndex

    FTS_AVAILABLE = True
except ImportError:
    FTS_AVAILABLE = False

try:
    from pyeuropepmc import FullTextClient
    from pyeuropepmc.features.fulltext.fulltext_parser import FullTextXMLParser
    from pyeuropepmc.features.fulltext.pdf_result import normalize_license

    FULLTEXT_AVAILABLE = True
except ImportError:
    FULLTEXT_AVAILABLE = False

try:
    from pyeuropepmc.features.fulltext.figures import FigureExtractor

    FIGURE_EXTRACTOR_AVAILABLE = True
except ImportError:
    FIGURE_EXTRACTOR_AVAILABLE = False

# analyze_search computes most of its metrics with pandas and numpy (the `analytics` extra); the
# counted ones (by_year, open_access, citation thresholds) need neither.
ANALYTICS_AVAILABLE = find_spec("pandas") is not None and find_spec("numpy") is not None

# LLM tools: need the `agentic` extra. Without LangChain the client imports,
# disables itself and the tools returned empty analyses instead of an error.
try:
    from pyeuropepmc.agentic.agents import SmartCitationAnalysis
    from pyeuropepmc.agentic.llm_client import LANGCHAIN_AVAILABLE, create_llm_client

    LLM_AVAILABLE = LANGCHAIN_AVAILABLE
except ImportError:
    LLM_AVAILABLE = False

# Bibliography tools: the bib_* tools parse BibTeX and need the `bibliography`
# extra (bibtexparser); the ref_* tools resolve identifiers over HTTP and need
# nothing beyond the core install.
try:
    from pyeuropepmc.features.bibliography import (
        BIBTEXPARSER_AVAILABLE,
        BibtexManager,
        CitationConverter,
        ReferenceResolver,
    )

    BIBLIOGRAPHY_AVAILABLE = True
except ImportError:
    BIBLIOGRAPHY_AVAILABLE = False
    BIBTEXPARSER_AVAILABLE = False


logger = logging.getLogger("pyeuropepmc.mcp")
logger.addHandler(logging.NullHandler())

# MCP Python SDK 2.x renamed FastMCP to MCPServer and moved it (and ToolError) to
# ``mcp.server.mcpserver``; 1.x has ``mcp.server.fastmcp``. Both are supported: only the
# imports, the way the version is set and the way the HTTP transports are configured differ.
try:
    from mcp import MCPError
    from mcp.server.mcpserver import Context, MCPServer
    from mcp.server.mcpserver.exceptions import ResourceError, ToolError
    from mcp.types import INVALID_PARAMS

    _MCP_SDK_2 = True
except ImportError:  # pragma: no cover - exercised by the "mcp 1.x" CI job
    from mcp.server.fastmcp import (  # type: ignore[no-redef,attr-defined]
        Context,
        FastMCP as MCPServer,
    )
    from mcp.server.fastmcp.exceptions import (  # type: ignore[no-redef]
        ResourceError,
        ToolError,
    )

    _MCP_SDK_2 = False


def _server_version() -> str:
    try:
        return _pkg_version("pyeuropepmc")
    except PackageNotFoundError:
        return "0.0.0+unknown"


_INSTRUCTIONS = (
    "Tools for searching and analysing biomedical/scientific literature via "
    "Europe PMC and related sources (PubMed, arXiv, Semantic Scholar, OpenAlex, "
    "ClinicalTrials.gov). Start with `unified_search` for broad multi-source "
    "discovery, `get_paper_details` to resolve a single PMID/PMCID/DOI, and "
    "`citation_snowball` to walk a citation graph. Tools whose descriptions say "
    "'requires an LLM provider' need an LLM API key configured in the server's "
    "environment (see pyeuropepmc.agentic.llm_client) and will return a clear "
    "error otherwise. Availability of some tools depends on optional extras "
    "(`pip install pyeuropepmc[all]`) — an unavailable tool reports exactly what "
    "to install."
)

if _MCP_SDK_2:
    mcp = MCPServer("pyeuropepmc-mcp", instructions=_INSTRUCTIONS, version=_server_version())
else:  # pragma: no cover - exercised by the "mcp 1.x" CI job
    mcp = MCPServer("pyeuropepmc-mcp", instructions=_INSTRUCTIONS)
    mcp._mcp_server.version = _server_version()  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# Thread-safe lazy singletons
# ---------------------------------------------------------------------------
#
# Reused across calls instead of being rebuilt per request: this preserves
# each client's own rate limiting / caching / connection reuse (a *fresh*
# CitationWalker or SmartCitationAnalysis on every call defeats their
# internal throttling and analysis caches), and avoids paying construction
# cost on the hot path. Construction is guarded by a lock (double-checked)
# so concurrent tool calls under the HTTP/SSE transports can't race to build
# two instances.

_T = TypeVar("_T")


class _Lazy(Generic[_T]):
    """A thread-safe, lazily-constructed, resettable singleton."""

    def __init__(self, factory: Any) -> None:
        self._factory = factory
        self._value: _T | None = None
        self._lock = threading.Lock()

    def get(self) -> _T:
        if self._value is None:
            with self._lock:
                if self._value is None:
                    self._value = self._factory()
        return self._value

    def reset(self) -> None:
        with self._lock:
            self._value = None

    def peek(self) -> _T | None:
        """The value if it has been built; never builds it (a status report must not create
        a client, and with it a cache, just to say that there is none)."""
        return self._value

    def set(self, value: _T) -> None:
        """Inject a pre-built value (tests: bypass the factory with a mock)."""
        with self._lock:
            self._value = value


_client_cache: _Lazy[SearchClient] = _Lazy(
    lambda: SearchClient(cache_config=CacheConfig(enabled=True))
)
_article_client_cache: _Lazy[ArticleClient] = _Lazy(
    lambda: ArticleClient(cache_config=CacheConfig(enabled=True))
)
_fulltext_client_cache: _Lazy[Any] = _Lazy(
    lambda: FullTextClient() if FULLTEXT_AVAILABLE else None
)
_fulltext_xml_cache = ft.XmlCache()
_status_cache = st.StatusCache()
_status_lock = threading.Lock()


def _make_unpaywall_client() -> Any:
    """An Unpaywall client with the contact e-mail from the environment.

    Unpaywall's terms ask every caller for an e-mail address, so there is deliberately no
    default: without one the tool says which variable to set. ``UNPAYWALL_EMAIL`` and
    ``CROSSREF_EMAIL`` are the names the rest of the library already reads.
    """
    from pyeuropepmc.features.enrich.sources.unpaywall_client import UnpaywallClient

    email = (os.environ.get("UNPAYWALL_EMAIL") or os.environ.get("CROSSREF_EMAIL") or "").strip()
    if not email:
        raise ToolError(
            "find_open_access needs a contact e-mail address for Unpaywall: set the "
            "UNPAYWALL_EMAIL environment variable of the MCP server (Unpaywall's terms ask "
            "for one; it is sent with each request)."
        )
    try:
        return UnpaywallClient(email)
    except UnpaywallError as exc:
        raise ToolError(f"UNPAYWALL_EMAIL is not usable: {exc}") from exc


_unpaywall_client_cache: _Lazy[Any] = _Lazy(_make_unpaywall_client)


def _make_enricher(ror: bool = False) -> Any:
    """A ``PaperEnricher`` for read-only use, configured from the server's environment.

    Sources that need no credentials are on; Unpaywall only with ``UNPAYWALL_EMAIL`` (or
    ``CROSSREF_EMAIL``). ROR is on only when asked for (``ror_details``): it adds one
    request per institution (city, country code, website and coordinates) and, because the
    OpenAlex client follows the same setting, one more per institution inside OpenAlex's own
    call. A source whose client cannot start (for example ``semanticscholar`` is not
    installed) is left out by the enricher and reported by the tool.
    """
    from pyeuropepmc.features.enrich import EnrichmentConfig, PaperEnricher

    def env(name: str) -> str | None:
        return (os.environ.get(name) or "").strip() or None

    unpaywall_email = env("UNPAYWALL_EMAIL") or env("CROSSREF_EMAIL")
    config = EnrichmentConfig(
        enable_europepmc=True,
        enable_crossref=True,
        enable_openalex=True,
        enable_semantic_scholar=True,
        enable_icite=True,
        enable_unpaywall=bool(unpaywall_email),
        enable_ror=ror,
        unpaywall_email=unpaywall_email,
        crossref_email=env("CROSSREF_EMAIL"),
        openalex_email=env("OPENALEX_EMAIL"),
        semantic_scholar_api_key=env("SEMANTIC_SCHOLAR_API_KEY"),
        rate_limit_delay=0.3,
    )
    return PaperEnricher(config)


_enricher_cache: _Lazy[Any] = _Lazy(_make_enricher)
_enricher_ror_cache: _Lazy[Any] = _Lazy(lambda: _make_enricher(ror=True))
_annotations_client_cache: _Lazy[AnnotationsClient] = _Lazy(
    lambda: AnnotationsClient(cache_config=CacheConfig(enabled=True))
)
_unified_cache: _Lazy[Any] = _Lazy(lambda: UnifiedSearch() if UNIFIED_AVAILABLE else None)
_citation_walker_cache: _Lazy[Any] = _Lazy(
    lambda: CitationWalker() if CITATION_WALKER_AVAILABLE else None
)
_clinical_trials_cache: _Lazy[Any] = _Lazy(
    lambda: ClinicalTrialsClient() if CLINICAL_TRIALS_AVAILABLE else None
)
_figure_extractor_cache: _Lazy[Any] = _Lazy(
    lambda: FigureExtractor() if FIGURE_EXTRACTOR_AVAILABLE else None
)
_llm_agent_cache: _Lazy[Any] = _Lazy(
    lambda: SmartCitationAnalysis(
        llm_client=create_llm_client(),
        literature_client=_get_client(),  # type: ignore[arg-type]
    )
)
_bib_manager_cache: _Lazy[Any] = _Lazy(lambda: BibtexManager() if BIBLIOGRAPHY_AVAILABLE else None)
_bib_converter_cache: _Lazy[Any] = _Lazy(
    lambda: CitationConverter() if BIBLIOGRAPHY_AVAILABLE else None
)
_bib_resolver_cache: _Lazy[Any] = _Lazy(
    lambda: ReferenceResolver() if BIBLIOGRAPHY_AVAILABLE else None
)


def _get_client() -> SearchClient:
    """Get (or create) the process-wide cached SearchClient instance."""
    return _client_cache.get()


def _get_unified() -> Any | None:
    """Get (or create) the process-wide cached UnifiedSearch instance."""
    return _unified_cache.get() if UNIFIED_AVAILABLE else None


def _get_article_client() -> ArticleClient:
    """Get (or create) the process-wide cached ArticleClient instance."""
    return _article_client_cache.get()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _to_serializable(obj: Any) -> Any:
    """Recursively convert non-serialisable objects to dicts/lists/strings."""
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if hasattr(obj, "dict"):
        return obj.dict()
    if hasattr(obj, "to_dict"):
        return obj.to_dict()
    if hasattr(obj, "__dataclass_fields__"):
        return {k: _to_serializable(v) for k, v in vars(obj).items()}
    if isinstance(obj, dict):
        return {k: _to_serializable(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_to_serializable(i) for i in obj]
    return obj


def _as_dict(obj: Any) -> dict[str, Any]:
    """``_to_serializable``, narrowed for call sites that are always dict-shaped
    (LLM agent results, single-record lookups) — keeps the tool signatures honest
    about their declared ``dict[str, Any]`` return type."""
    return cast(dict[str, Any], _to_serializable(obj))


_R = TypeVar("_R")


async def _run_blocking(fn: Callable[..., _R], *args: Any, **kwargs: Any) -> _R:
    """Run a blocking (network/disk) call in a worker thread.

    Every underlying client in this package (SearchClient, CitationWalker, ...)
    does synchronous I/O via ``requests``. Calling it directly from a tool
    coroutine would block the event loop for the duration of the request,
    stalling every other in-flight tool call. Offloading to a thread lets the
    server serve multiple agents/tool calls concurrently.
    """
    return await anyio.to_thread.run_sync(partial(fn, *args, **kwargs))


def _require_available(flag: bool, feature: str, extra: str | None = None) -> None:
    if flag:
        return
    if extra is None:
        # No extra would help: the module is part of the core install.
        raise ToolError(
            f"{feature} not available: it is part of the core install but failed to "
            "import. Reinstall pyeuropepmc."
        )
    raise ToolError(f"{feature} not available. Install with: pip install pyeuropepmc[{extra}]")


def _dedup_report(report: Any) -> dict[str, Any]:
    return {
        "total_input": report.total_input,
        "total_output": report.total_output,
        "duplicates_removed": report.duplicates_removed,
    }


def _paper_summary_from_raw(raw: dict[str, Any]) -> dict[str, Any]:
    """Build the minimal paper dict shared by LLM tools from a raw Europe PMC record."""
    return {
        "pmid": raw.get("pmid", ""),
        "pmcid": raw.get("pmcid", ""),
        "doi": raw.get("doi", ""),
        "title": raw.get("title", ""),
        "authors": [{"name": a.get("author", "")} for a in raw.get("authorInfo", [])],
        "publication_year": raw.get("firstPublicationYear", ""),
        "journal": raw.get("journalTitle", ""),
        "abstract": raw.get("abstract", ""),
    }


async def _fetch_paper_summary(pmid: str, client: SearchClient) -> dict[str, Any] | None:
    """Fetch a minimal paper dict for LLM tools, or None if not found."""
    results = await _run_blocking(client.search_all, f"ext_id:{pmid}", page_size=1, max_results=1)
    if not results:
        return None
    return _paper_summary_from_raw(results[0])


_PMID_RE = re.compile(r"^\d{1,9}$")
_PMCID_RE = re.compile(r"^PMC\d+$", re.IGNORECASE)
_DATE_RE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")
_SOURCE_RE = re.compile(r"^[A-Za-z]{2,5}$")


_PMC_ID_RE = re.compile(r"^(?:PMC)?(\d{1,10})$", re.IGNORECASE)


def _fulltext_query(pmcid: str, pmid: str, doi: str) -> str:
    """Europe PMC query that finds the one record behind a PMCID, PMID or DOI."""
    if pmcid:
        match = _PMC_ID_RE.match(pmcid.strip())
        if not match:
            raise ToolError(f"pmcid must look like PMC1234567, got {pmcid!r}")
        return f"PMCID:PMC{match.group(1)}"
    if pmid:
        if not pmid.strip().isdigit():
            raise ToolError(f"pmid must be digits only, got {pmid!r}")
        return f"EXT_ID:{pmid.strip()} AND SRC:MED"
    if doi:
        return f'DOI:"{doi.strip()}"'
    raise ToolError("One of pmcid, pmid, or doi is required")


async def _locate_fulltext(
    pmcid: str = "", pmid: str = "", doi: str = ""
) -> tuple[str, dict[str, Any]]:
    """Resolve any identifier to ``(PMCID, search record)`` and check the full text exists.

    Europe PMC answers a full-text request for an article outside its open-access set
    with HTTP 500 after several retries (about 20 s), which reads like an outage. The
    search record already says whether the XML is served (``isOpenAccess``), so ask
    that first and fail fast with a message that names the real reason.
    """
    query = _fulltext_query(pmcid, pmid, doi)
    results = await _run_blocking(
        _get_client().search_all, query, page_size=1, max_results=1, resultType="lite"
    )
    if not results:
        raise ToolError(f"No Europe PMC record found for {pmcid or pmid or doi!r}")
    record = _as_dict(results[0])
    resolved = str(record.get("pmcid") or "")
    if not resolved:
        raise ToolError(
            f"{pmcid or pmid or doi!r} has no PMCID: the article is not in PubMed Central, "
            "so Europe PMC has no full text for it"
        )
    if record.get("isOpenAccess") != "Y":
        raise ToolError(
            f"{resolved} is not Open Access: Europe PMC serves full-text XML only for "
            "open-access articles"
        )
    return resolved, record


async def _annotation_article_id(pmcid: str, pmid: str, doi: str) -> str:
    """The ``SRC:ID`` form the Annotations API wants; a bare PMCID is answered with HTTP 400."""
    if pmcid:
        match = _PMC_ID_RE.match(pmcid.strip())
        if not match:
            raise ToolError(f"pmcid must look like PMC1234567, got {pmcid!r}")
        return f"PMC:PMC{match.group(1)}"
    if pmid:
        if not pmid.strip().isdigit():
            raise ToolError(f"pmid must be digits only, got {pmid!r}")
        return f"MED:{pmid.strip()}"
    if doi:
        results = await _run_blocking(
            _get_client().search_all,
            f'DOI:"{doi.strip()}"',
            page_size=1,
            max_results=1,
            resultType="lite",
        )
        if not results:
            raise ToolError(f"No Europe PMC record found for DOI {doi!r}")
        record = _as_dict(results[0])
        ext_id = str(record.get("id") or "").strip()
        if not ext_id:
            raise ToolError(f"The Europe PMC record for DOI {doi!r} has no id")
        return f"{record.get('source') or 'MED'}:{ext_id}"
    raise ToolError("One of pmcid, pmid, or doi is required")


def _fulltext_error(exc: FullTextError, pmcid: str) -> ToolError:
    code = exc.error_code
    status = exc.context.get("status_code") if isinstance(exc.context, dict) else None
    if code == ErrorCodes.FULL003:
        return ToolError(f"Europe PMC has no full-text XML for {pmcid}")
    if code == ErrorCodes.FULL008:
        return ToolError(f"Access to the full text of {pmcid} is restricted")
    if code == ErrorCodes.FULL005 and isinstance(status, int) and status >= 500:
        return ToolError(
            f"Europe PMC could not serve the full text of {pmcid} (HTTP {status}). "
            "It is marked open access, so this is likely temporary; retry later."
        )
    return ToolError(str(exc))


async def _fulltext_xml(pmcid: str) -> str:
    """The article's full-text XML, fetched once and kept for the next tool call."""
    cached = _fulltext_xml_cache.get(pmcid)
    if cached is not None:
        return cached
    _require_available(FULLTEXT_AVAILABLE, "FullTextClient")
    client = _fulltext_client_cache.get()
    try:
        xml: str = await _run_blocking(client.get_fulltext_content, pmcid, "xml")
    except FullTextError as exc:
        raise _fulltext_error(exc, pmcid) from exc
    if not xml:
        raise ToolError(f"Europe PMC returned an empty full text for {pmcid}")
    _fulltext_xml_cache.set(pmcid, xml)
    return xml


def _with_filters(
    query: str,
    *,
    date_from: str = "",
    date_to: str = "",
    open_access: bool = False,
    has_fulltext: bool = False,
    source: str = "",
) -> str:
    """AND Europe PMC field filters onto ``query``; with no filter it is returned unchanged.

    The clauses come from ``_query.filter_clauses``, the one place that writes them, so a
    filter means the same here, in ``build_query`` and in anything built on the query builder.
    """
    try:
        return qm.apply_filters(
            query,
            date_from=date_from,
            date_to=date_to,
            open_access=open_access,
            has_fulltext=has_fulltext,
            source=source,
        )
    except qm.QueryProblem as exc:
        raise ToolError(str(exc)) from exc


# Europe PMC sorts by "<FIELD> <asc|desc>". A bare field name such as "cited" is not a
# syntax error it can report: the API answers HTTP 503, the retry layer spends its whole
# budget on it and the caller finally sees a network error. So the value is normalised and
# validated here, before any request is made.
_SORT_ALIASES = {
    "relevance": "",
    "cited": "CITED desc",
    "citations": "CITED desc",
    "date": "P_PDATE_D desc",
    "newest": "P_PDATE_D desc",
    "oldest": "P_PDATE_D asc",
}
_SORT_RE = re.compile(r"^[A-Z][A-Z0-9_]* (?:asc|desc)$")


def _normalise_sort(sort: str) -> str:
    """Return a sort order Europe PMC accepts, or raise ``ToolError`` naming the valid forms.

    An empty string means relevance, Europe PMC's default, and is passed through so the
    parameter is simply omitted from the request.
    """
    value = sort.strip()
    if not value:
        return ""
    alias = _SORT_ALIASES.get(value.lower())
    if alias is not None:
        return alias
    parts = value.split()
    if len(parts) == 2:
        candidate = f"{parts[0].upper()} {parts[1].lower()}"
        if _SORT_RE.match(candidate):
            return candidate
    raise ToolError(
        f"Invalid sort {sort!r}. Europe PMC needs a field and a direction, for example "
        f"'CITED desc' or 'P_PDATE_D asc'. Shorthands: "
        f"{', '.join(sorted(_SORT_ALIASES))}."
    )


def _s2_identifier(identifier: str) -> str:
    """Prefix a bare PMID/PMCID/DOI the way Semantic Scholar expects.

    S2 only recognises an external ID when it carries its type (``PMID:123``); a bare
    ``123`` is treated as a paper ID and resolves to nothing. Anything already prefixed,
    and S2's own 40-hex paper IDs, pass through untouched.
    """
    ident = identifier.strip()
    if _PMID_RE.match(ident):
        return f"PMID:{ident}"
    if _PMCID_RE.match(ident):
        return f"PMCID:{ident.upper()}"
    if ident.startswith("10."):
        return f"DOI:{ident}"
    return ident


def _ro(title: str, *, local: bool = False, idempotent: bool = True) -> ToolAnnotations:
    """Annotations for a read-only tool (never mutates anything the client owns)."""
    return ToolAnnotations(
        title=title,
        readOnlyHint=True,
        openWorldHint=not local,
        idempotentHint=idempotent,
    )


# ---------------------------------------------------------------------------
# Core search tools
# ---------------------------------------------------------------------------


@mcp.tool(annotations=_ro("Unified literature search"))
async def unified_search(
    query: Annotated[str, Field(description="Search query")],
    sources: Annotated[
        list[str] | None,
        Field(
            description="Sources to query, e.g. ['europepmc', 'arxiv', 'semantic_scholar', "
            "'openalex', 'clinicaltrials']. Defaults to the server's configured source set."
        ),
    ] = None,
    limit: Annotated[int, Field(description="Max results per source", ge=1, le=200)] = 25,
    diagnostics: Annotated[
        bool,
        Field(
            description="Also return `sources`: for each queried source whether it answered "
            "(`ok`), found nothing (`empty`), failed (`error`), was rate limited "
            "(`rate_limited`) or could not be created (`unavailable`), with its record count, "
            "seconds, the query sent and the error; and on every record `matched_sources`, "
            "the sources that returned that paper, and `provenance`, the identifier each "
            "of them gave it"
        ),
    ] = False,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Search across multiple literature sources (PubMed, arXiv, Semantic Scholar, OpenAlex,
    ClinicalTrials.gov) in parallel, with automatic cross-source deduplication. A source that
    fails does not fail the call; set `diagnostics` to see which one did and why, and to tell
    an empty source from an unavailable one."""
    _require_available(UNIFIED_AVAILABLE, "UnifiedSearch")
    unified = _get_unified()
    if unified is None:
        raise ToolError("UnifiedSearch is not available: its client could not be created.")

    if ctx:
        await ctx.info(f"Searching {sources or 'default sources'} for {query!r}")
    extra: dict[str, Any] = {"diagnostics": True} if diagnostics else {}
    results, report = await _run_blocking(
        unified.search, query, sources=sources, limit=limit, **extra
    )
    if ctx:
        await ctx.info(
            f"{report.total_output} results after removing {report.duplicates_removed} duplicates"
        )
    response: dict[str, Any] = {
        "results": [_to_serializable(r) for r in results],
        "dedup": _dedup_report(report),
    }
    if diagnostics:
        response["sources"] = _to_serializable(report.metadata.get("source_status", {}))
    return response


@mcp.tool(
    annotations=ToolAnnotations(
        title="[Legacy] Search Europe PMC",
        readOnlyHint=True,
        openWorldHint=True,
        idempotentHint=True,
    )
)
async def search_papers(
    query: Annotated[str, Field(description="Search query")],
    limit: Annotated[int, Field(description="Number of results", ge=1, le=1000)] = 25,
    sort: Annotated[
        str,
        Field(
            description="Sort order as '<FIELD> asc|desc', e.g. 'CITED desc' or "
            "'P_PDATE_D desc'; shorthands 'cited', 'date', 'newest', 'oldest' are "
            "accepted. Default: relevance."
        ),
    ] = "",
    result_type: Annotated[str, Field(description="Europe PMC result type")] = "core",
    date_from: Annotated[
        str, Field(description="First publication date, from (YYYY, YYYY-MM or YYYY-MM-DD)")
    ] = "",
    date_to: Annotated[
        str, Field(description="First publication date, to (YYYY, YYYY-MM or YYYY-MM-DD)")
    ] = "",
    open_access: Annotated[bool, Field(description="Only open-access articles")] = False,
    has_fulltext: Annotated[bool, Field(description="Only articles with full text")] = False,
    source: Annotated[
        str, Field(description="Restrict to one source, e.g. MED, PMC or PPR (preprints)")
    ] = "",
    synonym: Annotated[bool, Field(description="Expand the query with MeSH synonyms")] = False,
) -> list[dict[str, Any]]:
    """Search Europe PMC for papers (single source — prefer `unified_search` for
    multi-source coverage). At most ``limit`` records are fetched; optional filters
    narrow the query by date, open access, full text availability and source."""
    client = _get_client()
    full_query = _with_filters(
        query,
        date_from=date_from,
        date_to=date_to,
        open_access=open_access,
        has_fulltext=has_fulltext,
        source=source,
    )
    sort_order = _normalise_sort(sort)
    kwargs: dict[str, Any] = {"page_size": limit, "max_results": limit, "resultType": result_type}
    if sort_order:
        kwargs["sort"] = sort_order
    if synonym:
        kwargs["synonym"] = True
    results = await _run_blocking(client.search_all, full_query, **kwargs)
    return [_to_serializable(r) for r in results]


@mcp.tool(annotations=_ro("Count papers"))
async def count_papers(
    query: Annotated[str, Field(description="Search query")],
    date_from: Annotated[
        str, Field(description="First publication date, from (YYYY, YYYY-MM or YYYY-MM-DD)")
    ] = "",
    date_to: Annotated[
        str, Field(description="First publication date, to (YYYY, YYYY-MM or YYYY-MM-DD)")
    ] = "",
    open_access: Annotated[bool, Field(description="Only open-access articles")] = False,
    has_fulltext: Annotated[bool, Field(description="Only articles with full text")] = False,
    source: Annotated[
        str, Field(description="Restrict to one source, e.g. MED, PMC or PPR (preprints)")
    ] = "",
    synonym: Annotated[bool, Field(description="Expand the query with MeSH synonyms")] = False,
) -> dict[str, Any]:
    """Number of Europe PMC records matching a query, without fetching them. Use it to
    size a search before choosing ``limit`` for `search_papers`."""
    client = _get_client()
    full_query = _with_filters(
        query,
        date_from=date_from,
        date_to=date_to,
        open_access=open_access,
        has_fulltext=has_fulltext,
        source=source,
    )
    try:
        extra: dict[str, Any] = {"synonym": True} if synonym else {}
        count = await _run_blocking(client.get_hit_count, full_query, **extra)
    except EuropePMCError as exc:
        raise ToolError(str(exc)) from exc
    return {"query": full_query, "hit_count": count}


@mcp.tool(annotations=_ro("Get paper details"))
async def get_paper_details(
    pmid: Annotated[str, Field(description="PubMed ID")] = "",
    pmcid: Annotated[str, Field(description="PMCID")] = "",
    doi: Annotated[str, Field(description="DOI")] = "",
) -> dict[str, Any]:
    """Get detailed paper information by PMID, PMCID, or DOI (Europe PMC)."""
    # The ID goes into a Europe PMC query, so it must not carry query syntax of its own.
    if pmid:
        if not pmid.strip().isdigit():
            raise ToolError(f"pmid must be digits only, got {pmid!r}")
        query = f"ext_id:{pmid.strip()}"
    elif pmcid:
        match = _PMC_ID_RE.match(pmcid.strip())
        if not match:
            raise ToolError(f"pmcid must look like PMC1234567, got {pmcid!r}")
        query = f"ext_id:PMC{match.group(1)}"
    elif doi:
        if re.search(r'[\s"]', doi):
            raise ToolError(f"doi must not contain spaces or quotes, got {doi!r}")
        query = f"doi:{doi}"
    else:
        raise ToolError("At least one ID (pmid, pmcid, doi) is required")

    client = _get_client()
    results = await _run_blocking(client.search_all, query, page_size=1, max_results=1)
    if not results:
        raise ToolError("No results found")
    return _as_dict(results[0])


@mcp.tool(annotations=_ro("Search authors"))
async def search_authors(
    query: Annotated[str, Field(description="Author name or affiliation")],
    limit: Annotated[int, Field(description="Number of results", ge=1, le=1000)] = 25,
) -> list[dict[str, Any]]:
    """Search for authors in Europe PMC."""
    client = _get_client()
    results = await _run_blocking(
        client.search_all, f'AUTH:"{query}"', page_size=limit, max_results=limit
    )
    return [_to_serializable(r) for r in results]


# ---------------------------------------------------------------------------
# Citation tools
# ---------------------------------------------------------------------------


@mcp.tool(annotations=_ro("Get paper citations"))
async def get_paper_citations(
    pmid: Annotated[str, Field(description="Article ID, usually a PubMed ID")],
    limit: Annotated[int, Field(description="Max citing papers to return", ge=1, le=1000)] = 100,
    source: Annotated[
        str, Field(description="Europe PMC source code of the ID: MED (PMID), PMC or PPR")
    ] = "MED",
) -> list[dict[str, Any]]:
    """Get papers that cite a given paper (Europe PMC)."""
    if not _SOURCE_RE.match(source):
        raise ToolError(f"source must be a short code such as MED, PMC or PPR, got {source!r}")
    client = _get_article_client()
    # The citations endpoint works for every source. A ``CITES:`` search only matches MED
    # records, and ``CITED:`` filters on the citation count, so it matches nothing here.
    try:
        response = await _run_blocking(
            client.get_citations, source.upper(), pmid, page=1, page_size=limit
        )
    except EuropePMCError as exc:
        raise ToolError(str(exc)) from exc
    citations = (response.get("citationList") or {}).get("citation") or []
    return [_to_serializable(c) for c in citations]


@mcp.tool(annotations=_ro("Get paper references"))
async def get_paper_references(
    article_id: Annotated[str, Field(description="Article ID, e.g. a PMID or PMCID")],
    source: Annotated[
        str, Field(description="Europe PMC source code: MED (PMID), PMC (PMCID) or PPR")
    ] = "MED",
    limit: Annotated[int, Field(description="Max references to return", ge=1, le=1000)] = 100,
) -> dict[str, Any]:
    """Get the reference list of a paper (backward citations, Europe PMC)."""
    client = _get_article_client()
    try:
        response = await _run_blocking(
            client.get_references, source.upper(), article_id, page=1, page_size=limit
        )
    except EuropePMCError as exc:
        raise ToolError(str(exc)) from exc
    return _as_dict(response)


@mcp.tool(annotations=_ro("Citation snowball walk"))
async def citation_snowball(
    identifier: Annotated[str, Field(description="Paper ID (PMID, DOI, or Semantic Scholar ID)")],
    strategy: Annotated[
        Literal["forward", "backward", "both"],
        Field(description="Snowball direction"),
    ] = "forward",
    max_papers: Annotated[int, Field(description="Max papers per level", ge=1, le=1000)] = 50,
    max_depth: Annotated[int, Field(description="Recursion depth (0 = no limit)", ge=0)] = 1,
    min_citations: Annotated[int, Field(description="Minimum citation count filter", ge=0)] = 0,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Walk the citation graph forward (cited-by), backward (references), or both, with
    configurable depth and a minimum-citation-count filter."""
    _require_available(CITATION_WALKER_AVAILABLE, "CitationWalker")
    walker = _citation_walker_cache.get()

    strategy_map = {
        "forward": SnowballingStrategy.FORWARD,
        "backward": SnowballingStrategy.BACKWARD,
        "both": SnowballingStrategy.BOTH,
    }

    if ctx:
        await ctx.info(f"Snowballing {strategy} from {identifier} (depth={max_depth})")
    results, report = await _run_blocking(
        walker.snowball,
        identifier=_s2_identifier(identifier),
        strategy=strategy_map[strategy],
        max_papers=max_papers,
        max_depth=max_depth,
        min_citations=min_citations,
    )
    return {
        "paper_count": len(results),
        "dedup": _dedup_report(report),
        "papers": [_to_serializable(r) for r in results],
    }


# ---------------------------------------------------------------------------
# Clinical trials
# ---------------------------------------------------------------------------


@mcp.tool(annotations=_ro("Search ClinicalTrials.gov"))
async def clinical_trial_search(
    query: Annotated[str, Field(description="Free-text search query")] = "",
    condition: Annotated[str | None, Field(description="Medical condition filter")] = None,
    intervention: Annotated[str | None, Field(description="Intervention/treatment filter")] = None,
    limit: Annotated[int, Field(description="Max results", ge=1, le=1000)] = 25,
    status: Annotated[
        str | None,
        Field(description="Recruitment status filter, e.g. ACTIVE, COMPLETED, RECRUITING"),
    ] = None,
) -> dict[str, Any]:
    """Search ClinicalTrials.gov for studies by condition, intervention, or free-text query."""
    _require_available(CLINICAL_TRIALS_AVAILABLE, "ClinicalTrialsClient")
    client_ = _clinical_trials_cache.get()

    if condition and intervention:
        results = await _run_blocking(client_.search_by_condition, condition, limit=limit * 2)
        intervention_lower = intervention.lower()
        results = [
            r
            for r in results
            if intervention_lower in ((r.extra_metadata or {}).get("interventions") or "").lower()
        ][:limit]
    elif condition:
        results = await _run_blocking(client_.search_by_condition, condition, limit=limit)
    elif intervention:
        results = await _run_blocking(client_.search_by_intervention, intervention, limit=limit)
    else:
        results = await _run_blocking(client_.search, query, limit=limit)

    if status:
        results = [
            r
            for r in results
            if (r.extra_metadata or {}).get("status", "").upper() == status.upper()
        ]

    return {
        "trial_count": len(results),
        "trials": [_to_serializable(r) for r in results],
    }


# ---------------------------------------------------------------------------
# Full-text & figures
# ---------------------------------------------------------------------------


def _index_db_path(index_path: str) -> str:
    """``index_path`` resolved, if it is inside the directory of the default index.

    The value comes from the MCP client, so files elsewhere (also through ``..`` or a
    symlink) are refused. Relative paths are resolved against the working directory.
    """
    if index_path == ":memory:":
        return index_path
    root = Path(fulltext_index._DEFAULT_INDEX_PATH).parent.resolve()
    path = Path(index_path).resolve()
    if not path.is_relative_to(root):
        raise ToolError("index_path must be inside the server's ~/.pyeuropepmc directory")
    return str(path)


@mcp.tool(annotations=_ro("Query local full-text index", local=True))
async def fulltext_index_query(
    query: Annotated[str, Field(description="Full-text search query")],
    limit: Annotated[int, Field(description="Max results", ge=1, le=1000)] = 25,
    index_path: Annotated[
        str | None, Field(description="Path to the SQLite index file (optional)")
    ] = None,
) -> dict[str, Any]:
    """Search the local SQLite FTS5 full-text index for papers whose full text matches
    a query.

    A fresh index handle is opened per call rather than cached: SQLite connections are
    only safe to use from the thread that created them, and each call may run on a
    different worker thread.
    """
    _require_available(FTS_AVAILABLE, "FullTextIndex")

    db_path = _index_db_path(index_path) if index_path else None

    def _query() -> dict[str, Any]:
        idx = FullTextIndex(db_path=db_path) if db_path else FullTextIndex()
        results = idx.search(query, limit=limit)
        stats = idx.stats() if hasattr(idx, "stats") else {}
        return {"results": results, "stats": stats}

    return await _run_blocking(_query)


@mcp.tool(annotations=_ro("Get paper full text"))
async def get_paper_fulltext(
    pmcid: Annotated[str, Field(description="PMC ID of the article, e.g. PMC1234567")] = "",
    pmid: Annotated[str, Field(description="PubMed ID (alternative to pmcid)")] = "",
    doi: Annotated[str, Field(description="DOI (alternative to pmcid)")] = "",
    format: Annotated[
        Literal["markdown", "sections", "outline"],
        Field(
            description="markdown: readable text with tables (default). sections: typed "
            "blocks (paragraph, heading, list, figure, table) for programmatic use. "
            "outline: only section titles, block counts and sizes - use it first on a "
            "long paper to pick which sections to request."
        ),
    ] = "markdown",
    sections: Annotated[
        list[str] | None,
        Field(
            description="Only these sections: case-insensitive substrings of a section "
            "title, e.g. ['methods', 'results']. Default: all sections."
        ),
    ] = None,
    include_references: Annotated[
        bool, Field(description="Also return the parsed reference list (DOI/PMID per entry)")
    ] = False,
    max_chars: Annotated[
        int,
        Field(
            description="Cut the content at a block boundary after this many characters",
            ge=1000,
            le=500000,
        ),
    ] = 30000,
) -> dict[str, Any]:
    """Fetch the structured full text of an open-access paper from Europe PMC.

    Returns metadata, the list of available section titles, and the content in the
    requested format. When the content is longer than ``max_chars`` it is cut at a block
    boundary and ``truncated`` is true: ask again with ``sections`` for the part you need.
    Only open-access articles have full text; anything else fails with the reason.
    """
    _require_available(FULLTEXT_AVAILABLE, "FullTextXMLParser")
    resolved, record = await _locate_fulltext(pmcid, pmid, doi)
    xml = await _fulltext_xml(resolved)

    def _build() -> dict[str, Any]:
        parser = FullTextXMLParser(xml)
        all_sections = parser.get_full_text_sections_structured()
        chosen = ft.select_sections(all_sections, sections)
        meta = parser.extract_metadata()
        journal = meta.get("journal")
        license_info = parser.extract_license()
        result: dict[str, Any] = {
            "pmcid": resolved,
            "pmid": record.get("pmid") or meta.get("pmid") or "",
            "doi": record.get("doi") or meta.get("doi") or "",
            "title": meta.get("title") or record.get("title") or "",
            "journal": journal.get("title") if isinstance(journal, dict) else journal,
            "pub_date": meta.get("pub_date"),
            "license": (license_info.get("type") or license_info.get("url") or None)
            if isinstance(license_info, dict)
            else None,
            "sections_available": ft.section_titles(all_sections),
            "format": format,
        }
        if sections and not chosen:
            raise ToolError(
                f"No section matches {sections!r}. Available sections: "
                f"{result['sections_available']}"
            )
        if format == "outline":
            content: Any = ft.outline(chosen)
            total = returned = len(json.dumps(content, separators=(",", ":")))
            truncated = False
        else:
            units = ft.render_units(chosen, format)
            kept, total, truncated = ft.take_within(
                units, max_chars, fit_first=ft.shrink_block_json if format == "sections" else None
            )
            if format == "markdown":
                content = ft.units_to_markdown(kept)
            else:
                content = ft.units_to_sections(chosen, kept)
            returned = sum(len(u[2]) + 2 for u in kept)
        result.update(
            content=content,
            total_chars=total,
            returned_chars=returned,
            truncated=truncated,
        )
        refs = parser.extract_references()
        result["reference_count"] = len(refs)
        if include_references:
            result["references"] = [_to_serializable(r) for r in refs]
        return result

    try:
        return await _run_blocking(_build)
    except ParsingError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool(annotations=_ro("Extract paper figures"))
async def paper_figures(
    pmcid: Annotated[str, Field(description="PMC ID of the article, e.g. PMC1234567")] = "",
    pmid: Annotated[str, Field(description="PubMed ID (alternative to pmcid)")] = "",
    doi: Annotated[str, Field(description="DOI (alternative to pmcid)")] = "",
    include_tables: Annotated[bool, Field(description="Include <table-wrap> elements")] = True,
    include_supplements: Annotated[
        bool, Field(description="Include supplementary material")
    ] = True,
) -> dict[str, Any]:
    """Extract figures, tables and supplementary files from a PMC Open Access article.

    Each item carries its label, caption and the Europe PMC URL its file can be
    downloaded from. A figure supplement also names the figure it belongs to.
    """
    _require_available(FIGURE_EXTRACTOR_AVAILABLE, "FigureExtractor")
    if not any([pmcid, pmid, doi]):
        raise ToolError("One of pmcid, pmid, or doi is required")

    extractor = _figure_extractor_cache.get()
    resolved, _record = await _locate_fulltext(pmcid, pmid, doi)
    xml = await _fulltext_xml(resolved)
    try:
        figures = await _run_blocking(
            extractor.extract_from_xml,
            xml,
            pmcid=resolved,
            include_tables=include_tables,
            include_supplements=include_supplements,
        )
    except ParsingError as exc:
        # A refused document is not "no figures": say so instead of reporting 0.
        raise ToolError(str(exc)) from exc

    items = [_as_dict(f) for f in figures]
    return {
        "figure_count": len(items),
        "counts_by_type": dict(Counter(item.get("figure_type", "") for item in items)),
        "figures": items,
    }


# ---------------------------------------------------------------------------
# Rhetorical roles of sentences
# ---------------------------------------------------------------------------

_MAX_LLM_SENTENCES = 40


def _refine_with_llm(tagged: list[rh.Tagged], client: Any) -> dict[str, int]:
    """Ask the LLM about the sentences the rules left open (unknown or below 0.4), at most
    ``_MAX_LLM_SENTENCES`` of them, and keep its answer when it names one of our roles."""
    from pyeuropepmc.features.fulltext.rhetorical import RhetoricalHighlighter

    highlighter = RhetoricalHighlighter(use_llm=True, llm_client=client)
    asked = failed = 0
    for item in tagged:
        if item.role != rh.UNKNOWN and item.confidence >= 0.4:
            continue
        if asked >= _MAX_LLM_SENTENCES:
            break
        asked += 1
        try:
            role, confidence = highlighter._classify_with_llm(item.sentence.text)
        except Exception:  # noqa: BLE001 - one failed answer leaves the rule's result in place
            failed += 1
            continue
        if role.value in rh.ROLES and confidence > item.confidence:
            item.role, item.confidence, item.source = role.value, round(confidence, 2), "llm"
    return {"asked": asked, "failed": failed}


@mcp.tool(annotations=_ro("Tag paper sentences by role"))
async def tag_paper_sentences(
    pmcid: Annotated[str, Field(description="PMC ID of the article, e.g. PMC1234567")] = "",
    pmid: Annotated[str, Field(description="PubMed ID (alternative to pmcid)")] = "",
    doi: Annotated[str, Field(description="DOI (alternative to pmcid)")] = "",
    roles: Annotated[
        list[str] | None,
        Field(
            description="Only these roles: background, motivation, method, result, claim, "
            "limitation, conclusion, unknown. Default: all."
        ),
    ] = None,
    sections: Annotated[
        list[str] | None,
        Field(
            description="Only sentences of these sections: case-insensitive substrings of a "
            "section title, e.g. ['results', 'discussion']. Default: the whole body."
        ),
    ] = None,
    min_confidence: Annotated[
        float,
        Field(description="A sentence the rules are less sure about is 'unknown'", ge=0, le=1),
    ] = 0.3,
    max_chars: Annotated[
        int,
        Field(
            description="Stop after this many characters of sentence text, between sentences",
            ge=1000,
            le=500000,
        ),
    ] = 30000,
    use_llm: Annotated[
        bool,
        Field(
            description="Also ask the configured LLM about up to 40 sentences the rules left "
            "'unknown'. Needs the agentic extra and a provider, like the other LLM tools; "
            "the sentences are sent to it."
        ),
    ] = False,
) -> dict[str, Any]:
    """The sentences of an open-access paper's body, grouped by what they do: background,
    motivation, method, result, claim (the authors' interpretation), limitation, conclusion.
    Front matter, the reference list and administrative sections (acknowledgments, funding,
    conflicts) are left out. Rule-based and offline apart from the download: the section a
    sentence is in sets its default role and cues in the sentence correct it. Where no rule is
    sure the sentence is `unknown` instead of a guess; in a paper without recognisable headings
    only background, method and conclusion sentences are recognised. Measured precision per
    role is in the guide; discussion sections are the hardest part. Sentences come in reading
    order and are never cut: `truncated` says whether some were left out. Use it to pull the
    methods or the results of a paper without knowing what its sections are called."""
    _require_available(FULLTEXT_AVAILABLE, "FullTextXMLParser")
    try:
        wanted = rh.validate_roles(roles)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    client = None
    if use_llm:
        client = getattr(_require_llm(), "llm_client", None)
        if client is None:
            raise ToolError("The configured LLM agent has no client to classify sentences with")
    resolved, record = await _locate_fulltext(pmcid, pmid, doi)
    xml = await _fulltext_xml(resolved)

    def _build() -> dict[str, Any]:
        parser = FullTextXMLParser(xml)
        all_sections = parser.get_full_text_sections_structured()
        chosen = ft.select_sections(all_sections, sections)
        if sections and not chosen:
            raise ToolError(
                f"No section matches {sections!r}. Available sections: "
                f"{ft.section_titles(all_sections)}"
            )
        sentences = rh.body_sentences(chosen)
        if not sentences:
            raise ToolError(f"{resolved} has no body text to classify in the sections asked for")
        tagged = rh.tag(sentences, min_confidence)
        llm_info = _refine_with_llm(tagged, client) if client is not None else None
        selected = [t for t in tagged if wanted is None or t.role in wanted]
        kept, total_chars, truncated = rh.fit(selected, max_chars)
        stats = rh.statistics(tagged)
        notes = []
        if set(stats["by_section_kind"]) <= {"none"}:
            notes.append(
                "no recognisable section headings: only the sentence cues were used, which "
                "recognise background, method and conclusion; the rest is 'unknown'"
            )
        meta = parser.extract_metadata()
        result: dict[str, Any] = {
            "pmcid": resolved,
            "pmid": record.get("pmid") or meta.get("pmid") or "",
            "doi": record.get("doi") or meta.get("doi") or "",
            "title": meta.get("title") or record.get("title") or "",
            "roles": rh.group(kept),
            "statistics": stats,
            "sentences_matching": len(selected),
            "sentences_returned": len(kept),
            "total_chars": total_chars,
            "returned_chars": sum(len(t.sentence.text) for t in kept),
            "truncated": truncated,
            "method": "rules+llm" if client is not None else "rules",
        }
        if llm_info is not None:
            result["llm"] = llm_info
        if notes:
            result["notes"] = notes
        return result

    try:
        return await _run_blocking(_build)
    except ParsingError as exc:
        raise ToolError(str(exc)) from exc


# ---------------------------------------------------------------------------
# Service status and caches
# ---------------------------------------------------------------------------


def _status_snapshot() -> dict[str, Any]:
    """The service status, probed at most once per ``StatusCache.ttl`` however often it is asked.

    The lock is held across the probe so that several callers arriving together wait for one
    probe instead of each starting their own.
    """
    with _status_lock:
        cached = _status_cache.get()
        if cached is not None:
            result, age = cached
            return {**result, "cached": True, "age_seconds": round(age)}
        results = st.probe(requests.get)
        result = st.build_result(results, datetime.datetime.now(datetime.timezone.utc))
        _status_cache.set(result)
        return {**result, "cached": False, "age_seconds": 0}


@mcp.tool(annotations=_ro("Europe PMC service status"))
async def epmc_status() -> dict[str, Any]:
    """Is Europe PMC up right now? Probes the endpoints this server depends on (search, full
    text, citations, annotations) and returns ok, degraded (some fail), down (none answers) or
    unknown (only 4xx answers: a blocked probe or a moved endpoint), with the HTTP status and
    the time in milliseconds of each. Use it before retrying a tool that failed with a network
    error, a timeout or a 5xx. The answer is kept for 30 seconds, so asking again does not
    probe again (`cached` says so), and it contains no URLs or response bodies.
    """
    return await _run_blocking(_status_snapshot)


def _client_cache_stats(lazy: _Lazy[Any]) -> dict[str, Any]:
    """Counts for one client's cache; ``created: false`` if the client was never needed."""
    client = lazy.peek()
    if client is None:
        return {"created": False, "entries": 0}
    try:
        stats = client.get_cache_stats()
        overall = stats.get("overall", {})
        layer = stats.get("layers", {}).get("l1", {})
    except Exception:  # noqa: BLE001 - a broken cache must not break the report
        return {"created": True, "error": "statistics unavailable"}
    return {
        "created": True,
        "entries": layer.get("entry_count", 0),
        "max_entries": layer.get("maxsize"),
        "size_bytes": layer.get("size_bytes"),
        "hits": overall.get("hits", 0),
        "misses": overall.get("misses", 0),
        "hit_rate": overall.get("hit_rate"),
    }


@mcp.tool(annotations=_ro("Cache status", local=True))
async def cache_status() -> dict[str, Any]:
    """How full are the server's caches and how often do they help? For the search, article and
    annotation clients and for the full-text XML cache: entries, capacity, size, hits, misses
    and hit rate. Counts only: no cache keys (they can contain query text), no cached content
    and no file paths.
    """
    return {
        "search": _client_cache_stats(_client_cache),
        "article": _client_cache_stats(_article_client_cache),
        "annotations": _client_cache_stats(_annotations_client_cache),
        "xml": _fulltext_xml_cache.stats(),
        "service_status": {"cached": _status_cache.get() is not None},
    }


_CACHE_SCOPES: dict[str, _Lazy[Any]] = {
    "search": _client_cache,
    "article": _article_client_cache,
    "annotations": _annotations_client_cache,
}


def _clear_one(scope: str) -> dict[str, Any]:
    if scope == "xml":
        return {"cleared": True, "entries_dropped": _fulltext_xml_cache.clear()}
    client = _CACHE_SCOPES[scope].peek()
    if client is None:
        return {"cleared": False, "entries_dropped": 0, "reason": "nothing cached yet"}
    before = _client_cache_stats(_CACHE_SCOPES[scope]).get("entries", 0)
    ok = bool(client.clear_cache())
    return {"cleared": ok, "entries_dropped": before if ok else 0}


@mcp.tool(
    annotations=ToolAnnotations(
        title="Clear a server cache",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )
)
async def clear_cache(
    scope: Annotated[
        Literal["search", "article", "annotations", "xml", "all"],
        Field(
            description="Which cache: search (search results, batch lookups, counts), article "
            "(citations, references), annotations, xml (downloaded full text) or all of them"
        ),
    ],
) -> dict[str, Any]:
    """Empty one of the server's in-memory caches, so that the next call asks Europe PMC again.
    Only worth doing when you suspect a cached answer is stale (the caches hold results for a
    day); every cleared entry has to be fetched again, which is load on Europe PMC. It changes
    server state, so a client may ask for approval. It never touches files on disk.
    """
    scopes = ["search", "article", "annotations", "xml"] if scope == "all" else [scope]
    return {
        "scope": scope,
        "results": {name: _clear_one(name) for name in scopes},
    }


# ---------------------------------------------------------------------------
# Query tools
# ---------------------------------------------------------------------------


def _problems(issues: list[qm.Issue]) -> str:
    return "; ".join(f"{i.message}" for i in issues if i.severity == "error")


@mcp.tool(annotations=_ro("Validate a Europe PMC query", local=True))
async def validate_query(
    query: Annotated[str, Field(description="A Europe PMC search query")],
) -> dict[str, Any]:
    """Check a Europe PMC query before running it. Europe PMC does not reject a malformed query,
    it answers a different one: an unclosed parenthesis or a dangling operator is dropped
    silently, an unknown field, a flag that is not y/n and a date range with a missing or
    reversed bound match nothing, and AND mixed with OR without parentheses is not read as
    either grouping. Each problem comes with its position. `valid` is false when there are
    errors; warnings are things worth a second look. `normalized` is the cleaned-up query
    (capital operators, explicit AND) and is only given for a query without errors.
    """
    result = qm.lint(query)
    return {
        "valid": not result.errors,
        "problems": [i.to_dict() for i in result.errors],
        "warnings": [i.to_dict() for i in result.warnings],
        "normalized": result.normalized,
    }


@mcp.tool(annotations=_ro("Build a Europe PMC query", local=True))
async def build_query(
    all_of: Annotated[
        list[str] | None,
        Field(
            description="Terms that must all match. A plain word or phrase is searched as "
            "written ('heart attack' becomes a phrase); write FIELD:value, a quoted string "
            "or a parenthesised expression to say more, e.g. 'TITLE:crispr'."
        ),
    ] = None,
    any_of: Annotated[
        list[str] | None, Field(description="Terms of which at least one must match")
    ] = None,
    none_of: Annotated[list[str] | None, Field(description="Terms that must not match")] = None,
    date_from: Annotated[
        str, Field(description="First publication date, from (YYYY, YYYY-MM or YYYY-MM-DD)")
    ] = "",
    date_to: Annotated[
        str, Field(description="First publication date, to (YYYY, YYYY-MM or YYYY-MM-DD)")
    ] = "",
    open_access: Annotated[bool, Field(description="Only open-access records")] = False,
    has_fulltext: Annotated[bool, Field(description="Only records with full text")] = False,
    source: Annotated[
        str, Field(description="Only this source, e.g. MED, PMC or PPR (preprints)")
    ] = "",
    cites: Annotated[str, Field(description="Only records that cite this PMID")] = "",
) -> dict[str, Any]:
    """Build a Europe PMC query from structured input instead of writing syntax by hand, and
    check the result. Returns the query, a plain-language explanation of what it asks for, and
    any warnings. At least one of all_of, any_of or a filter is needed (none_of alone would
    match almost everything). The same filters are available on `search_papers`.
    """
    try:
        query, explanation = qm.build(
            all_of or [],
            any_of or [],
            none_of or [],
            date_from=date_from,
            date_to=date_to,
            open_access=open_access,
            has_fulltext=has_fulltext,
            source=source,
            cites=cites,
        )
    except qm.QueryProblem as exc:
        raise ToolError(str(exc)) from exc
    result = qm.lint(query)
    if result.errors:
        raise ToolError(
            f"The query built from this input is not valid: {_problems(result.issues)}"
        )
    return {
        "query": query,
        "explanation": explanation,
        "warnings": [i.to_dict() for i in result.warnings],
    }


_FREE_TEXT_TARGETS = ("arxiv", "openalex", "semantic_scholar", "crossref")


@mcp.tool(annotations=_ro("Translate a Europe PMC query", local=True))
async def translate_query(
    query: Annotated[str, Field(description="A Europe PMC search query")],
    target: Annotated[
        Literal["pubmed", "arxiv", "openalex", "semantic_scholar", "crossref"],
        Field(description="Database to translate the query for"),
    ] = "pubmed",
) -> dict[str, Any]:
    """Rewrite a Europe PMC query for another database. For PubMed the field codes map where
    they have an equivalent (TITLE[ti], AUTH[au], JOURNAL[ta], dates[dp], ...); a construct
    that does not map (CITES, HAS_*, CITED, ...) is left out and named in `warnings` and
    `dropped`, and `exact` is false whenever the translation is narrower, broader or only
    approximate. The other targets search free text, so field codes and operators are stripped
    and `exact` is always false. A query with errors is refused; see `validate_query`.
    """
    result = qm.lint(query)
    if result.errors:
        raise ToolError(f"Fix the query first: {_problems(result.issues)}")
    if target == "pubmed":
        translation = qm.translate_pubmed(query)
        return {
            "target": target,
            "query": translation.query,
            "exact": translation.exact,
            "warnings": translation.warnings,
            "dropped": translation.dropped,
        }
    from pyeuropepmc.features.search.query_translation import translate_query as to_source

    return {
        "target": target,
        "query": to_source(result.normalized or query, target),
        "exact": False,
        "warnings": [
            f"{target} searches free text: field codes, operators and quotation marks were "
            "removed, so this is a keyword approximation of the original."
        ],
        "dropped": [],
    }


async def _seed_hits(query: str, pmids: list[str]) -> tuple[set[str], set[str]]:
    """Of ``pmids``, those Europe PMC knows and, among them, those the query matches."""
    client = _get_client()
    known: set[str] = set()
    matched: set[str] = set()
    for start in range(0, len(pmids), bm.CHUNK_SIZE):
        chunk = pmids[start : start + bm.CHUNK_SIZE]
        ids = "(" + " OR ".join(f"(EXT_ID:{p} AND SRC:MED)" for p in chunk) + ")"
        for found, text in ((known, ids), (matched, f"({query}) AND {ids}")):
            results = await _run_blocking(
                client.search_all,
                text,
                page_size=len(chunk),
                max_results=len(chunk),
                resultType="idlist",
            )
            found.update(
                str(r.get("pmid") or r.get("id"))
                for r in (_as_dict(x) for x in results)
                if r.get("source", "MED") == "MED"
            )
    return known, matched


def _pmid_list(values: list[str], label: str) -> list[str]:
    bad = [v for v in values if not str(v).strip().isdigit()]
    if bad:
        raise ToolError(f"{label} must be PMIDs (digits only), got {bad[0]!r}")
    return list(dict.fromkeys(str(v).strip() for v in values))


@mcp.tool(annotations=_ro("Evaluate a query against known papers"))
async def evaluate_query(
    query: Annotated[str, Field(description="A Europe PMC search query")],
    included_pmids: Annotated[
        list[str],
        Field(description="PMIDs the query should find", min_length=1, max_length=200),
    ],
    excluded_pmids: Annotated[
        list[str] | None,
        Field(description="PMIDs the query should not find", max_length=200),
    ] = None,
) -> dict[str, Any]:
    """Score a Europe PMC query against papers you already know, for systematic-review work:
    recall (how many of the included PMIDs it finds) and how many excluded ones it still
    finds, with the PMIDs it misses. This runs the query on Europe PMC itself, so it measures
    what the search really returns, not a local reading of the syntax. PMIDs that Europe PMC
    does not know are reported apart and left out of the scores. A query with errors is
    refused; see `validate_query`.
    """
    result = qm.lint(query)
    if result.errors:
        raise ToolError(f"Fix the query first: {_problems(result.issues)}")
    included = _pmid_list(included_pmids, "included_pmids")
    excluded = _pmid_list(excluded_pmids or [], "excluded_pmids")
    try:
        inc_known, inc_matched = await _seed_hits(query, included)
        exc_known, exc_matched = await _seed_hits(query, excluded) if excluded else (set(), set())
        total = await _run_blocking(_get_client().get_hit_count, query)
    except EuropePMCError as exc:
        raise ToolError(str(exc)) from exc

    recall = len(inc_matched) / len(inc_known) if inc_known else None
    found_any = len(inc_matched) + len(exc_matched)
    precision = len(inc_matched) / found_any if found_any else None
    f1 = 2 * precision * recall / (precision + recall) if precision and recall else None
    return {
        "total_hits": total,
        "included": {
            "known": len(inc_known),
            "matched": len(inc_matched),
            "recall": recall,
            "missed": sorted(inc_known - inc_matched),
            "unknown_to_europepmc": sorted(set(included) - inc_known),
        },
        "excluded": {
            "known": len(exc_known),
            "matched": len(exc_matched),
            "matched_pmids": sorted(exc_matched),
            "unknown_to_europepmc": sorted(set(excluded) - exc_known),
        },
        "precision_on_seeds": precision,
        "f1_on_seeds": f1,
        "warnings": [i.to_dict() for i in result.warnings],
    }


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

_EXPORT_FORMATS = ("bibtex", "ris", "csl-json", "csv", "json", "markdown")


def _export_units(
    fmt: str, records: list[dict[str, Any]], fields: tuple[str, ...], abstract: bool
) -> tuple[str, list[str], str, str, list[ex.Paper]]:
    """``(header, one text per record, separator, footer, papers)`` for a format.

    Every record becomes one unit so that an export can be cut at a record boundary and still
    be valid: a BibTeX or RIS file stays parseable, a JSON array stays closed.
    """
    papers: list[ex.Paper] = []
    if fmt in ("bibtex", "ris", "csl-json"):
        papers = [ex.to_paper(r) for r in records]
        if not abstract:
            for paper in papers:
                paper.abstract = ""
        ex.assign_keys(papers)
    if fmt == "bibtex":
        return "", [ex.bibtex_entry(p) for p in papers], "\n\n", "", papers
    if fmt == "ris":
        return "", [ex.ris_entry(p) for p in papers], "\n\n", "", papers
    if fmt == "csl-json":
        return "[", [ex.csl_text(ex.csl_item(p)) for p in papers], ",\n", "]", papers
    rows = ex.table_rows(records, fields)
    if fmt == "json":
        return "[", [json.dumps(r, ensure_ascii=False) for r in rows], ",\n", "]", papers
    values = [[r[f] for f in fields] for r in rows]
    if fmt == "csv":
        return ex.csv_row(list(fields)), [ex.csv_row(v) for v in values], "\n", "", papers
    return ex.markdown_header(fields), [ex.markdown_row(v) for v in values], "\n", "", papers


def _fit_units(
    header: str, units: list[str], sep: str, footer: str, max_chars: int
) -> tuple[str, int]:
    """The header, as many whole units as fit ``max_chars``, and the footer.

    The first unit is always kept, so one very long record cannot leave the export empty.
    """
    kept: list[str] = []
    size = len(header) + len(footer)
    for unit in units:
        cost = len(unit) + len(sep)
        if kept and size + cost > max_chars:
            break
        kept.append(unit)
        size += cost
    body = sep.join(kept)
    if header == "[":  # a JSON array: the bracket opens it, the footer closes it
        return f"[{body}{footer}", len(kept)
    if header:  # CSV and Markdown: header lines, then one row per record
        return f"{header}\n{body}", len(kept)
    return body, len(kept)


async def _export_records(
    query: str, ids: list[str] | None, limit: int, skip: int, result_type: str
) -> tuple[list[dict[str, Any]], list[dict[str, str]], int | None]:
    """The records to export, what was left out of an identifier list and why, and, for a
    query, how many records match in all."""
    skipped: list[dict[str, str]] = []
    if ids is not None:
        entries = [bm.classify(i) for i in ids[:limit]]
        index, errors = await _fetch_batch_records(entries, result_type)
        records: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for entry in entries:
            record = bm.lookup(index, entry)
            if entry.kind == "invalid":
                skipped.append({"id": entry.raw, "status": "invalid"})
            elif record is None:
                failed = errors.get((entry.kind, entry.value.lower()))
                skipped.append({"id": entry.raw, "status": "error" if failed else "not_found"})
            elif (str(record.get("source")), str(record.get("id"))) in seen:
                skipped.append({"id": entry.raw, "status": "duplicate"})
            else:
                seen.add((str(record.get("source")), str(record.get("id"))))
                records.append(record)
        return records, skipped, None
    wanted = skip + limit
    found = await _run_blocking(
        _get_client().search_all,
        query,
        page_size=wanted,
        max_results=wanted,
        resultType=result_type,
    )
    total = await _run_blocking(_get_client().get_hit_count, query)
    return [_as_dict(r) for r in found][skip:], skipped, total


@mcp.tool(annotations=_ro("Export papers"))
async def export_papers(
    format: Annotated[
        Literal["bibtex", "ris", "csl-json", "csv", "json", "markdown"],
        Field(description="Output format"),
    ] = "bibtex",
    query: Annotated[
        str, Field(description="A Europe PMC search query; give this or ids, not both")
    ] = "",
    ids: Annotated[
        list[str] | None,
        Field(
            description="PMIDs, PMCIDs and DOIs (mixed) to export, in this order; give this or "
            "query, not both",
            max_length=200,
        ),
    ] = None,
    limit: Annotated[int, Field(description="Most records to export", ge=1, le=1000)] = 100,
    skip: Annotated[
        int, Field(description="Query only: results to skip, for the next part", ge=0, le=999)
    ] = 0,
    fields: Annotated[
        list[str] | None,
        Field(
            description="csv, json and markdown only: columns, from "
            + ", ".join(bm.FIELDS)
            + ". Default: "
            + ", ".join(bm.DEFAULT_FIELDS)
        ),
    ] = None,
    include_abstract: Annotated[
        bool, Field(description="bibtex, ris and csl-json only: include the abstract")
    ] = False,
    max_chars: Annotated[
        int,
        Field(
            description="Cut the export at a record boundary after this many characters",
            ge=1000,
            le=500000,
        ),
    ] = 60000,
) -> dict[str, Any]:
    """Export papers as a file's worth of text to hand to a reference manager or a spreadsheet:
    BibTeX, RIS or CSL-JSON (Zotero, Mendeley, EndNote, Pandoc) or CSV, JSON or Markdown.
    Give a search `query` or a list of `ids`. BibTeX keys look like `vasiliou2005analysis`,
    are unique within the export and do not change when it is cut to size; text that LaTeX
    reads as syntax (& % # _ $) is escaped. A paper with more than 100 authors lists the first
    100 (BibTeX adds `and others`). The export is never cut in the middle of a record:
    `truncated` says that records were left out; `next_skip` (query) or `remaining` (ids) say
    where to continue. Nothing is written to disk.
    """
    if bool(query.strip()) == bool(ids):
        raise ToolError("Give either query or ids, not both and not neither")
    try:
        wanted = bm.validate_fields(fields)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    if query.strip():
        problems = qm.lint(query).errors
        if problems:
            raise ToolError(f"Fix the query first: {_problems(problems)}")
        if skip + limit > 1000:
            raise ToolError("skip + limit must not exceed 1000; narrow the query instead")
    wants_core = format in ("bibtex", "ris", "csl-json") or "abstract" in wanted
    try:
        records, skipped, total = await _export_records(
            query.strip(), ids, limit, skip, "core" if wants_core else "lite"
        )
    except EuropePMCError as exc:
        raise ToolError(str(exc)) from exc

    header, units, sep, footer, papers = _export_units(format, records, wanted, include_abstract)
    content, kept = _fit_units(header, units, sep, footer, max_chars)
    left_out = len(units) - kept
    notes = []
    omitted = sum(1 for p in papers if p.authors_omitted)
    if omitted:
        tail = " and BibTeX ends them with 'and others'" if format == "bibtex" else ""
        notes.append(
            f"{omitted} paper(s) have more than {ex.MAX_AUTHORS} authors; the first "
            f"{ex.MAX_AUTHORS} are listed{tail}"
        )
    result: dict[str, Any] = {
        "format": format,
        "content": content,
        "exported": kept,
        "found": len(units),
        "truncated": left_out > 0,
        "returned_chars": len(content),
        "skipped": skipped,
        "notes": notes,
    }
    if ids is not None:
        result["remaining"] = [r.get("pmid") or r.get("id") for r in records[kept:]]
    else:
        result["total_hits"] = total
        more = (skip + kept) < (total or 0) and skip + kept <= 999
        result["next_skip"] = skip + kept if more else None
    return result


# ---------------------------------------------------------------------------
# Batch lookups
# ---------------------------------------------------------------------------

_FULLTEXT_CONCURRENCY = 4
_PDF_CONCURRENCY = 2  # PDFs are large and the render endpoints slow; stay gentle


async def _fetch_batch_records(
    entries: list[bm.Entry], result_type: str
) -> tuple[dict[tuple[str, str], dict[str, Any]], dict[tuple[str, str], str]]:
    """Look all valid entries up in as few Europe PMC requests as possible.

    Returns the records indexed by identifier and, for every entry whose request failed, the
    error text: one failing chunk must not take the other chunks down with it.
    """
    index: dict[tuple[str, str], dict[str, Any]] = {}
    errors: dict[tuple[str, str], str] = {}
    client = _get_client()
    for chunk in bm.chunks(entries):
        size = min(1000, 3 * len(chunk))  # a DOI can name a preprint and its published version
        try:
            results = await _run_blocking(
                client.search_all,
                bm.build_query(chunk),
                page_size=size,
                max_results=size,
                resultType=result_type,
            )
        except EuropePMCError as exc:
            for entry in chunk:
                errors[(entry.kind, entry.value.lower())] = str(exc)
            continue
        for key, record in bm.index_records([_as_dict(r) for r in results]).items():
            index.setdefault(key, record)
    return index, errors


@mcp.tool(annotations=_ro("Get papers in batch"))
async def get_papers_batch(
    ids: Annotated[
        list[str],
        Field(
            description="PMIDs, PMCIDs and DOIs, mixed allowed (bare digits are a PMID; "
            "'doi:' and https://doi.org/ prefixes are accepted)",
            min_length=1,
            max_length=100,
        ),
    ],
    fields: Annotated[
        list[str] | None,
        Field(
            description="Fields to return per paper, from: "
            + ", ".join(bm.FIELDS)
            + ". Default: "
            + ", ".join(bm.DEFAULT_FIELDS)
            + ". 'abstract' makes the lookup slower and the answer larger."
        ),
    ] = None,
) -> dict[str, Any]:
    """Look up many papers at once: one combined Europe PMC query per 50 identifiers instead of
    one call per paper. Every input gets a result in the order given, with a status: ok,
    not_found, invalid (malformed identifier) or error (that request failed). One bad
    identifier never fails the batch; a repeated identifier repeats its result."""
    try:
        wanted = bm.validate_fields(fields)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    entries = [bm.classify(i) for i in ids]
    index, errors = await _fetch_batch_records(entries, "core" if "abstract" in wanted else "lite")

    results = []
    for entry in entries:
        item: dict[str, Any] = {
            "id": entry.raw,
            "id_type": entry.kind,
            "status": "ok",
            "record": None,
            "error": None,
        }
        error = errors.get((entry.kind, entry.value.lower()))
        record = bm.lookup(index, entry)
        if entry.kind == "invalid":
            item.update(status="invalid", error=entry.problem)
        elif error and record is None:
            item.update(status="error", error=error)
        elif record is None:
            item.update(status="not_found")
        else:
            item["record"] = bm.project(record, wanted)
        results.append(item)
    return {
        "requested": len(ids),
        "distinct": len(bm.distinct_valid(entries)),
        "by_status": dict(Counter(r["status"] for r in results)),
        "results": results,
    }


def _render_fulltext_markdown(
    xml: str, sections: list[str] | None, max_chars: int
) -> dict[str, Any]:
    """Markdown of the (filtered) sections of one article, cut at a block boundary."""
    parser = FullTextXMLParser(xml)
    all_sections = parser.get_full_text_sections_structured()
    chosen = ft.select_sections(all_sections, sections)
    units = ft.render_units(chosen, "markdown")
    kept, total, truncated = ft.take_within(units, max_chars)
    return {
        "title": parser.extract_metadata().get("title") or "",
        "content": ft.units_to_markdown(kept),
        "total_chars": total,
        "returned_chars": sum(len(u[2]) + 2 for u in kept),
        "truncated": truncated,
        "matched": bool(chosen),
        "sections_available": ft.section_titles(all_sections),
    }


async def _xml_or_error(pmcid: str) -> tuple[str | None, str | None]:
    try:
        return await _fulltext_xml(pmcid), None
    except ToolError as exc:
        return None, str(exc)


def _fulltext_status(
    entry: bm.Entry, record: dict[str, Any] | None, error: str | None
) -> dict[str, Any]:
    """Status and identifying fields of one input before any full text is fetched."""
    item: dict[str, Any] = {"id": entry.raw, "id_type": entry.kind, "status": "ok"}
    pmcid = str((record or {}).get("pmcid") or "")
    if entry.kind == "invalid":
        item.update(status="invalid", error=entry.problem)
    elif error and record is None:
        item.update(status="error", error=error)
    elif record is None:
        item["status"] = "not_found"
    elif not pmcid:
        item["status"] = "not_in_pmc"
    elif record.get("isOpenAccess") != "Y":
        item.update(status="not_open_access", pmcid=pmcid)
    else:
        item["pmcid"] = pmcid
    return item


async def _render_into(
    item: dict[str, Any],
    xml: str | None,
    error: str | None,
    sections: list[str] | None,
    allowance: int,
) -> int:
    """Fill ``item`` with the rendered text of one paper; returns the characters used."""
    if xml is None:
        item.update(status="error", error=error)
        return 0
    try:
        data = await _run_blocking(_render_fulltext_markdown, xml, sections, allowance)
    except ParsingError as exc:
        item.update(status="error", error=str(exc))
        return 0
    item["title"] = data["title"]
    if not data["matched"]:
        item.update(status="no_matching_section", sections_available=data["sections_available"])
        return 0
    item.update(
        content=data["content"],
        total_chars=data["total_chars"],
        returned_chars=data["returned_chars"],
        truncated=data["truncated"],
    )
    return int(data["returned_chars"])


@mcp.tool(annotations=_ro("Get full text of several papers"))
async def get_papers_fulltext_batch(
    ids: Annotated[
        list[str],
        Field(
            description="PMIDs, PMCIDs and DOIs, mixed allowed. Only open-access papers "
            "have full text",
            min_length=1,
            max_length=20,
        ),
    ],
    sections: Annotated[
        list[str] | None,
        Field(
            description="Only these sections of every paper: case-insensitive substrings of "
            "a title, e.g. ['methods', 'results']. Default: all sections."
        ),
    ] = None,
    max_chars_per_paper: Annotated[
        int, Field(description="Cap on the content of one paper", ge=1000, le=100000)
    ] = 8000,
    max_total_chars: Annotated[
        int, Field(description="Cap on the content of the whole response", ge=1000, le=300000)
    ] = 60000,
) -> dict[str, Any]:
    """Markdown full text of several open-access papers in one call, within a size budget.

    The identifiers are resolved with one query, papers that are not open access are reported
    without being downloaded, and the rest are fetched four at a time. The total budget is
    handed out in the order given: once it is used up, the remaining papers are reported as
    skipped_budget and not downloaded. Each result has a status: ok, not_found, invalid,
    not_in_pmc, not_open_access, no_matching_section, duplicate, error or skipped_budget.
    Use `get_paper_fulltext` for one paper at a larger size.
    """
    _require_available(FULLTEXT_AVAILABLE, "FullTextXMLParser")
    entries = [bm.classify(i) for i in ids]
    index, errors = await _fetch_batch_records(entries, "lite")

    results: list[dict[str, Any]] = []
    candidates: list[int] = []
    first_by_pmcid: dict[str, int] = {}
    for pos, entry in enumerate(entries):
        item = _fulltext_status(
            entry,
            bm.lookup(index, entry),
            errors.get((entry.kind, entry.value.lower())),
        )
        if item["status"] == "ok":
            if item["pmcid"] in first_by_pmcid:
                item.update(status="duplicate", duplicate_of=first_by_pmcid[item["pmcid"]])
            else:
                first_by_pmcid[item["pmcid"]] = pos
                candidates.append(pos)
        results.append(item)

    remaining = max_total_chars
    for start in range(0, len(candidates), _FULLTEXT_CONCURRENCY):
        window = candidates[start : start + _FULLTEXT_CONCURRENCY]
        if remaining <= 0:
            for pos in candidates[start:]:
                results[pos]["status"] = "skipped_budget"
            break
        fetched = await asyncio.gather(*(_xml_or_error(results[p]["pmcid"]) for p in window))
        for pos, (xml, error) in zip(window, fetched, strict=True):
            if remaining <= 0:
                results[pos]["status"] = "skipped_budget"
                continue
            allowance = min(max_chars_per_paper, remaining)
            remaining -= await _render_into(results[pos], xml, error, sections, allowance)
    return {
        "requested": len(ids),
        "by_status": dict(Counter(r["status"] for r in results)),
        "total_chars_returned": max_total_chars - remaining,
        "budget_exhausted": remaining <= 0,
        "results": results,
    }


def _pdf_status(
    entry: bm.Entry, record: dict[str, Any] | None, error: str | None
) -> dict[str, Any]:
    """Status and identifying fields of one input before any PDF is fetched.

    A paper in PubMed Central is fetched by PMCID; any other paper with a DOI is looked for
    in the open copies third parties know of (arXiv, Unpaywall, OpenAlex, Semantic Scholar),
    including a DOI Europe PMC has never heard of. Only a paper with neither a PMCID nor a
    DOI has nothing to ask for.
    """
    item: dict[str, Any] = {"id": entry.raw, "id_type": entry.kind, "status": "ok"}
    pmcid = str((record or {}).get("pmcid") or "")
    doi = oa.clean_doi(str((record or {}).get("doi") or ""))
    if not doi and entry.kind == "doi":
        doi = entry.value
    if entry.kind == "invalid":
        item.update(status="invalid", error=entry.problem)
        return item
    if error and record is None:
        item.update(status="error", error=error)
        return item
    if pmcid:
        item["pmcid"] = pmcid
    if doi:
        item["doi"] = doi
    if not pmcid and not doi:
        item["status"] = "not_found" if record is None else "not_in_pmc"
        return item
    flag = str((record or {}).get("isOpenAccess") or "")
    if flag in ("Y", "N"):
        item["open_access"] = flag == "Y"
    licence = normalize_license((record or {}).get("license"))
    if licence:
        item.update(license=licence, license_source="europepmc")
    return item


_pdf_locks: dict[Path, threading.Lock] = {}
_pdf_locks_guard = threading.Lock()


def _pdf_lock(target: Path) -> threading.Lock:
    """The lock of one target file (one per PMCID ever asked for, a few bytes each)."""
    with _pdf_locks_guard:
        return _pdf_locks.setdefault(target, threading.Lock())


def _download_one_pdf(
    pmcid: str,
    directory: Path,
    overwrite: bool,
    doi: str | None = None,
    open_access: bool | None = None,
    record_license: str | None = None,
) -> dict[str, Any]:
    """Save one PDF as ``<directory>/<PMCID>.pdf`` (``<DOI>-<hash>.pdf`` for ``pmcid=""``).

    Returns the fields to merge into the result item: ``status`` ``ok``, ``exists`` (the file
    was already there and ``overwrite`` is false), ``no_pdf`` or ``error``. Calls for the same
    file wait for each other, so none sees or removes a half-written copy; other files
    proceed in parallel.
    """
    target = pdf.pdf_path(directory, pmcid) if pmcid else pdf.doi_path(directory, doi or "")
    with _pdf_lock(target):
        return _save_pdf(pmcid, target, overwrite, doi, open_access, record_license)


def _save_pdf(
    pmcid: str,
    target: Path,
    overwrite: bool,
    doi: str | None,
    open_access: bool | None = None,
    record_license: str | None = None,
) -> dict[str, Any]:
    name = pmcid or doi or target.name
    if target.exists() and not overwrite:
        problem = pdf.check_pdf(target)
        if problem is None:
            return {"status": "exists", **pdf.describe(target)}
        target.unlink()  # a truncated or foreign file under our name: fetch it again
    target.parent.mkdir(parents=True, exist_ok=True)
    client = _fulltext_client_cache.get()
    try:
        fetched = None
        if pmcid:
            fetched = client.download_pdf_with_provenance(
                pmcid, target, doi=doi, max_bytes=pdf.MAX_PDF_BYTES, open_access=open_access
            )
        if fetched is None and doi:
            # outside PubMed Central, or nothing there: the other open copies. Unpaywall is
            # left out after the PMC chain, which already asked it.
            fetched = client.download_pdf_by_doi(
                doi, target, max_bytes=pdf.MAX_PDF_BYTES, skip=("unpaywall",) if pmcid else ()
            )
    except FullTextError as exc:
        return {"status": "error", "error": str(exc)}
    except OSError as exc:
        return {"status": "error", "error": f"cannot write {target}: {exc}"}
    if fetched is None or not target.exists():
        return {
            "status": "no_pdf",
            "error": f"No PDF could be fetched for {name}. Open-access articles are taken from "
            "NCBI's PMC Open Access Subset or Europe PMC, other papers from arXiv, OpenAlex "
            "and Semantic Scholar; set UNPAYWALL_EMAIL in the server's environment so the "
            "open copy Unpaywall knows is tried as well. A paper with no open copy cannot "
            "be downloaded",
        }
    problem = pdf.check_pdf(target)
    if problem is not None:
        target.unlink(missing_ok=True)
        return {"status": "error", "error": f"Discarded the download of {name}: {problem}"}
    return _saved(fetched, target, pmcid, doi, record_license)


def _saved(
    fetched: Any, target: Path, pmcid: str, doi: str | None, record_license: str | None
) -> dict[str, Any]:
    """The result of a PDF that was just saved, and its line in the manifest.

    The licence is the one the source that supplied the file reported; when it said nothing,
    the one Europe PMC lists for the article, and ``license_source`` says which. ``null``
    means nobody said.
    """
    description = pdf.describe(target)
    if fetched.license:
        licence, licence_from = fetched.license, fetched.source
    elif record_license:
        licence, licence_from = record_license, "europepmc"
    else:
        licence, licence_from = None, None
    outcome: dict[str, Any] = {
        "status": "ok",
        "source": fetched.source,
        "source_url": fetched.url,
        "license": licence,
        "license_source": licence_from,
        "md5_verified": fetched.md5_verified,
        "from_cache": fetched.from_cache,
        **description,
    }
    problem = pdf.append_manifest(
        target.parent,
        pdf.manifest_record(
            target,
            description,
            pmcid=pmcid,
            doi=doi,
            source=fetched.source,
            url=fetched.url,
            license=licence,
            license_source=licence_from,
            md5_verified=fetched.md5_verified,
            from_cache=fetched.from_cache,
            version=_package_version,
        ),
    )
    if problem:
        outcome["manifest_error"] = problem
    return outcome


async def _pdf_or_error(
    pmcid: str,
    directory: Path,
    overwrite: bool,
    doi: str | None,
    open_access: bool | None = None,
    record_license: str | None = None,
) -> dict[str, Any]:
    try:
        return await _run_blocking(
            _download_one_pdf, pmcid, directory, overwrite, doi, open_access, record_license
        )
    except Exception as exc:  # one paper must not take the others down with it
        return {"status": "error", "error": f"{type(exc).__name__}: {exc}"}


@mcp.tool(
    annotations=ToolAnnotations(
        title="Download PDFs",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=True,
    )
)
async def download_papers_pdf(
    ids: Annotated[
        list[str],
        Field(
            description="PMIDs, PMCIDs and DOIs, mixed allowed. A paper in PubMed Central "
            "is fetched by its PMCID; any other paper needs a DOI",
            min_length=1,
            max_length=20,
        ),
    ],
    overwrite: Annotated[
        bool, Field(description="Fetch again even when the file is already saved")
    ] = False,
) -> dict[str, Any]:
    """Save the PDFs of several papers on the machine the server runs on.

    Files go to PYEUROPEPMC_MCP_DOWNLOAD_DIR (default ~/Downloads/pyeuropepmc) as
    <PMCID>.pdf, or <DOI>-<hash>.pdf for a paper outside PubMed Central; the caller cannot
    choose a path. A PMC paper is looked for at NCBI's open-access copy and Europe PMC; any
    paper with a DOI also at arXiv, OpenAlex, Semantic Scholar and, with UNPAYWALL_EMAIL
    set in the server's environment, at the open copy Unpaywall knows. Only open copies are
    fetched; a paper that has none comes back as no_pdf.
    It is checked to be a PDF and under 100 MB, or discarded. Returns the path, size and
    SHA-256 of every file, the source that supplied it and the licence that source (or, failing
    that, Europe PMC) reported; each saved file also gets a line in manifest.jsonl in the
    same folder. The PDFs stay on the server's
    disk: with a remote HTTP server they are not sent to the caller. Each result has a
    status: ok, exists (already saved, not fetched again), not_found, invalid, not_in_pmc,
    duplicate, no_pdf or error.
    Use `get_paper_fulltext` to read a paper instead of saving it.
    """
    _require_available(FULLTEXT_AVAILABLE, "FullTextClient")
    entries = [bm.classify(i) for i in ids]
    index, errors = await _fetch_batch_records(entries, "core")  # core: it has the licence

    results: list[dict[str, Any]] = []
    candidates: list[int] = []
    first_by_pmcid: dict[str, int] = {}
    for pos, entry in enumerate(entries):
        item = _pdf_status(
            entry, bm.lookup(index, entry), errors.get((entry.kind, entry.value.lower()))
        )
        if item["status"] == "ok":
            key = item.get("pmcid") or str(item["doi"]).lower()
            if key in first_by_pmcid:
                item.update(status="duplicate", duplicate_of=first_by_pmcid[key])
            else:
                first_by_pmcid[key] = pos
                candidates.append(pos)
        results.append(item)

    directory = pdf.download_dir()
    for start in range(0, len(candidates), _PDF_CONCURRENCY):
        window = candidates[start : start + _PDF_CONCURRENCY]
        fetched = await asyncio.gather(
            *(
                _pdf_or_error(
                    results[p].get("pmcid", ""),
                    directory,
                    overwrite,
                    results[p].get("doi"),
                    results[p].get("open_access"),
                    results[p].get("license"),
                )
                for p in window
            )
        )
        for pos, outcome in zip(window, fetched, strict=True):
            results[pos].update(outcome)
    return {
        "requested": len(ids),
        "directory": str(directory),
        "manifest": str(directory / pdf.MANIFEST_NAME),
        "by_status": dict(Counter(r["status"] for r in results)),
        "results": results,
    }


# ---------------------------------------------------------------------------
# Open-access locations
# ---------------------------------------------------------------------------


async def _europepmc_record(query: str, *, required: bool) -> dict[str, Any] | None:
    """The lite Europe PMC record for ``query``; ``None`` when absent or, if not required,
    when the lookup itself fails."""
    try:
        results = await _run_blocking(
            _get_client().search_all, query, page_size=1, max_results=1, resultType="lite"
        )
    except EuropePMCError as exc:
        if required:
            raise ToolError(str(exc)) from exc
        return None
    return _as_dict(results[0]) if results else None


@mcp.tool(annotations=_ro("Find open-access copies"))
async def find_open_access(
    doi: Annotated[str, Field(description="DOI, e.g. 10.1038/s41586-020-2649-2")] = "",
    pmid: Annotated[str, Field(description="PubMed ID (alternative to doi)")] = "",
    pmcid: Annotated[str, Field(description="PMC ID (alternative to doi)")] = "",
) -> dict[str, Any]:
    """Where can this paper be read for free? Looks the DOI up in Unpaywall and returns the
    open-access status (gold, green, hybrid, bronze, closed), the best copy with its PDF
    link and licence, and a few alternatives. ``europepmc_fulltext`` says whether
    `get_paper_fulltext` will work for it. Needs UNPAYWALL_EMAIL in the server's environment.
    """
    # Validate locally, then fetch the client (it fails fast when no e-mail is configured),
    # and only then touch the network.
    if doi.strip():
        clean = oa.clean_doi(doi)
        if not clean:
            raise ToolError(f"doi must look like 10.1234/abc, got {doi!r}")
        query = f'DOI:"{clean}"'
    else:
        query = _fulltext_query(pmcid, pmid, "")
    client = _unpaywall_client_cache.get()

    if doi.strip():
        record = await _europepmc_record(query, required=False)
    else:
        record = await _europepmc_record(query, required=True)
        if record is None:
            raise ToolError(f"No Europe PMC record found for {pmcid or pmid!r}")
        clean = oa.clean_doi(str(record.get("doi") or ""))
        if not clean:
            raise ToolError(
                f"{pmcid or pmid!r} has no DOI in Europe PMC, and Unpaywall looks papers up by DOI"
            )

    try:
        found = await _run_blocking(client.lookup_by_doi, clean)
    except UnpaywallError as exc:
        message = (
            str(exc.context.get("message", exc)) if isinstance(exc.context, dict) else str(exc)
        )
        if "429" in message:
            message = "Unpaywall is rate limiting this server (HTTP 429); retry later"
        raise ToolError(message) from exc

    has_pmc = bool(record and record.get("pmcid"))
    result: dict[str, Any] = {
        "doi": clean,
        "pmcid": (record or {}).get("pmcid") or None,
        "europepmc_fulltext": None
        if record is None
        else has_pmc and record.get("isOpenAccess") == "Y",
        "found": found is not None,
    }
    if found is None:
        result.update(
            is_oa=False,
            oa_status=None,
            best_location=None,
            alternatives=[],
            location_count=0,
            note="Unpaywall does not know this DOI",
        )
        return result
    result.update(oa.summarize(found))
    return result


# ---------------------------------------------------------------------------
# Text-mined annotations
# ---------------------------------------------------------------------------


@mcp.tool(annotations=_ro("Get paper annotations"))
async def get_paper_annotations(
    pmcid: Annotated[str, Field(description="PMC ID of the article, e.g. PMC1234567")] = "",
    pmid: Annotated[str, Field(description="PubMed ID (alternative to pmcid)")] = "",
    doi: Annotated[str, Field(description="DOI (alternative to pmcid)")] = "",
    annotation_type: Annotated[
        str,
        Field(
            description="Only this entity type, e.g. Gene_Proteins, Chemicals, Diseases, "
            "Organisms, 'Gene Ontology'. Case-insensitive; the result lists "
            "available_types when nothing matches."
        ),
    ] = "",
    section: Annotated[
        str, Field(description="Only mentions in this section, e.g. Abstract, Results, Methods")
    ] = "",
    provider: Annotated[
        str, Field(description="Only this annotation provider, e.g. 'Europe PMC'")
    ] = "",
    limit: Annotated[
        int, Field(description="Max entities to return, most mentioned first", ge=1, le=1000)
    ] = 50,
) -> dict[str, Any]:
    """Genes, proteins, chemicals, diseases, organisms and other entities that Europe PMC
    text-mined from a paper, grouped by entity with mention counts, sections and example
    mentions. A review with hundreds of mentions comes back as a short entity list."""
    article_id = await _annotation_article_id(pmcid, pmid, doi)
    client = _annotations_client_cache.get()
    try:
        result = await _run_blocking(
            client.get_annotations_by_article_ids, [article_id], format="JSON"
        )
    except EuropePMCError as exc:
        raise ToolError(str(exc)) from exc
    raw = result.get("raw")
    records = raw if isinstance(raw, list) else []
    record = records[0] if records and isinstance(records[0], dict) else {}
    found = ann.collect(
        record.get("annotations") or [],
        annotation_type=annotation_type,
        section=section,
        provider=provider,
    )
    entities = found["entities"]
    return {
        "article": {
            "id": article_id,
            "source": record.get("source", ""),
            "pmcid": record.get("pmcid", ""),
        },
        "found": bool(record),
        "annotation_count": found["annotation_count"],
        "entity_count": len(entities),
        "by_type": dict(Counter(e["type"] for e in entities).most_common()),
        "available_types": found["available_types"],
        "entities": entities[:limit],
        "truncated": len(entities) > limit,
    }


@mcp.tool(annotations=_ro("Find papers by entity"))
async def find_papers_by_entity(
    entity: Annotated[
        str,
        Field(description="Entity identifier or name, e.g. 'CHEBI:16236', 'ethanol', 'BRCA1'"),
    ],
    annotation_type: Annotated[
        str,
        Field(description="Only count mentions of this type, e.g. Chemicals, Diseases"),
    ] = "",
    section: Annotated[
        str, Field(description="Only count mentions in this section, e.g. Abstract, Results")
    ] = "",
    provider: Annotated[str, Field(description="Only count mentions from this provider")] = "",
    limit: Annotated[
        int, Field(description="Articles per page (Europe PMC allows 1 to 8)", ge=1, le=8)
    ] = 5,
    cursor: Annotated[
        str, Field(description="next_cursor of the previous page; empty for the first page")
    ] = "",
) -> dict[str, Any]:
    """Articles in which Europe PMC found a given entity, with how often and where it is
    mentioned. One page per call: pass ``next_cursor`` back as ``cursor`` for the next.

    Europe PMC's entity search ignores type, section and provider, so the three filters
    here apply to the mentions it returns: an article without a matching mention is left
    out and counted in ``articles_filtered_out``.
    """
    if not entity.strip():
        raise ToolError("entity must not be empty")
    client = _annotations_client_cache.get()
    try:
        result = await _run_blocking(
            client.get_annotations_by_entity,
            entity.strip(),
            page_size=limit,
            format="JSON",
            cursor_mark=cursor or None,
        )
    except EuropePMCError as exc:
        raise ToolError(str(exc)) from exc
    raw = result.get("raw")
    page = raw if isinstance(raw, dict) else {}
    articles = []
    filtered_out = 0
    for item in page.get("articles") or []:
        if not isinstance(item, dict):
            continue
        summary = ann.summarize_article(
            item.get("annotations") or [],
            annotation_type=annotation_type,
            section=section,
            provider=provider,
        )
        if not summary["mentions"]:
            filtered_out += 1
            continue
        articles.append(
            {
                "source": item.get("source", ""),
                "id": item.get("extId", ""),
                "pmcid": item.get("pmcid", ""),
                **summary,
            }
        )
    return {
        "entity": entity.strip(),
        "article_count": len(articles),
        "articles_filtered_out": filtered_out,
        "articles": articles,
        "next_cursor": ann.next_cursor(page.get("nextCursorMark")),
    }


# ---------------------------------------------------------------------------
# Data and lab links
# ---------------------------------------------------------------------------


async def _link_target(pmcid: str, pmid: str, doi: str) -> tuple[str, str]:
    """``(source, id)`` for the link services, which take ``PMC/PMC123`` or ``MED/123``."""
    source, _, ext_id = (await _annotation_article_id(pmcid, pmid, doi)).partition(":")
    return source, ext_id


@mcp.tool(annotations=_ro("Get paper data links"))
async def get_paper_data_links(
    pmcid: Annotated[str, Field(description="PMC ID of the article, e.g. PMC1234567")] = "",
    pmid: Annotated[str, Field(description="PubMed ID (alternative to pmcid)")] = "",
    doi: Annotated[str, Field(description="DOI (alternative to pmcid)")] = "",
    category: Annotated[
        str,
        Field(
            description="Only this category, e.g. 'Data Citations', SNPs, RefSeq, "
            "'Clinical Trials', Diseases, Altmetric. Case-insensitive; "
            "`categories` in the result lists what exists."
        ),
    ] = "",
    scheme: Annotated[
        str, Field(description="Only this identifier scheme, e.g. dbSNP, RefSeq, DOI, OMIM")
    ] = "",
    limit: Annotated[int, Field(description="Max links to return", ge=1, le=1000)] = 100,
) -> dict[str, Any]:
    """Where is the data of this paper? Accession numbers Europe PMC text-mined from the full
    text (dbSNP, RefSeq, OMIM, ClinicalTrials.gov, cited DOIs) and records that providers link
    to the paper (BioStudies supplementary data, model-organism databases, Altmetric), as one
    flat list. `kind` separates supporting_data and related_data from altmetrics and
    recommended_reviews; `origin` says whether a link was text_mined or supplied by a
    provider. A paper without links gives an empty list, which is a valid answer."""
    source, ext_id = await _link_target(pmcid, pmid, doi)
    try:
        response = await _run_blocking(_get_article_client().get_data_links, source, ext_id)
    except EuropePMCError as exc:
        raise ToolError(str(exc)) from exc
    everything = lk.flatten_data_links(response)
    chosen = lk.select(everything, category=category, scheme=scheme)
    return {
        "article": {"source": source, "id": ext_id},
        "total": len(everything),
        "matching": len(chosen),
        "categories": lk.count_by(everything, "category"),
        "schemes": lk.count_by(everything, "scheme"),
        "links": chosen[:limit],
        "truncated": len(chosen) > limit,
    }


@mcp.tool(annotations=_ro("Get paper lab links"))
async def get_paper_lab_links(
    pmcid: Annotated[str, Field(description="PMC ID of the article, e.g. PMC1234567")] = "",
    pmid: Annotated[str, Field(description="PubMed ID (alternative to pmcid)")] = "",
    doi: Annotated[str, Field(description="DOI (alternative to pmcid)")] = "",
    provider: Annotated[
        str,
        Field(
            description="Only this provider: part of its name (e.g. biostudies) or its "
            "numeric id. Europe PMC ignores a provider filter, so this is applied here."
        ),
    ] = "",
) -> dict[str, Any]:
    """Links that third parties publish for a paper, grouped by provider with the provider's
    description: BioStudies supplementary material, model-organism databases, GO annotations,
    Faculty Opinions recommendations, Altmetric. Use get_paper_data_links for the data
    accessions mentioned in the text."""
    source, ext_id = await _link_target(pmcid, pmid, doi)
    try:
        response = await _run_blocking(_get_article_client().get_lab_links, source, ext_id)
    except EuropePMCError as exc:
        raise ToolError(str(exc)) from exc
    everything = lk.flatten_lab_links(response)
    providers = lk.flatten_lab_links(response, provider=provider)
    return {
        "article": {"source": source, "id": ext_id},
        "available_providers": [p["provider"] for p in everything],
        "link_count": sum(len(p["links"]) for p in providers),
        "providers": providers,
    }


# ---------------------------------------------------------------------------
# Multi-source enrichment
# ---------------------------------------------------------------------------


def _enrichment_identifier(pmcid: str, pmid: str, doi: str) -> str:
    """The identifier string ``PaperEnricher`` takes, checked before any request is sent."""
    if pmcid.strip():
        match = _PMC_ID_RE.match(pmcid.strip())
        if not match:
            raise ToolError(f"pmcid must look like PMC1234567, got {pmcid!r}")
        return f"PMC{match.group(1)}"
    if pmid.strip():
        if not pmid.strip().isdigit():
            raise ToolError(f"pmid must be digits only, got {pmid!r}")
        return pmid.strip()
    if doi.strip():
        cleaned = oa.clean_doi(doi)
        if not cleaned:
            raise ToolError(
                f"doi must look like 10.1234/abcd (a doi.org URL is fine), got {doi!r}"
            )
        return cleaned
    raise ToolError("One of pmcid, pmid, or doi is required")


def _default_sources(enricher: Any) -> tuple[str, ...]:
    """Every source that needs no credentials, plus Unpaywall once it has an e-mail address."""
    return tuple(
        name for name in en.SOURCES if name != "unpaywall" or "unpaywall" in enricher.clients
    )


@mcp.tool(annotations=_ro("Enrich a paper from several sources"))
async def enrich_paper(
    pmcid: Annotated[str, Field(description="PMC ID of the article, e.g. PMC1234567")] = "",
    pmid: Annotated[str, Field(description="PubMed ID (alternative to pmcid)")] = "",
    doi: Annotated[str, Field(description="DOI or doi.org URL (alternative to pmcid)")] = "",
    sources: Annotated[
        list[str] | None,
        Field(
            description="Only these sources besides Europe PMC: crossref, openalex, "
            "semantic_scholar, icite, unpaywall. Default: all that need no credentials "
            "(Unpaywall once UNPAYWALL_EMAIL is set)."
        ),
    ] = None,
    include: Annotated[
        list[str] | None,
        Field(
            description="Only these field groups: impact, funding, affiliations, oa, updates. "
            "Default: all."
        ),
    ] = None,
    time_budget: Annotated[
        float,
        Field(
            description="Seconds to wait for the sources together; one that is still running "
            "is reported as a timeout and left out",
            ge=2,
            le=120,
        ),
    ] = 30,
    ror_details: Annotated[
        bool,
        Field(
            description="Add city, country code, website and coordinates of each institution "
            "from ROR (needs the affiliations group). One more request per institution, so "
            "slower; the time budget covers it."
        ),
    ] = False,
) -> dict[str, Any]:
    """One compact record for a paper from Europe PMC, Crossref, OpenAlex, Semantic Scholar,
    iCite and Unpaywall, merged: citation impact, funders and grants, authors with their
    institutions, open-access status and licence, and corrections and retractions. The
    sources are asked at the same time; `sources` in the answer says for each whether it
    answered (ok), had nothing (empty), failed (error, with the reason), or was still running
    when `time_budget` ended (timeout). A failed source gives a partial record, not an error.
    Institutions come with name, country and ROR ID; `ror_details` adds their place and website.
    Nothing is written to disk."""
    identifier = _enrichment_identifier(pmcid, pmid, doi)
    try:
        groups = en.validate_choice(include, en.GROUPS, "field group")
        # ROR details only show in the affiliations group; do not fetch them for nothing.
        use_ror = ror_details and "affiliations" in groups
        enricher = (_enricher_ror_cache if use_ror else _enricher_cache).get()
        wanted = (
            en.validate_choice(sources, en.SOURCES, "source")
            if sources
            else _default_sources(enricher)
        )
    except ValueError as exc:
        raise ToolError(str(exc)) from exc

    # Always read-only: no save_responses, no save_dir.
    results = await _run_blocking(
        enricher.enrich_paper,
        identifier,
        save_responses=False,
        only_sources=("europepmc", *wanted),
        time_budget=float(time_budget),
    )
    asked = (*wanted, "ror") if use_ror else wanted
    report = en.source_report(results, asked, set(enricher.clients))
    answered = [name for name, entry in report.items() if entry.get("status") == "ok"]
    record = en.shape(results, groups)
    return {
        "found": bool(answered),
        **record,
        "sources": report,
        "complete": en.completeness(report),
        "time_budget_seconds": time_budget,
    }


# ---------------------------------------------------------------------------
# Question decomposition and MeSH
# ---------------------------------------------------------------------------


def _checked(query: str) -> dict[str, Any]:
    """The linter's verdict on a query this server generated."""
    result = qm.lint(query)
    return {
        "valid": not result.errors,
        "problems": [i.to_dict() for i in result.errors],
        "warnings": [i.to_dict() for i in result.warnings],
    }


@mcp.tool(annotations=_ro("Decompose a research question", local=True))
async def pico_decompose(
    question: Annotated[str, Field(description="The research or clinical question", min_length=3)],
    framework: Annotated[
        str,
        Field(
            description="PICO, PICOS (adds study design), PICOT (adds time frame) or SPIDER "
            "(qualitative questions: sample, phenomenon of interest, design, evaluation, "
            "research type)"
        ),
    ] = "PICO",
    query_elements: Annotated[
        list[str] | None,
        Field(
            description="Elements to build the query from. Default: population and "
            "intervention (sample and phenomenon_of_interest for SPIDER); outcome terms are "
            "rarely indexed and cut recall."
        ),
    ] = None,
    mesh: Annotated[
        bool,
        Field(
            description="Expand each term with MeSH headings and entry terms from the bundled "
            "snapshot (offline). Terms it does not know stay as written."
        ),
    ] = False,
) -> dict[str, Any]:
    """Split a research question into PICO, PICOS, PICOT or SPIDER elements and build a Europe
    PMC query from them. Rule-based and offline: no model, no key, no request. Every element
    is a verbatim piece of the question, given with its position; an element the question does
    not state is listed in `missing`, never filled in. The rules cover the usual clinical
    phrasings ("In P, does I reduce O compared with C?", "What is the effect of I on O in P?",
    "Is I more effective than C for O?", "Is I associated with O?", "Effectiveness of I for O
    in P", "P treated with I"). A question phrased differently is only partly understood:
    check `elements` and `missing` before using the query, and ask for clarification when the
    question is incomplete. The query is checked with the same linter as `validate_query`."""
    try:
        parsed = pc.decompose(question, framework)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    wanted = (
        tuple(query_elements)
        if query_elements
        else (
            ("sample", "phenomenon_of_interest")
            if parsed.framework == "SPIDER"
            else pc.DEFAULT_QUERY_ELEMENTS
        )
    )
    unknown = [name for name in wanted if name not in pc.ELEMENTS[parsed.framework]]
    if unknown:
        raise ToolError(
            f"unknown element(s) {unknown} for {parsed.framework}; valid: "
            f"{list(pc.ELEMENTS[parsed.framework])}"
        )
    snapshot = mm.snapshot() if mesh else None

    def expand(term: str) -> str | None:
        if snapshot is None:
            raise ToolError("MeSH snapshot is not loaded.")
        match = snapshot.lookup(term)
        return mm.fragment(match) if match.descriptor else None

    query, used = pc.build_query(parsed, wanted, expand if mesh else None)
    return {
        "framework": parsed.framework,
        "complete": parsed.complete,
        "elements": {name: span.to_dict() for name, span in parsed.elements.items()},
        "missing": parsed.missing,
        "optional_missing": parsed.optional_missing,
        "relation": parsed.relation.to_dict() if parsed.relation else None,
        "notes": parsed.notes,
        "query": query,
        "query_built_from": used,
        "query_check": _checked(query) if query else None,
        "method": "rules",
    }


_nlm_session_cache: _Lazy[requests.Session] = _Lazy(network.new_session)


def _nlm_get(url: str, params: dict[str, Any], timeout: float) -> Any:
    """One request to the NLM MeSH service; the session falls back from a dead IPv6 address."""
    response = _nlm_session_cache.get().get(
        url, params=params, timeout=timeout, headers={"User-Agent": "pyeuropepmc-mcp"}
    )
    response.raise_for_status()
    return response.json()


_now = time.monotonic


class _BudgetExhausted(Exception):
    """The time budget of a ``mesh_expand`` call with ``use_api`` ran out."""


def _expand_terms(
    terms: list[str], use_api: bool, max_entry_terms: int, deadline: float | None = None
) -> list[dict[str, Any]]:
    """One entry per term. With ``use_api`` no request starts after ``deadline`` and none may
    run past it; the terms still waiting are reported as skipped, not dropped."""
    out: list[dict[str, Any]] = []
    snapshot = None if use_api else mm.snapshot()

    def fetch(url: str, params: dict[str, Any], timeout: float) -> Any:
        if deadline is None:
            return _nlm_get(url, params, timeout)
        remaining = deadline - _now()
        if remaining <= 0:
            raise _BudgetExhausted
        return _nlm_get(url, params, min(timeout, remaining))

    for term in terms:
        try:
            if use_api:
                match = mm.lookup_api(term, fetch)
            else:
                if snapshot is None:
                    raise ToolError("MeSH snapshot is not loaded.")
                match = snapshot.lookup(term)
        except _BudgetExhausted:
            out.append(
                {
                    "term": term,
                    "matched": False,
                    "error": "skipped: time budget exhausted",
                    "fragment": mm.fragment(mm.Match(term, None)),
                }
            )
            continue
        except (requests.RequestException, ValueError, KeyError, IndexError) as exc:
            out.append(
                {
                    "term": term,
                    "matched": False,
                    "error": f"{type(exc).__name__}: {exc}"[:200],
                    "fragment": mm.fragment(mm.Match(term, None)),
                }
            )
            continue
        item: dict[str, Any] = {
            "term": term,
            "matched": match.descriptor is not None,
            "source": match.source,
            "fragment": mm.fragment(match, max_entry_terms),
        }
        if match.descriptor is not None:
            item["matched_on"] = match.matched_on
            item["descriptor"] = match.descriptor.to_dict()
            if match.also:
                item["also_matches"] = match.also
        if match.suggestions:
            item["suggestions"] = match.suggestions
        out.append(item)
    return out


@mcp.tool(annotations=_ro("Expand terms with MeSH"))
async def mesh_expand(
    terms: Annotated[
        list[str],
        Field(
            description="Search terms to expand, e.g. ['type 2 diabetes', 'metformin']",
            min_length=1,
            max_length=mm.MAX_TERMS,
        ),
    ],
    use_api: Annotated[
        bool,
        Field(
            description="Ask the NLM MeSH service (id.nlm.nih.gov, a network request, "
            "up to four per term) instead of the bundled snapshot. Default: offline."
        ),
    ] = False,
    combine: Annotated[
        str,
        Field(
            description="How the terms' fragments are joined into `query`: 'and' (one "
            "concept per term, the usual structure) or 'or'"
        ),
    ] = "and",
    max_entry_terms: Annotated[
        int, Field(description="Entry terms added to each fragment", ge=0, le=20)
    ] = mm.DEFAULT_ENTRY_TERMS,
    time_budget: Annotated[
        float,
        Field(
            description="With use_api: seconds for all lookups together; terms not reached "
            "are reported as skipped. Ignored offline.",
            ge=2,
            le=120,
        ),
    ] = 30,
) -> dict[str, Any]:
    """MeSH headings for search terms: the descriptor (ID, heading, tree numbers), its entry
    terms and a ready Europe PMC fragment `(MESH:"Heading" OR "entry term" OR ...)` for each
    term, and the fragments joined into one query that is checked like `validate_query`. By
    default it works offline from a bundled snapshot of 244 common clinical headings taken
    from NLM's published MeSH (heading, entry terms and tree numbers as published): a term
    that is not in it comes back with `matched: false` and is searched as written, never
    guessed. `use_api` asks NLM instead, which covers all of MeSH and needs the network (the
    terms are sent to id.nlm.nih.gov); a failed or skipped request is reported for that term
    and does not fail the call, and `time_budget` bounds the whole call."""
    joiner = combine.strip().lower()
    if joiner not in ("and", "or"):
        raise ToolError("combine must be 'and' or 'or'")
    cleaned = [t.strip() for t in terms if t.strip()]
    if not cleaned:
        raise ToolError("at least one non-empty term is required")
    deadline = _now() + float(time_budget) if use_api else None
    items = await _run_blocking(_expand_terms, cleaned, use_api, max_entry_terms, deadline)
    query = f" {joiner.upper()} ".join(item["fragment"] for item in items)
    result: dict[str, Any] = {
        "source": "nlm" if use_api else "snapshot",
        "terms": items,
        "unmatched": [item["term"] for item in items if not item["matched"]],
        "query": query,
        "query_check": _checked(query),
    }
    if not use_api:
        snap = mm.snapshot()
        result["snapshot"] = {"built": snap.built, "headings": len(snap.descriptors)}
    return result


# ---------------------------------------------------------------------------
# Aggregate analytics
# ---------------------------------------------------------------------------


def _search_edge(client: SearchClient) -> an.Edge:
    """The first publication year of the oldest or newest record of a query."""

    def edge(query: str, order: str) -> int | None:
        rows = client.search_all(
            query,
            page_size=1,
            max_results=1,
            resultType="lite",
            sort=f"FIRST_PDATE_D {order}",
        )
        return an.year_of(_as_dict(rows[0])) if rows else None

    return edge


def _new_counting_client() -> SearchClient:
    """A search client of its own, for one worker thread of a parallel count."""
    return SearchClient(cache_config=CacheConfig(enabled=False))


@contextlib.contextmanager
def _parallel_counter() -> Iterator[Callable[[str], int]]:
    """A ``count(query)`` that is safe to call from several threads at once.

    The server's shared search client sends one request at a time (its session is shared), which
    made 60 yearly counts take about 40 s. Each thread here counts through a client of its own,
    so the waits of different threads overlap; the clients are closed on exit.
    """
    local = threading.local()
    made: list[SearchClient] = []
    guard = threading.Lock()

    def count(query: str) -> int:
        client = getattr(local, "client", None)
        if client is None:
            client = local.client = _new_counting_client()
            with guard:
                made.append(client)
        return int(client.get_hit_count(query))

    try:
        yield count
    finally:
        for client in made:
            with contextlib.suppress(Exception):
                client.close()


def _counted_metrics(
    chosen: list[str], query: str, total: int, client: SearchClient, year_window: int
) -> dict[str, dict[str, Any]]:
    """The metrics Europe PMC counts for us: exact whatever the size of the result set."""
    out: dict[str, dict[str, Any]] = {}
    with _parallel_counter() as count:
        if "by_year" in chosen:
            out["by_year"] = an.year_counts(
                query, total, count, _search_edge(client), year_window=year_window
            )
        if "open_access" in chosen:
            out["open_access"] = an.open_access_counts(query, total, count)
    return out


def _record_metrics(
    chosen: list[str],
    records: list[dict[str, Any]],
    total: int,
    top_n: int,
    query: str,
    client: SearchClient,
) -> dict[str, dict[str, Any]]:
    """The metrics read off fetched records: ``sample`` unless the records are the whole result."""
    complete = len(records) >= total
    out: dict[str, dict[str, Any]] = {}
    for metric in (m for m in chosen if m in an.FROM_RECORDS):
        entry: dict[str, Any] = {
            "basis": "exact" if complete else "sample",
            "records": len(records),
            **an.summarise(metric, records, top_n),
        }
        if metric == "citations":
            with _parallel_counter() as count:
                entry["thresholds"] = an.citation_thresholds(query, total, count)
        out[metric] = entry
    return out


@mcp.tool(annotations=_ro("Analyze a search"))
async def analyze_search(
    query: Annotated[str, Field(description="Search query")],
    metrics: Annotated[
        list[str] | None,
        Field(
            description="What to compute, any of: by_year, citations, journals, authors, types, "
            "countries, open_access, funders. Default: all of them."
        ),
    ] = None,
    limit: Annotated[
        int,
        Field(
            description="Records read for the metrics that cannot be counted "
            "(citations statistics, journals, authors, types, countries, funders)",
            ge=1,
            le=1000,
        ),
    ] = 500,
    top_n: Annotated[
        int, Field(description="Entries in each ranking (journals, authors, ...)", ge=1, le=100)
    ] = 10,
    sort: Annotated[
        str,
        Field(
            description="Order of the records read, e.g. 'CITED desc'; shorthands "
            "'cited', 'date', 'newest', 'oldest' are accepted (default: relevance)"
        ),
    ] = "",
    date_from: Annotated[
        str, Field(description="First publication date, from (YYYY, YYYY-MM or YYYY-MM-DD)")
    ] = "",
    date_to: Annotated[
        str, Field(description="First publication date, to (YYYY, YYYY-MM or YYYY-MM-DD)")
    ] = "",
    open_access: Annotated[bool, Field(description="Only open-access articles")] = False,
    has_fulltext: Annotated[bool, Field(description="Only articles with full text")] = False,
    source: Annotated[
        str, Field(description="Restrict to one source, e.g. MED, PMC or PPR (preprints)")
    ] = "",
    year_window: Annotated[
        int,
        Field(
            description="Years `by_year` counts, ending with the current one, one request each "
            "(30 take a few seconds on a large search, 60 about twice that). Older records are "
            "one `before` bucket, so the total stays exact",
            ge=1,
            le=60,
        ),
    ] = 30,
) -> dict[str, Any]:
    """Aggregate statistics about a search without returning its records. Every metric says
    where it comes from in `basis`: `exact` is counted by Europe PMC over all `hit_count`
    records (`by_year`: one count per year; `open_access`; the `thresholds` of `citations`),
    `sample` is computed from the first `limit` records of the search and describes only those
    (`journals`, `authors`, `types`, `countries`, `funders` and the `citations` statistics).
    When `limit` covers the whole result, those are `exact` too. The sample metrics need
    `pip install pyeuropepmc[analytics]`."""
    try:
        chosen = an.check_metrics(metrics)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    from_records = [m for m in chosen if m in an.FROM_RECORDS]
    withheld: dict[str, dict[str, Any]] = {}
    if from_records and not ANALYTICS_AVAILABLE:
        if metrics:  # asked for by name: say what to install
            _require_available(ANALYTICS_AVAILABLE, "Analytics", "analytics")
        # no choice made, so the default set: give the counted metrics, say what is missing
        note = "needs pip install pyeuropepmc[analytics] (pandas and numpy)"
        withheld = {m: {"basis": "unavailable", "error": note} for m in from_records}
        from_records = []
    client = _get_client()
    sort_order = _normalise_sort(sort)
    full_query = _with_filters(
        query,
        date_from=date_from,
        date_to=date_to,
        open_access=open_access,
        has_fulltext=has_fulltext,
        source=source,
    )
    try:
        total = await _run_blocking(client.get_hit_count, full_query)
        records: list[dict[str, Any]] = []
        if from_records and total:
            kwargs: dict[str, Any] = {
                "page_size": min(limit, 1000),
                "max_results": limit,
                "resultType": "core" if an.NEEDS_CORE & set(chosen) else "lite",
            }
            if sort_order:
                kwargs["sort"] = sort_order
            fetched = await _run_blocking(client.search_all, full_query, **kwargs)
            records = [_as_dict(r) for r in fetched]
        results = await _run_blocking(
            _counted_metrics, chosen, full_query, total, client, year_window
        )
        if from_records:
            results.update(
                await _run_blocking(
                    _record_metrics, chosen, records, total, top_n, full_query, client
                )
            )
    except EuropePMCError as exc:
        raise ToolError(str(exc)) from exc
    response: dict[str, Any] = {
        "query": full_query,
        "hit_count": total,
        "limit": limit,
        "records_read": len(records),
    }
    if from_records and len(records) < total:
        response["sample_note"] = an.sample_note(len(records), total, sort_order)
    results.update(withheld)
    response["metrics"] = {m: results[m] for m in chosen}
    return response


# ---------------------------------------------------------------------------
# Resources and prompts
# ---------------------------------------------------------------------------
#
# Tools stay the primary interface. A resource is a paper a client can attach by URI without
# a model-generated tool call; it runs the same code as the tool behind it, so it has the same
# open-access check, XML cache, size limit and error messages. A prompt is a template for a
# workflow whose steps are this server's own tools (see ``_prompts``). Both go through the
# same transport as the tools, so whatever protects an HTTP deployment protects them too.

#: References are returned whole up to this many characters of JSON, then cut at an entry.
RESOURCE_REFERENCES_MAX_CHARS = 100_000


def _resource_errors(
    read: Callable[..., Awaitable[str]],
) -> Callable[..., Awaitable[str]]:
    """Let a resource fail with the message of the tool operation behind it.

    The SDK hands a client the text of a ``ResourceError`` only; any other exception, a
    ``ToolError`` included, reaches it as a generic "error reading resource". The decorated
    function keeps its signature, which is how the SDK finds the URI template's parameters.
    """

    @wraps(read)
    async def wrapper(*args: Any, **kwargs: Any) -> str:
        try:
            return await read(*args, **kwargs)
        except ToolError as exc:
            raise ResourceError(str(exc)) from exc

    return wrapper


def _resource_pmcid(pmcid: str) -> str:
    match = _PMC_ID_RE.match(pmcid.strip())
    if not match:
        raise ToolError(f"pmcid must look like PMC1234567, got {pmcid!r}")
    return f"PMC{match.group(1)}"


@mcp.resource(
    "epmc://paper/{pmcid}",
    name="paper_fulltext",
    title="Paper full text",
    description="Markdown full text of an open-access paper, cut at 30,000 characters like "
    "get_paper_fulltext; the end of a cut text says how to get the rest.",
    mime_type="text/markdown",
)
@_resource_errors
async def paper_fulltext_resource(pmcid: str) -> str:
    ident = _resource_pmcid(pmcid)
    paper = await get_paper_fulltext(pmcid=ident)
    title = paper.get("title") or ident
    text = f"# {escape_markdown(' '.join(title.split()))}\n\n{paper['content']}"
    if paper["truncated"]:
        text += (
            f"\n\n---\nShown {paper['returned_chars']} of {paper['total_chars']} characters. "
            f'Call `get_paper_fulltext(pmcid="{ident}", sections=["..."])` for a section.'
        )
    return text


@mcp.resource(
    "epmc://paper/{pmcid}/references",
    name="paper_references",
    title="Paper references",
    description="The parsed reference list of an open-access paper as JSON (DOI and PMID per "
    "entry where the paper gives them).",
    mime_type="application/json",
)
@_resource_errors
async def paper_references_resource(pmcid: str) -> str:
    ident = _resource_pmcid(pmcid)
    _require_available(FULLTEXT_AVAILABLE, "FullTextXMLParser")
    resolved, _record = await _locate_fulltext(ident)
    xml = await _fulltext_xml(resolved)

    def _build() -> str:
        refs = [_to_serializable(r) for r in FullTextXMLParser(xml).extract_references()]
        kept, truncated = ft.take_references(refs, RESOURCE_REFERENCES_MAX_CHARS)
        return json.dumps(
            {
                "pmcid": resolved,
                "reference_count": len(refs),
                "returned": len(kept),
                "truncated": truncated,
                "references": kept,
            },
            ensure_ascii=False,
        )

    try:
        return await _run_blocking(_build)
    except ParsingError as exc:
        raise ToolError(str(exc)) from exc


@mcp.resource(
    "epmc://paper/{pmcid}/outline",
    name="paper_outline",
    title="Paper outline",
    description="Section titles, block counts and sizes in characters of an open-access paper "
    "as JSON: enough to choose which sections to read.",
    mime_type="application/json",
)
@_resource_errors
async def paper_outline_resource(pmcid: str) -> str:
    paper = await get_paper_fulltext(pmcid=_resource_pmcid(pmcid), format="outline")
    return json.dumps(
        {
            "pmcid": paper["pmcid"],
            "title": paper["title"],
            "total_chars": sum(section["chars"] for section in paper["content"]),
            "sections": paper["content"],
        },
        ensure_ascii=False,
    )


def _prompt_text(build: Callable[[], str]) -> str:
    """The prompt's text; an argument that does not fit is reported with its reason (SDK 2.x
    shows a client only the message of an ``MCPError``, SDK 1.x that of any exception)."""
    try:
        return build()
    except ValueError as exc:
        if _MCP_SDK_2:
            raise MCPError(code=INVALID_PARAMS, message=str(exc)) from exc
        raise


@mcp.prompt(
    name="literature_review",
    title="Literature review",
    description="Size a topic, search it, screen the results, read the selected papers and "
    "write a cited review.",
)
def literature_review_prompt(topic: str, years: str = "", max_papers: int = 20) -> str:
    return _prompt_text(lambda: pr.literature_review(topic, years, max_papers))


@mcp.prompt(
    name="critical_appraisal",
    title="Critical appraisal",
    description="Appraise the design, sample, bias and limitations of one open-access paper.",
)
def critical_appraisal_prompt(pmcid: str) -> str:
    return _prompt_text(lambda: pr.critical_appraisal(pmcid))


@mcp.prompt(
    name="citation_trace",
    title="Citation trace",
    description="Follow the references and citations of a paper and inspect its most cited "
    "neighbours (direction: both, forward or backward).",
)
def citation_trace_prompt(pmid: str, direction: str = "both") -> str:
    return _prompt_text(lambda: pr.citation_trace(pmid, direction))


# ---------------------------------------------------------------------------
# LLM-powered tools
# ---------------------------------------------------------------------------

_LLM_ANNOTATIONS_KW = {"readOnlyHint": True, "openWorldHint": True}


def _require_llm() -> Any:
    if not LLM_AVAILABLE:
        raise ToolError(
            "LLM tools not available. Install with: pip install pyeuropepmc[agentic] "
            "and configure an LLM provider (see pyeuropepmc.agentic.llm_client)."
        )
    try:
        return _llm_agent_cache.get()
    except Exception as e:
        raise ToolError(f"Failed to initialise LLM client: {e}") from e


@mcp.tool(annotations=ToolAnnotations(title="Analyze citation context", **_LLM_ANNOTATIONS_KW))
async def analyze_citations(
    pmid: Annotated[str, Field(description="PubMed ID")],
    context: Annotated[str, Field(description="Citation context description")] = "general",
    task: Annotated[
        str, Field(description="Analysis task description")
    ] = "Provide a comprehensive analysis of the citation context for this paper.",
) -> dict[str, Any]:
    """Analyze citation context for a paper using an LLM (requires an LLM provider)."""
    agent = _require_llm()
    client = _get_client()
    paper = await _fetch_paper_summary(pmid, client)
    if paper is None:
        raise ToolError(f"Paper PMID {pmid} not found")
    result = await _run_blocking(
        agent.analyze_citation_context, paper=paper, context=context, task=task
    )
    if not result:
        raise ToolError("Failed to analyze citations")
    return _as_dict(result)


@mcp.tool(
    annotations=ToolAnnotations(title="Compare two papers' citations", **_LLM_ANNOTATIONS_KW)
)
async def compare_citations(
    pmid1: Annotated[str, Field(description="PubMed ID of first paper")],
    pmid2: Annotated[str, Field(description="PubMed ID of second paper")],
    task: Annotated[
        str, Field(description="Comparison task description")
    ] = "Compare these two papers and their citations.",
) -> dict[str, Any]:
    """Compare citations between two papers using an LLM (requires an LLM provider)."""
    agent = _require_llm()
    client = _get_client()
    p1 = await _fetch_paper_summary(pmid1, client)
    p2 = await _fetch_paper_summary(pmid2, client)
    if p1 is None or p2 is None:
        raise ToolError("One or both papers not found")
    result = await _run_blocking(agent.compare_citations, paper1=p1, paper2=p2, task=task)
    if not result:
        raise ToolError("Failed to compare citations")
    return _as_dict(result)


@mcp.tool(annotations=ToolAnnotations(title="Summarize citation activity", **_LLM_ANNOTATIONS_KW))
async def summarize_citations(
    pmid: Annotated[str, Field(description="PubMed ID")],
    citation_count: Annotated[int, Field(description="Number of citations", ge=0)] = 0,
) -> dict[str, Any]:
    """Summarize citation activity for a paper using an LLM (requires an LLM provider)."""
    agent = _require_llm()
    client = _get_client()
    paper = await _fetch_paper_summary(pmid, client)
    if paper is None:
        raise ToolError(f"Paper PMID {pmid} not found")
    result = await _run_blocking(
        agent.summarize_citations, paper=paper, citation_count=citation_count
    )
    if not result:
        raise ToolError("Failed to summarize citations")
    return _as_dict(result)


@mcp.tool(annotations=ToolAnnotations(title="PRISMA paper screening", **_LLM_ANNOTATIONS_KW))
async def paper_screening(
    query: Annotated[str, Field(description="Search query")],
    inclusion_criteria: Annotated[list[str], Field(description="Inclusion criteria")],
    exclusion_criteria: Annotated[list[str], Field(description="Exclusion criteria")],
    limit: Annotated[int, Field(description="Papers to screen", ge=1, le=500)] = 25,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Automated paper screening with PRISMA-compliant criteria, using an LLM (requires
    an LLM provider)."""
    agent = _require_llm()
    client = _get_client()
    if ctx:
        await ctx.info(f"Fetching up to {limit} candidates for {query!r}")
    raw = await _run_blocking(client.search_all, query, page_size=limit, max_results=limit)
    papers = [_paper_summary_from_raw(p) for p in raw]
    if ctx:
        await ctx.info(f"Screening {len(papers)} papers against inclusion/exclusion criteria")
    result = await _run_blocking(
        agent.screen_papers,
        papers=papers,
        inclusion_criteria=inclusion_criteria,
        exclusion_criteria=exclusion_criteria,
    )
    if not result:
        raise ToolError("Failed to screen papers")
    return _as_dict(result)


@mcp.tool(annotations=ToolAnnotations(title="Analyze a research question", **_LLM_ANNOTATIONS_KW))
async def research_question_analysis(
    research_question: Annotated[str, Field(description="Research question")],
    time_frame: Annotated[str, Field(description="Time frame for literature search")] = "all",
) -> dict[str, Any]:
    """Expand and analyze a research question using an LLM (requires an LLM provider)."""
    agent = _require_llm()
    result = await _run_blocking(
        agent.analyze_research_question, research_question=research_question, time_frame=time_frame
    )
    if not result:
        raise ToolError("Failed to analyze research question")
    return _as_dict(result)


@mcp.tool(annotations=ToolAnnotations(title="Preprint quality assessment", **_LLM_ANNOTATIONS_KW))
async def preprint_analysis(
    pmid: Annotated[str, Field(description="PubMed ID")],
    preprint_server: Annotated[
        str, Field(description="Preprint server, e.g. bioRxiv, medRxiv")
    ] = "",
) -> dict[str, Any]:
    """Preprint-specific quality assessment using an LLM (requires an LLM provider)."""
    agent = _require_llm()
    client = _get_client()
    paper = await _fetch_paper_summary(pmid, client)
    if paper is None:
        raise ToolError(f"Paper PMID {pmid} not found")
    paper["preprint_server"] = preprint_server
    paper["date_posted"] = ""
    result = await _run_blocking(agent.analyze_preprint, paper=paper)
    if not result:
        raise ToolError("Failed to analyze preprint")
    return _as_dict(result)


@mcp.tool(annotations=ToolAnnotations(title="Generate a literature review", **_LLM_ANNOTATIONS_KW))
async def literature_review(
    research_topic: Annotated[str, Field(description="Research topic")],
    key_concepts: Annotated[list[str], Field(description="Key concepts to cover")],
    time_frame: Annotated[str, Field(description="Time frame")] = "all",
    excluded_topics: Annotated[
        list[str] | None, Field(description="Topics to exclude from the review")
    ] = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Generate a comprehensive literature review using an LLM (requires an LLM
    provider)."""
    agent = _require_llm()
    client = _get_client()
    if ctx:
        await ctx.info(f"Gathering source papers for {research_topic!r}")
    raw = await _run_blocking(client.search_all, research_topic, page_size=25, max_results=25)
    papers = [_paper_summary_from_raw(p) for p in raw]
    result = await _run_blocking(
        agent.generate_literature_review,
        research_topic=research_topic,
        papers=papers,
        time_frame=time_frame,
        key_concepts=key_concepts,
        excluded_topics=excluded_topics or [],
    )
    if not result:
        raise ToolError("Failed to generate literature review")
    return _as_dict(result)


@mcp.tool(annotations=ToolAnnotations(title="Build a knowledge graph", **_LLM_ANNOTATIONS_KW))
async def knowledge_graph(
    research_domain: Annotated[str, Field(description="Research domain")],
    entities: Annotated[list[str] | None, Field(description="Key entities")] = None,
    relationships: Annotated[list[str] | None, Field(description="Known relationships")] = None,
) -> dict[str, Any]:
    """Build a knowledge graph from research literature using an LLM (requires an LLM
    provider)."""
    agent = _require_llm()
    result = await _run_blocking(
        agent.build_knowledge_graph,
        research_domain=research_domain,
        entities=entities or [],
        relationships=relationships or [],
    )
    if not result:
        raise ToolError("Failed to build knowledge graph")
    return _as_dict(result)


# ---------------------------------------------------------------------------
# Bibliography tools
# ---------------------------------------------------------------------------


def _require_bibliography() -> tuple[Any, Any, Any]:
    """The BibTeX tools' dependencies; bibtexparser comes with the `bibliography` extra."""
    _require_available(
        BIBLIOGRAPHY_AVAILABLE and BIBTEXPARSER_AVAILABLE, "BibTeX tools", "bibliography"
    )
    return _bib_manager_cache.get(), _bib_converter_cache.get(), _bib_resolver_cache.get()


def _require_resolver() -> Any:
    """The identifier resolver, which needs no extra."""
    _require_available(BIBLIOGRAPHY_AVAILABLE, "ReferenceResolver")
    return _bib_resolver_cache.get()


@mcp.tool(annotations=_ro("Parse BibTeX", local=True))
async def bib_parse_string(
    content: Annotated[str, Field(description="BibTeX-formatted string")],
) -> dict[str, Any]:
    """Parse a BibTeX string into structured entries."""
    mgr, _, _ = _require_bibliography()
    lib = await _run_blocking(mgr.parse_string, content)
    return {
        "entries_count": len(lib),
        "keys": [e.citation_key for e in lib.entries],
        "entries": [
            {"key": e.citation_key, "type": e.entry_type, "fields": e.fields} for e in lib.entries
        ],
    }


@mcp.tool(annotations=_ro("Validate BibTeX", local=True))
async def bib_validate(
    content: Annotated[str, Field(description="BibTeX string to validate")],
) -> dict[str, Any]:
    """Validate BibTeX entries for completeness and correctness."""
    mgr, _, _ = _require_bibliography()
    lib = await _run_blocking(mgr.parse_string, content)
    issues = mgr.validate(lib)
    return {"entries": len(lib), "issues_count": len(issues), "issues": issues}


@mcp.tool(annotations=_ro("Convert BibTeX to RIS", local=True))
async def bib_to_ris(
    content: Annotated[str, Field(description="BibTeX-formatted string")],
) -> str:
    """Convert BibTeX entries to RIS format."""
    mgr, converter, _ = _require_bibliography()
    lib = await _run_blocking(mgr.parse_string, content)
    return "\n\n".join(converter.to_ris(e) for e in lib.entries)


@mcp.tool(annotations=_ro("Convert BibTeX to CSL-JSON", local=True))
async def bib_to_csl(
    content: Annotated[str, Field(description="BibTeX-formatted string")],
) -> list[dict[str, Any]]:
    """Convert BibTeX entries to CSL-JSON format."""
    mgr, converter, _ = _require_bibliography()
    lib = await _run_blocking(mgr.parse_string, content)
    return [converter.to_csl_json(e) for e in lib.entries]


@mcp.tool(annotations=_ro("Resolve a DOI"))
async def ref_resolve_doi(
    doi: Annotated[str, Field(description="DOI to resolve")],
) -> dict[str, Any]:
    """Resolve a DOI to bibliographic metadata."""
    resolver = _require_resolver()
    ref = await _run_blocking(resolver.resolve_doi, doi)
    if ref is None:
        raise ToolError(f"No metadata found for DOI: {doi}")
    return cast(dict[str, Any], ref.to_dict())


@mcp.tool(annotations=_ro("Resolve a PMID"))
async def ref_resolve_pmid(
    pmid: Annotated[str, Field(description="PubMed ID")],
) -> dict[str, Any]:
    """Resolve a PubMed ID to bibliographic metadata."""
    resolver = _require_resolver()
    ref = await _run_blocking(resolver.resolve_pmid, pmid)
    if ref is None:
        raise ToolError(f"No metadata found for PMID: {pmid}")
    return cast(dict[str, Any], ref.to_dict())


@mcp.tool(annotations=_ro("Merge BibTeX libraries", local=True))
async def bib_merge(
    libraries: Annotated[list[str], Field(description="BibTeX-formatted strings to merge")],
) -> dict[str, Any]:
    """Merge multiple BibTeX libraries, deduplicating by DOI."""
    mgr, _, _ = _require_bibliography()

    def _merge() -> dict[str, Any]:
        libs = [mgr.parse_string(s) for s in libraries]
        merged = mgr.merge(libs)
        return {
            "input_libraries": len(libs),
            "total_entries_before": sum(len(lib) for lib in libs),
            "merged_entries": len(merged),
            "deduplicated": sum(len(lib) for lib in libs) - len(merged),
            "keys": [e.citation_key for e in merged.entries],
        }

    return await _run_blocking(_merge)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _configure_logging(level: str) -> None:
    logging.basicConfig(
        stream=sys.stderr,
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


class _RefuseTokenValue(argparse.Action):
    """``--auth-token VALUE`` is refused, without repeating the value: argparse would otherwise
    take it for an abbreviation of ``--auth-token-file`` and print it in an error message."""

    def __call__(
        self, parser: Any, namespace: Any, values: Any, option_string: Any = None
    ) -> None:
        parser.error(
            "a token cannot be given on the command line (other users of the machine can read "
            f"it in the process list): set {au.ENV_TOKEN} or use --auth-token-file"
        )


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pyeuropepmc-mcp",
        description="MCP server for the pyeuropepmc literature-search toolkit.",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse", "streamable-http"],
        default=os.environ.get("PYEUROPEPMC_MCP_TRANSPORT", "stdio"),
        help="MCP transport to serve (default: stdio, for Claude Desktop and similar "
        "process-managed clients; use streamable-http or sse to expose the server to "
        "remote/networked agents)",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("PYEUROPEPMC_MCP_HOST", "127.0.0.1"),
        help="Bind host for the sse/streamable-http transports (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PYEUROPEPMC_MCP_PORT", "8000")),
        help="Bind port for the sse/streamable-http transports (default: 8000)",
    )
    parser.add_argument(
        "--allowed-host",
        action="append",
        type=_host_name,
        default=_hosts_from_env(os.environ.get("PYEUROPEPMC_MCP_ALLOWED_HOSTS", "")),
        metavar="HOST",
        help="Host name a client may send in its Host header, for the sse/streamable-http "
        "transports behind a reverse proxy (repeatable; also PYEUROPEPMC_MCP_ALLOWED_HOSTS, "
        "comma separated). Needs MCP Python SDK 2.x, which answers HTTP 421 to unknown hosts",
    )
    parser.add_argument(
        "--idle-timeout",
        type=_idle_seconds,
        default=os.environ.get("PYEUROPEPMC_MCP_IDLE_TIMEOUT") or "0",
        metavar="SECONDS",
        help="Exit with status 0 when no request has arrived for this long and none is "
        "running (also PYEUROPEPMC_MCP_IDLE_TIMEOUT; default 0, never). stdio only",
    )
    parser.add_argument(
        "--auth-token-file",
        default="",
        metavar="PATH",
        help="File with the bearer tokens the sse/streamable-http transports accept, one per "
        "line (also PYEUROPEPMC_MCP_AUTH_TOKEN_FILE; tokens can instead be set in "
        "PYEUROPEPMC_MCP_AUTH_TOKEN, comma separated). With a token every HTTP request needs "
        "'Authorization: Bearer <token>'; without one the HTTP transports are open. stdio "
        "is unaffected. A token is never taken from the command line, where other users "
        "of the machine could read it",
    )
    parser.add_argument(
        "--auth-token",
        action=_RefuseTokenValue,
        nargs="?",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--generate-token",
        action="store_true",
        help="Print a new random bearer token and exit",
    )
    parser.add_argument(
        "--log-level",
        default=os.environ.get("PYEUROPEPMC_MCP_LOG_LEVEL", "INFO"),
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        help="Logging verbosity, written to stderr (default: INFO)",
    )
    return parser


def _idle_seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError:
        seconds = math.nan
    if not (math.isfinite(seconds) and seconds >= 0):
        raise argparse.ArgumentTypeError(f"{value!r} is not a number of seconds (0 or more)")
    return seconds


def _host_name(value: str) -> str:
    """A bare host name for ``--allowed-host``: trimmed, without scheme, path or port."""
    host = value.strip()
    if not host or "://" in host or "/" in host or ":" in host.replace("[::1]", ""):
        raise argparse.ArgumentTypeError(
            f"{value!r} is not a host name: give it without scheme, port or path, "
            "e.g. mcp.example.org"
        )
    return host


def _hosts_from_env(raw: str) -> list[str]:
    """``PYEUROPEPMC_MCP_ALLOWED_HOSTS``: comma separated, spaces around entries ignored."""
    try:
        return [_host_name(part) for part in raw.split(",") if part.strip()]
    except argparse.ArgumentTypeError as exc:
        raise SystemExit(f"PYEUROPEPMC_MCP_ALLOWED_HOSTS: {exc}") from exc


def _transport_security(allowed_hosts: list[str]) -> Any:
    """Host and Origin rules for the HTTP transports, or ``None`` for the SDK's defaults.

    MCP SDK 2.x turns DNS-rebinding protection on for the loopback bind addresses and
    answers HTTP 421 to any other ``Host`` header, so a reverse proxy that forwards the
    public name needs that name allowed. A browser client also sends an ``Origin``, which
    the SDK checks against its own list: giving the SDK a list replaces its loopback
    defaults, so they are repeated here, and each allowed host is allowed as an origin over
    http and https.
    """
    if not allowed_hosts:
        return None
    from mcp.server.transport_security import TransportSecuritySettings

    hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    origins = ["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"]
    for host in allowed_hosts:
        hosts += [host, f"{host}:*"]
        for scheme in ("http", "https"):
            origins += [f"{scheme}://{host}", f"{scheme}://{host}:*"]
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=origins
    )


def _auth_tokens(args: argparse.Namespace) -> list[str]:
    try:
        return au.load_tokens(args.auth_token_file)
    except au.AuthConfigError as exc:
        raise SystemExit(f"authentication: {exc}") from exc


def _http_app(args: argparse.Namespace) -> Any:
    """The ASGI app of the chosen HTTP transport, built the way ``mcp.run`` builds it."""
    sse = args.transport == "sse"
    if not _MCP_SDK_2:  # pragma: no cover - exercised by the "mcp 1.x" CI job
        mcp.settings.host = args.host  # type: ignore[attr-defined]
        mcp.settings.port = args.port  # type: ignore[attr-defined]
        return mcp.sse_app() if sse else mcp.streamable_http_app()
    security = _transport_security(args.allowed_host)
    build = mcp.sse_app if sse else mcp.streamable_http_app
    return build(host=args.host, transport_security=security)


def _serve_authenticated(args: argparse.Namespace, tokens: list[str]) -> None:
    """Serve the HTTP transport behind the bearer-token check (the SDK's ``run`` has no hook
    for a middleware, so the app is built and handed to uvicorn here, as ``run`` does)."""
    import uvicorn

    app = au.BearerAuthMiddleware(_http_app(args), tokens)
    logger.info("bearer authentication is on (%d token(s))", len(tokens))
    config = uvicorn.Config(app, host=args.host, port=args.port, log_level=args.log_level.lower())
    uvicorn.Server(config).run()


def _serve(args: argparse.Namespace) -> None:
    """Run the server on the chosen transport with the SDK's own configuration style."""
    if args.transport == "stdio":
        # Not loaded or validated: a stale variable must not stop a client from starting stdio.
        if (
            args.auth_token_file
            or os.environ.get(au.ENV_TOKEN) is not None
            or os.environ.get(au.ENV_TOKEN_FILE)
        ):
            logger.warning("authentication tokens are ignored: stdio has no HTTP requests")
        if args.idle_timeout:
            idle.start(mcp, args.idle_timeout, _MCP_SDK_2)
        mcp.run(transport="stdio")
        return
    if args.idle_timeout:
        logger.warning("the idle timeout is ignored: it applies to stdio only")
    tokens = _auth_tokens(args)
    if args.allowed_host and not _MCP_SDK_2:  # pragma: no cover - the "mcp 1.x" CI job
        raise SystemExit("--allowed-host needs the MCP Python SDK 2.x (pip install -U mcp)")
    if tokens:
        _serve_authenticated(args, tokens)
        return
    if not au.is_loopback(args.host):
        logger.warning(
            "listening on %s without authentication: anyone who can reach the port can use "
            "every tool. Set %s (or --auth-token-file) or put an authenticating proxy in front",
            args.host,
            au.ENV_TOKEN,
        )
    if not _MCP_SDK_2:  # pragma: no cover - exercised by the "mcp 1.x" CI job
        mcp.settings.host = args.host  # type: ignore[attr-defined]
        mcp.settings.port = args.port  # type: ignore[attr-defined]
        mcp.run(transport=args.transport)
        return
    security = _transport_security(args.allowed_host)
    if args.transport == "sse":
        mcp.run(transport="sse", host=args.host, port=args.port, transport_security=security)
    else:
        mcp.run(
            transport="streamable-http",
            host=args.host,
            port=args.port,
            transport_security=security,
        )


def _main_entry(argv: list[str] | None = None) -> None:
    args = _build_arg_parser().parse_args(argv)
    if args.generate_token:
        print(au.generate_token())
        return
    _configure_logging(args.log_level)
    logger.info("pyeuropepmc-mcp v%s starting (transport=%s)", _server_version(), args.transport)
    _serve(args)


if __name__ == "__main__":
    _main_entry()
