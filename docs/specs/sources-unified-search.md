# Literature sources, UnifiedSearch, merger, record model

Status: as built (main d90f3da1)

Source paths (under `src/pyeuropepmc/`): `features/search/unified_search.py`, `features/search/registry.py`, `features/search/query_translation.py`, `features/search/base.py`, `features/search/sources/`, `features/literature/adapters.py`, `features/enrich/merger.py`, `models/literature.py`

Back to [ARCHITECTURE.md](../ARCHITECTURE.md) and the [spec index](README.md). Enrichment clients are in [enrichment.md](enrichment.md).

## Purpose

Search several literature services in parallel, map their records to one model and remove duplicates.

## Public interface

### UnifiedSearch (`unified_search.py:206`)

```python
def __init__(self, sources: list[str] | None = None, dedup_mode: DedupMode = DedupMode.BALANCED,
             timeout: int = 30, rate_limit_delay: float | None = None, api_key: str | None = None,
             max_workers: int | None = None, translate: bool = True,
             credentials: dict[str, Any] | None = None, primary: str | None | _Unset = _UNSET,
             primary_limit_factor: float = 2.0, rate_limits: dict[str, float] | None = None,
             source_concurrency: int | dict[str, int] = 1) -> None
def search(self, query: str, limit: int = 25, sort: str | None = None,
           sources: list[str] | None = None, diagnostics: bool = False,
           **kwargs: Any) -> tuple[list[LiteratureResult], MergeReport]
def search_all(self, query: str, limit: int = 25, **kwargs: Any
               ) -> tuple[dict[str, list[LiteratureResult]], dict[str, str]]   # no dedup
def delay_for(self, source: str) -> float
@property
def limits(self) -> dict[str, dict[str, float | int]]
@property
def available_sources(self) -> list[str]
def close(self) -> None
```

Defaults: sources `["europepmc", "pubmed", "arxiv"]`; primary `"europepmc"` when selected (`primary=None` disables); delay 1.2 s (`DEFAULT_RATE_LIMIT_DELAY`), with minimum 3.0 s for `arxiv`, `dblp`, `zenodo` (`SOURCE_MIN_DELAY`, line 55); one concurrent call per source.

### Registry (`registry.py`)

```python
@dataclass(frozen=True)
class SourceSpec: name, target, extras=(), pip_extra=None,
                  capabilities=frozenset({CAP_SEARCH}), credential_kwargs=()
def register_source(spec: SourceSpec, *, replace: bool = False) -> None
def get_source_spec(name: str) -> SourceSpec
def available_sources(*, installed_only: bool = False) -> list[str]
def source_capabilities(name: str) -> frozenset[str]
def load_source(name: str, /, **kwargs: Any) -> Any
def load_entry_point_sources(group: str = "pyeuropepmc.sources") -> None
# query_translation.py
def translate_query(query: str, source: str) -> str
```

### Built-in sources

| Name | Class (`features/...`) | Constructor defaults | Capabilities |
|---|---|---|---|
| `europepmc` | `literature/adapters.py:650 EuropePMCLiteratureAdapter` | `search_client=None, rate_limit_delay=1.0, timeout=15` | search, get_paper, fulltext, date_filter |
| `pubmed` | `search/sources/pubmed.py PubMedClient` | `rate_limit_delay=0.35, timeout=15, cache_config=None, email=None, tool_name="pyeuropepmc"` | search, get_paper, date_filter |
| `arxiv` | `sources/arxiv.py ArxivClient` | `rate_limit_delay=3.0, timeout=30, cache_config=None` | search, get_paper |
| `biorxiv` | `sources/biorxiv.py BioRxivClient` | `rate_limit_delay=1.0, timeout=60, cache_config=None, max_pages=20` | search, get_paper, date_filter |
| `medrxiv` | `sources/biorxiv.py MedRxivClient` | `rate_limit_delay=1.0, timeout=60, cache_config=None, max_pages=20` | search, get_paper, date_filter |
| `clinicaltrials` | `sources/clinicaltrials.py ClinicalTrialsClient` | `rate_limit_delay=0.5, timeout=30, cache_config=None` | search, get_paper |
| `semantic_scholar` | `literature/adapters.py:47 SemanticScholarLiteratureAdapter` | `enrichment_client=None, api_key=None, rate_limit_delay=1.2, timeout=15` | search, get_paper, citations |
| `openalex` | `literature/adapters.py:338 OpenAlexLiteratureAdapter` | `enrichment_client=None, rate_limit_delay=1.0, timeout=15, cache_config=None, email=None` | search, get_paper, citations, date_filter |
| `zenodo` | `sources/zenodo.py ZenodoClient` | `rate_limit_delay=3.0, timeout=30, **kwargs` | search, get_paper |
| `doaj` | `sources/doaj.py DOAJClient` | `rate_limit_delay=1.0, timeout=30, **kwargs` | search, get_paper |
| `dblp` | `sources/dblp.py DBLPClient` | `rate_limit_delay=3.0, timeout=30, **kwargs` | search |
| `hal` | `sources/hal.py HALClient` | `rate_limit_delay=1.0, timeout=30, **kwargs` | search, get_paper |
| `core` | `sources/core.py COREClient` | `api_key=None, rate_limit_delay=1.0, timeout=30, **kwargs` | search, get_paper, fulltext |

`semantic_scholar` needs the `semanticscholar` extra. `core` reads `CORE_API_KEY`.

### Client base (`search/base.py:28`)

```python
class BaseLiteratureClient(BaseHTTPClient, ABC):
    def __init__(self, base_url: str, rate_limit_delay: float = 1.0, timeout: int = 15,
                 cache_config: CacheConfig | None = None, user_agent: str | None = None,
                 api_key_missing: bool = False) -> None
    @abstractmethod
    def search(self, query: str, limit: int = 25, sort: str | None = None,
               **kwargs: Any) -> list[LiteratureResult]
    @abstractmethod
    def get_paper(self, identifier: str, **kwargs: Any) -> LiteratureResult | None
    def search_and_normalize(...) / get_paper_and_normalize(...)
```

### Merger (`features/enrich/merger.py`)

```python
class LiteratureMerger:                                     # line 1254
    def __init__(self, config: DedupConfig | None = None) -> None
    def merge_results(self, results_list: list[list[dict[str, Any]]]
                      ) -> tuple[list[dict[str, Any]], MergeReport]
    def merge(self, papers: list[dict[str, Any]]) -> list[dict[str, Any]]

@dataclass
class DedupConfig:
    mode: DedupMode = DedupMode.BALANCED
    fuzzy_threshold: float | None = None
    year_window: int = 2
    remove_retracted: bool = True
    source_priority: dict[str, int] | None = None
    field_preferences: dict[str, dict[str, str]] | None = None
    require_author_overlap: bool | None = None
    require_journal_overlap: bool | None = None
    keep_provenance: bool = True
    use_identifier_dedup: bool = True
    strict_identifier_conflicts: bool = False
    prefer_open_access: bool = True
    filter_non_papers: bool = True
    persist_dedup_ids: bool = True
```

Also public: `MatchLevel`, `DedupMode`, `MergeRecord`, `MergeReport` (`duplicates_removed`, `dedup_rate`, `summary()`), `PaperMatcher`, `deduplicate_by_identifier/pmid/doi/title/hash`.

## Inputs and outputs

`LiteratureResult` (`models/literature.py`, pydantic):

| Field | Type |
|---|---|
| `doi` (lower-cased), `pmid`, `pmcid`, `title`, `journal`, `abstract` | `str | None` |
| `authors` | `list[Author] | None` |
| `publication_year`, `citation_count` | `int | None` |
| `source`, `source_id` | `str`, required |
| `extra_metadata`, `semantic_scholar_data`, `openalex_data`, `pubmed_data` | `dict | None` |

`Author`: `name` ("Last, First"), `orcid`, `affiliation`, `institution`, `position`. `LiteratureSearchResponse`: `results, total_results, page, page_size, query`.

`UnifiedSearch.search` flow: translate the query per source, call each `client.search`, `model_dump()`, `merge_results`, validate back to `LiteratureResult`. `report.metadata` holds `primary_source`, `primary_records`, `added_by_source`, and with `diagnostics=True` `source_status`; records then carry `matched_sources`. The primary source is asked for `limit * primary_limit_factor` records.

`translate_query` passes queries through for `europepmc`, `pubmed`, `clinicaltrials` (`query_translation.py:37`).

Source priority used in field merging: europepmc 110, pubmed 100, crossref 90, openalex 80, semanticscholar 70, icite 65, unpaywall 60, arxiv 50, core 45, doaj 40, hal 40, zenodo 35, dblp 30, clinicaltrials 30, unknown 10; the primary source is raised to the top.

## Invariants and error behaviour

- Sources run in a `ThreadPoolExecutor`; a `BoundedSemaphore` per source limits concurrent calls. One failing source does not fail the call. A client that swallowed an error and returned nothing (`last_error`) is counted as failed.
- Clients are created on first use; a failed creation is reported, not retried.
- `BaseLiteratureClient._make_request`: 3 attempts, 429 backoff (`Retry-After`, else `2**attempt * max(1.0, rate_limit_delay * 3)` without an API key and `2**attempt * max(1.0, rate_limit_delay)` with one; each sleep at most 60 s and the remaining deadline), deadline `max(timeout*4, 30)` s; 404 returns `None`; invalid JSON returns `None` and sets `last_error`; other HTTP errors raise `APIClientError` (status code mapped, else `API001`); connection `NET001`, timeout `NET002`, exhausted `RETRY001`. The session also retries 500, 502, 503, 504 ([core.md](core.md)).
- Title similarity thresholds: `BALANCED` 0.90, `FOCUSED` 0.80, `RELAXED` 0.95. Author overlap is required for `BALANCED` and `RELAXED`, journal overlap for `RELAXED`.
- `load_source` drops constructor keywords the class does not accept.

## Limits and measured figures

No measured figure.

## Tests

`tests/features/search/unit/`, `tests/features/literature/unit/` (`test_adapters.py`, `test_europepmc_adapter.py`, `test_pubmed_*.py`, `test_merger.py`, `test_cord19_dedup.py`, `test_semantic_scholar_rate_limit.py`), `tests/features/enrich/unit/test_merger.py`, `tests/models/test_literature_model.py`. Live-service tests: `tests/integration/test_real_*.py` (`integration`), `tests/features/literature/functional/` and `tests/features/search/functional/` (`functional`); excluded by default.

## Known gaps on main

- `load_entry_point_sources` (`registry.py:180`) has no caller in the package, so entry points in `pyeuropepmc.sources` are not loaded unless the application calls it. `docs/development/README.md` says sources can register through that group.
- `dblp` has `search` only.

See ARCHITECTURE.md, section [2.8 Partial or broken on main](../ARCHITECTURE.md#28-partial-or-broken-on-main).
