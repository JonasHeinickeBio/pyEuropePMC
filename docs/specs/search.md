# Europe PMC search

Status: as built (main d90f3da1)

Source paths (under `src/pyeuropepmc/features/literature/`): `search.py`, `search_parser.py`, `query_builder.py`, `query.py`, `pagination.py`, `filters.py`, `normalization.py`; `features/review/mesh.py`, `features/review/pico.py`

Back to [ARCHITECTURE.md](../ARCHITECTURE.md) and the [spec index](README.md).

## Purpose

Search of Europe PMC publications (`search` and `searchPOST` REST endpoints), with cursor paging, response parsing, a query builder and client-side filters.

## Public interface

### SearchClient (`search.py:17`, subclass of `core.base.BaseAPIClient`)

`serialize_requests = True`.

```python
def __init__(self, rate_limit_delay: float = 1.0, cache_config: CacheConfig | None = None) -> None
def search(self, query: str, **kwargs: Any) -> dict[str, Any] | str
def search_post(self, query: str, **kwargs: Any) -> dict[str, Any] | str
def search_all(self, query: str, page_size: int = 100, max_results: int | None = None,
               **kwargs: Any) -> list[dict[str, Any]]
def fetch_all_pages(self, query: str, page_size: int = 100, max_results: int | None = None,
                    **kwargs: Any) -> list[dict[str, Any]]          # deprecated, calls search_all
def interactive_search(self, query: str, **kwargs: Any) -> list[dict[str, Any]]
def search_and_parse(self, query: str, format: str = "json", **kwargs: Any) -> list[dict[str, Any]]
def get_hit_count(self, query: str, **kwargs: Any) -> int
def search_ids_only(self, query: str, **kwargs: Any) -> list[str]
@staticmethod
def validate_query(query: str) -> bool
def export_results(self, results: list[dict[str, Any]], format: str = "dataframe",
                   path: str | None = None, **kwargs: Any) -> Any
def clear_cache(self) -> bool
def get_cache_stats(self) -> dict[str, Any]
def get_cache_health(self) -> dict[str, Any]
def invalidate_search_cache(self, pattern: str = "*:search*") -> int
def close(self) -> None
```

### Parser and pagination

```python
class EuropePMCParser:                       # search_parser.py:29, static methods
    parse_csv(csv_str: str) -> list[dict[str, Any]]
    parse_json(data: Any) -> list[dict[str, str | list[str]]]
    parse_xml(xml_str: str) -> list[dict[str, str | list[str]]]
    parse_dc(dc_str: str) -> list[dict[str, str | list[str]]]
    parse_affiliation_string(affiliation_text: str) -> InstitutionEntity
    create_paper_entity_from_result(result) -> tuple[PaperEntity, dict[str, Any]]
    parse_search_results_with_entities(search_results) -> list[dict[str, Any]]

class PaginationState                        # pagination.py:18, dataclass
class PaginationCheckpoint:
    def __init__(self, cache_backend: Any, checkpoint_prefix: str = "pagination:checkpoint")
    save(state) / load(query) / delete(query) / exists(query)
class CursorPaginator:
    def __init__(self, query: str, page_size: int = 25,
                 checkpoint_manager: PaginationCheckpoint | None = None, resume: bool = True)
    update_progress(results, cursor=None, total_count=None) / get_state() / is_complete() / reset()
```

### QueryBuilder (`query_builder.py:323`)

```python
def __init__(self, validate: bool = False) -> None
keyword(term, field=None)   field(field_name, value, escape=True, transform=None)
date_range(start_year=None, end_year=None, start_date=None, end_date=None)
citation_count(min_count=None, max_count=None)
pmcid(pmcid)   source(source)   accession_type(accession_type)
cites(article_id, source="med")
and_()  or_()  not_()  group(builder)  raw(query_string)
def build(self, validate: bool = True) -> str
@classmethod from_string(query_string: str, platform: str = "pubmed", validate: bool = False)
@classmethod from_file(file_path: str, validate: bool = False)
save(file_path, platform="pubmed", authors=None, record_info=None, date_info=None,
     database=None, include_generic=False) -> None
translate(target_platform: str) -> str
to_query_object(platform: str = "pubmed") -> Any
evaluate(records, platform="pubmed") -> dict[str, float]
log_to_search(search_log, database="Europe PMC", filters=None, results_returned=None,
              notes=None, raw_results=None, raw_results_dir=None, platform=None,
              export_path=None) -> None

def get_available_fields(api_url: str | None = None) -> list[str]
def get_field_info(field: str) -> tuple[str, str]
def validate_field_coverage(verbose: bool = False) -> dict[str, Any]
```

### Filters (`filters.py`)

```python
def filter_pmc_papers(papers: list[dict[str, Any]], min_citations: int = 0,
    min_pub_year: int = 2000, max_pub_year: int | None = None,
    allowed_types: tuple[str, ...] = ("Review", "Clinical Trial", "Journal Article",
        "Case Reports", "research-article", "Systematic Review", "review-article",
        "Editorial", "Abstract", "Observational Study"),
    open_access: str | None = "Y", required_mesh: set[str] | None = None,
    required_keywords: set[str] | None = None,
    required_abstract_terms: set[str] | None = None) -> list[dict[str, Any]]
def filter_pmc_papers_or(...)   # same parameters and defaults
```

### Query helpers (`features/review/`)

```python
class MeSHExpander:                                        # mesh.py:78
    def __init__(self, use_api: bool = False, max_suggestions: int = 5) -> None
    def expand(self, query: str) -> MeSHExpansionResult
expand_with_mesh(query, use_api=False) / suggest_mesh_terms(term, max_suggestions=5, use_api=False)
lookup_mesh_descriptor(mesh_heading) / translate_to_mesh(terms, use_api=False)

class PICOParser:                                          # pico.py:161
    def __init__(self, patterns: dict[str, re.Pattern[str]] | None = None) -> None
    def parse(self, question: str) -> PICOElements
class PICOSDecomposer(PICOParser) / PICOTDecomposer(PICOParser) / SPIDERDecomposer
pico_decompose(question) -> PICOElements
pico_to_query(pico, use_boolean=True) -> str / pico_to_pubmed_query(pico, use_mesh=True) -> str
```

MeSH API calls (`use_api=True`, `lookup_mesh_descriptor`) go to `id.nlm.nih.gov/mesh` with `requests.get` and a 5 s timeout (`mesh.py:216,317`).

## Inputs and outputs

`search` and `search_post` parameters (`_extract_search_params`, `search.py:86`):

| Key | Default | Note |
|---|---|---|
| `query` | required | |
| `page_size` / `pageSize` | 25 | 1 to 1000; `page_size` wins |
| `resultType` | `"lite"` | `idlist`, `lite`, `core` |
| `synonym` | `False` | sent as `"FALSE"`/`"TRUE"` |
| `format` | `"json"` | accepted: `json, xml, dc, lite, idlist` |
| `cursorMark` | `"*"` | |
| `sort` | `""` | |
| other keywords | passed through | |

- Return: the parsed JSON dict (`hitCount`, `nextCursorMark`, `resultList.result`) for `json`, otherwise the response text.
- `search_all` clamps `page_size` to 1..1000, returns `[]` for `max_results <= 0`, and stops on an empty page or a missing or unchanged cursor. A page shorter than requested does not end the loop.
- `validate_query` rejects non-strings, fewer than 2 characters, an odd number of `"`, and more than 30 % special characters.
- `export_results` formats: `dataframe, csv, excel, json, markdown`; other values raise `ValueError`.

## Invariants and error behaviour

| Situation | Exception |
|---|---|
| Invalid query (`search`) | `SearchError(SEARCH001)` |
| `page_size` out of range | `SearchError(SEARCH002)` |
| Unsupported `format` | `SearchError(SEARCH004)` |
| Body is not valid JSON | `SearchError(SEARCH003)` |
| Hit count missing in `interactive_search` | `SearchError(SEARCH005)` |
| Parsed format does not match response type | `ParsingError(PARSE001 / PARSE004)` |
| HTTP or transport failure in `search` | `SearchError(NET001)`, original `APIClientError` as `__cause__` |

- Retries, timeout (15 s) and post-request delay (1.0 s) come from the base client; see [core.md](core.md). Requests of one client are serialised.
- `search_all` raises if a later page fails; it does not return a partial list.
- Caching is off unless `cache_config` is given. Keys are built by `CacheBackend._normalize_key("search" | "search_post", **params)`; `set` passes only a tag, so the entry lives for `CacheConfig.ttl`. Cache read and write errors are logged and ignored.

## Limits and measured figures

Page size 1 to 1000 per request. No measured figure.

## Tests

`tests/features/search/unit/` (`test_search_*.py`, `test_interactive_search.py`), `tests/features/search/real_data/`, `tests/features/literature/` (`test_search_parser.py`, `test_pagination*.py`, `unit/test_query_builder.py`, `unit/test_query_load_save_translate.py`), `tests/filters/`, `tests/features/review/unit/`, `tests/test_client_caching.py`. Tests under `functional/` are marked `functional` and excluded by default.

## Known gaps on main

- HTTP error codes are lost: `_get` raises `APIClientError`, which `_make_request` catches in `except Exception` (`search.py:171-174`) and turns into `SearchError(NET001)` for every status. `_handle_http_error` is not reached through `_get`. Read from code, not run.
- `_make_request` accepts `lite` and `idlist` as `format` values (`search.py:147`) although they are `resultType` values.
- The 300 s `SEARCH` TTL in `cache/cache.py` is not applied: `search.py:317` calls `set` without `data_type`.
- `search()` docstring names `EuropePMCError`; the code raises `SearchError`.

See ARCHITECTURE.md, section [2.8 Partial or broken on main](../ARCHITECTURE.md#28-partial-or-broken-on-main).
