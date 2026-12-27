# Core

Status: as built (main d90f3da1)

Source paths (under `src/pyeuropepmc/`): `core/base.py`, `core/exceptions.py`, `core/error_codes.py`, `core/network.py`, `core/retry_after.py`, `core/xml_parsing.py`, `features/common/base.py`, `__init__.py`, `_lazy.py`, `_optional_imports.py`, `_useragent.py`, `utils/env_loader.py`, `utils/dependencies.py`

Back to [ARCHITECTURE.md](../ARCHITECTURE.md) and the [spec index](README.md).

## Purpose

Shared HTTP, error, logging and configuration code. Europe PMC clients build on `core.base.BaseAPIClient`; clients for other services build on `features.common.base.BaseHTTPClient`, except `UnpaywallClient`, which builds on `core.base.BaseAPIClient`.

## Public interface

### Europe PMC base client (`core/base.py:100`)

```python
class BaseAPIClient:
    BASE_URL: str = "https://www.ebi.ac.uk/europepmc/webservices/rest/"
    DEFAULT_TIMEOUT: int = 15
    serialize_requests: bool = False

    def __init__(self, rate_limit_delay: float = 1.0) -> None
    def close(self) -> None
    @property
    def is_closed(self) -> bool
    # context manager; subclasses use:
    def _get(self, endpoint: str, params: dict[str, Any] | None = None,
             stream: bool = False, timeout: float | None = None) -> requests.Response
    def _post(self, endpoint: str, data: dict[str, Any],
              headers: dict[str, str] | None = None) -> requests.Response
```

Module constants: `RETRYABLE_STATUS_CODES = frozenset({408, 425, 429, 500, 502, 503, 504})`, `RETRY_AFTER_MAX_WAIT: float = 30.0`.

### Base client for other services (`features/common/base.py:29`)

```python
class BaseHTTPClient:
    def __init__(self, base_url: str, rate_limit_delay: float = 1.0, timeout: int = 15,
                 cache_config: CacheConfig | None = None, user_agent: str | None = None,
                 api_key_missing: bool = False) -> None
    def close(self) -> None
    # context manager; subclasses use _wait_turn() and _set_email_header(email, header="mailto")

BaseAPIClient = BaseHTTPClient  # alias, unrelated to core.base.BaseAPIClient
```

### Network, Retry-After, XML

```python
# core/network.py
def enabled() -> bool
def happy_eyeballs_connect(address: tuple[str, int], timeout: Any = _DEFAULT_TIMEOUT,
                           source_address: tuple[str, int] | None = None,
                           socket_options: list[tuple[int, int, int]] | None = None, *,
                           stagger: float | None = None, resolve: Any = None,
                           clock: Any = None) -> socket.socket
class HappyEyeballsAdapter(HTTPAdapter)
def mount(session: requests.Session, **adapter_kwargs: Any) -> requests.Session
def new_session(**adapter_kwargs: Any) -> requests.Session

# core/retry_after.py
def parse_retry_after(value: str | None, now: datetime.datetime | None = None) -> float | None
def retry_after_of(exc: BaseException) -> float | None

# core/xml_parsing.py
def parse_xml(xml_content: str | bytes, *, what: str = "The XML") -> ET.Element
def is_refused(error: ParsingError) -> bool

# _useragent.py
def package_version() -> str
def get_user_agent(email: str | None = None) -> str
```

### Exceptions (`core/exceptions.py`)

```python
class PyEuropePMCError(Exception):
    def __init__(self, error_code: ErrorCodes | None = None, context: dict[str, Any] | None = None,
                 message: str | None = None, endpoint: str | None = None,
                 status_code: int | None = None) -> None
EuropePMCError = PyEuropePMCError  # alias

def create_error_from_response(status_code: int, endpoint: str | None = None,
                               error_code: ErrorCodes | None = None,
                               context: dict[str, Any] | None = None,
                               message: str | None = None) -> PyEuropePMCError
```

Subclasses take `(error_code, context, message, endpoint, status_code)` plus the keywords below, all defaulting to `None`. `APIError`, `FileError` and `ModelError` differ as shown.

| Class | Parent | Extra keywords | Line |
|---|---|---|---|
| `APIClientError` | `PyEuropePMCError` | none | 348 |
| `SearchError` | `PyEuropePMCError` | `query, search_type, page, page_size` | 381 |
| `FullTextError` | `PyEuropePMCError` | `pmcid, format_type, operation, doi` | 438 |
| `ParsingError` | `PyEuropePMCError` | `data_type, parser_type, line_number, original_data` | 495 |
| `ValidationError` | `PyEuropePMCError` | `field_name, expected_type, actual_value, min_value, max_value, allowed_values` | 555 |
| `ConfigurationError` | `PyEuropePMCError` | `config_key, config_section, env_var, required_dependency` | 623 |
| `RateLimitError` | `APIClientError` | `retry_after: int` | 680 |
| `QueryBuilderError` | `PyEuropePMCError` | `query_part, position, expected` | 721 |
| `UnpaywallError` | `PyEuropePMCError` | `doi, unpaywall_url` | 773 |
| `ClientError` | `PyEuropePMCError` | `client_type, config_keys` | 819 |
| `APIError` | `PyEuropePMCError` | no `status_code`; `request_id, response_status` | 865 |
| `FileError` | `PyEuropePMCError` | no `endpoint`/`status_code`; `file_path, operation, file_size` | 912 |
| `ModelError` | `PyEuropePMCError` | no `endpoint`/`status_code`; `model_type, field_name, expected_type, actual_value` | 960 |

### Error codes (`core/error_codes.py`)

`ErrorCodes(Enum)`; each value equals its name.

| Prefix | Codes |
|---|---|
| NET | 001-007 |
| HTTP | 400, 401, 403-408, 410, 413-416, 429, 500-504 |
| AUTH | 401, 403 |
| RATE / RETRY | RATE429, RETRY001, RETRY002 |
| SEARCH | 001-010 |
| FULL | 001-016 |
| PARSE | 001-005 |
| VALID | 001-007 |
| CONFIG | 001-003 |
| QUERY | 001-004 |
| UNPAY | 001-002 |
| CLIENT | 001-003 |
| API | 001-004 |
| FILE | 001-004 |
| MODEL | 001-005 |
| AVAIL | 001-003 |
| LICENSE | 001-002 |
| GENERIC | 001-007 |

```python
def error_code_for_status(status_code: object) -> ErrorCodes | None
def get_error_message(error_code: ErrorCodes | str, include_help_link: bool = False) -> str
ERROR_DOCS_URL = "https://jonasheinickebio.github.io/pyEuropePMC/reference/error-codes"
```

`HTTP_STATUS_ERROR_CODES` (line 469) maps 400, 401 (to `AUTH401`), 403-408, 410, 413-416, 429 (to `RATE429`) and 500-504 to the matching code. The user reference is [error-codes.md](../reference/error-codes.md).

### Package exports, lazy loading, optional imports

`pyeuropepmc.__init__` imports eagerly: the cache classes, `BaseAPIClient`, `normalize_query_params`, the exception classes `APIClientError, ClientError, FileError, FullTextError, ModelError, UnpaywallError` and the alias `EuropePMCError`, `configure_logging`. All other public names are resolved on first attribute access through the `_LAZY` table. `Client` and `Parser` are aliases for `SearchClient` and `EuropePMCParser`. `create_app` is listed as optional. `__version__` is `"4.8.2"`.

```python
def configure_logging(level: int = logging.INFO,
                      format: str = "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
                      datefmt: str = "%Y-%m-%d %H:%M:%S") -> None

# _lazy.py
def lazy_module(package_name: str, attr_map: dict[str, str], *, eager: Iterable[str] = (),
                optional: dict[str, str] | None = None
                ) -> tuple[Callable[[str], Any], Callable[[], list[str]], list[str]]

# _optional_imports.py
class OptionalDependencyError(ImportError):
    def __init__(self, package: str, feature: str, install_command: str | None = None)
def check_dependencies(packages: list[str], feature: str, install_group: str | None = None,
                       extra_message: str | None = None) -> bool
def is_package_available(package: str) -> bool
def import_optional(package: str, feature: str, install_group: str | None = None) -> Any
```

`DEPENDENCY_GROUPS` (extra to import names) and `FEATURE_TO_GROUP` (feature label to extra) live in `_optional_imports.py`. `is_package_available` imports the package to test for it.

### Environment loading

```python
def load_env(overwrite: bool = False) -> bool   # utils/env_loader.py:57
```

It loads the first `.env` found in the working directory, then its parents, then `~/.config/pyeuropepmc/`. Existing variables are kept unless `overwrite=True`; an empty value removes the variable. It runs once per process. The CLI calls it (`cli/__init__.py:31`); importing the library or the MCP server module does not.

## Configuration and environment keys

There is no global configuration file.

| Variable | Read by | Default |
|---|---|---|
| `PYEUROPEPMC_HAPPY_EYEBALLS` | `core/network.py:73` | on; `0`, `false`, `off`, `no` turn it off |
| `UNPAYWALL_EMAIL`, `CROSSREF_EMAIL` | `features/enrich/config.py:119-120`, `features/fulltext/fulltext_client.py:545`, `mcp/server.py:354` | unset |
| `DATACITE_EMAIL`, `OPENALEX_EMAIL`, `ROR_EMAIL`, `ROR_CLIENT_ID` | `features/enrich/config.py:121-127` | unset |
| `SEMANTIC_SCHOLAR_API_KEY` | enrichment config, `semantic_scholar.py:84`, `oa_pdf.py:181` | unset |
| `CORE_API_KEY` | `features/search/sources/core.py:52` | unset |
| `ZOTERO_LIBRARY_ID`, `ZOTERO_API_KEY`, `ZOTERO_LOCAL` | `features/bibliography/zotero.py:65-68` | unset |
| `OPENAI_API_KEY`, `OPENAI_MODEL`, `OPENAI_BASE_URL` | `agentic/llm_client.py:101-105` | model `gpt-4o-mini` |
| `HUGGINGFACE_API_KEY`, `HF_TOKEN` | `benchmark/dataset.py:362` | unset |
| `PYEUROPEPMC_UI_SECRET_KEY`, `PYEUROPEPMC_UI_DEBUG` | `ui/app.py:96,477` | random key; debug off |
| `PYEUROPEPMC_MCP_*` | see [mcp-server.md](mcp-server.md) | |

## Inputs and outputs

- `_get` / `_post` take an endpoint appended to `BASE_URL` and return the `requests.Response`.
- `str(error)` is `"[CODE] message"`. The message comes from the code's template formatted with `context`, or from `message=`.
- The `APIClientError` context from `_get`/`_post` holds `url`, then `status_code`, `endpoint`, `retry_after` (when sent) for HTTP errors, or `error` for transport errors; POST adds `method`.
- User-Agent: `pyeuropepmc/<version> (https://github.com/JonasHeinickeBio/pyEuropePMC[; mailto:<email>])`.

## Invariants and error behaviour

| Behaviour | `core.base.BaseAPIClient` | `BaseHTTPClient` |
|---|---|---|
| Retries | `backoff`, `max_tries=5` (`core/base.py:92`) on `ConnectionError`, `Timeout`, `HTTPError` with a retryable status | urllib3 `Retry(total=3, status_forcelist=[500,502,503,504], backoff_factor=1)` (`features/common/base.py:112`) |
| Backoff | 1, 2, 4, 8 s or `Retry-After`; no jitter; gives up if `Retry-After` > 30 s (`core/base.py:33`) | `Retry-After` ignored by urllib3; 429 handled by subclasses |
| Rate limit | sleeps `rate_limit_delay` (1.0 s) after each GET/POST, success or not (`core/base.py:202`) | `_wait_turn()` reserves slots `rate_limit_delay` apart under a lock; first request does not wait |
| Timeout | 15 s (`core/base.py:102`) | 15 s constructor default |
| Concurrency | GET serialised per client only if `serialize_requests` | no request lock |

- A closed client raises `APIClientError(FULL007)`.
- HTTP failures raise `APIClientError` with `error_code_for_status(status)`, else `NET001`; transport failures raise `NET001`.
- `PyEuropePMCError` raises `ValueError` if neither `error_code` nor `message` is given.
- `parse_xml` uses defusedxml: `ParsingError(PARSE005)` for a document declaring an entity, `PARSE002` for malformed XML.
- Happy-eyeballs connect (RFC 8305) staggers address attempts by 0.25 s (`STAGGER_SECONDS`).
- `Retry-After` accepts seconds or an HTTP date; empty, negative, invalid or past values count as absent; capped at one year.
- Logging: the `pyeuropepmc` logger gets a `NullHandler` (`core/base.py:24`). `configure_logging` calls `logging.basicConfig`, which configures the root logger.

## Limits and measured figures

No measured figure.

## Tests

`tests/base/`, `tests/core/`, `tests/exceptions/`, `tests/utils/test_dependencies.py`, `tests/test_lightweight_import.py`, `tests/test_main.py`, `tests/security/test_hostile_xml.py`. Unmarked tests are marked `unit` by `tests/conftest.py`. No test file is named for `env_loader` or `_useragent`.

## Known gaps on main

- `SearchError` is not a subclass of `APIClientError` (`core/exceptions.py:381`), and `SearchClient` re-wraps the base client's `APIClientError` (see [search.md](search.md)).
- Two base classes with different retry and rate-limit behaviour; the second is also exported as `BaseAPIClient` (end of `features/common/base.py`).
- `configure_logging` configures the root logger although its docstring refers to pyeuropepmc modules (`__init__.py`).

See ARCHITECTURE.md, section [2.8 Partial or broken on main](../ARCHITECTURE.md#28-partial-or-broken-on-main).
