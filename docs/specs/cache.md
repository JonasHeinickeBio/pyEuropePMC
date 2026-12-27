# Cache

Status: as built (main d90f3da1)

Source paths: `src/pyeuropepmc/cache/cache.py`, `src/pyeuropepmc/cache/__init__.py`

Back to [ARCHITECTURE.md](../ARCHITECTURE.md) and the [spec index](README.md). The downloaded-file cache of `FullTextClient` is separate; see [fulltext.md](fulltext.md).

## Purpose

Two-layer cache for API responses: in memory (`cachetools`) and optionally on disk (`diskcache`). Clients use it only when given a `CacheConfig` with `enabled=True`.

## Public interface

```python
class CacheDataType(Enum):  SEARCH="search", RECORD="record", FULLTEXT="fulltext", ERROR="error"
class CacheLayer(Enum):     L1="l1", L2="l2"

class CacheConfig:                                       # cache.py:162
    def __init__(self, enabled: bool = True, cache_dir: Path | None = None, ttl: int = 86400,
                 size_limit_mb: int = 500, eviction_policy: str = "least-recently-used",
                 enable_l2: bool = False, l2_size_limit_mb: int = 5000,
                 ttl_by_type: dict[CacheDataType, int] | None = None,
                 namespace_version: int = 1)
    def get_ttl(self, data_type: CacheDataType | None = None) -> int

class CacheBackend:                                      # cache.py:343
    def __init__(self, config: CacheConfig)
    def get(self, key: str, default: Any = None, layer: CacheLayer | None = None) -> Any
    def set(self, key: str, value: Any, expire: int | None = None, tag: str | None = None,
            data_type: CacheDataType | None = None, layer: CacheLayer | None = None) -> bool
    def delete(self, key: str, layer: CacheLayer | None = None) -> bool
    def clear(self, layer: CacheLayer | None = None) -> bool
    def evict(self, tag: str) -> int
    def normalize_query_key(self, query: str, prefix: str = "search", **params: Any) -> str
    def invalidate_pattern(self, pattern: str, layer: CacheLayer | None = None) -> int
    def invalidate_older_than(self, seconds: int) -> int
    def warm_cache(self, entries: dict[str, Any], ttl: int | None = None, tag: str | None = None) -> int
    def get_stats(self) -> dict[str, Any]
    def reset_stats(self) -> None
    def get_health(self) -> dict[str, Any]
    def get_keys(self, pattern: str | None = None, limit: int = 1000) -> list[str]
    def compact(self) -> bool
    def close(self) -> None

def cached(cache_backend: CacheBackend, key_prefix: str, ttl: int | None = None,
           tag: str | None = None, key_func: Callable[..., str] | None = None)
def normalize_query_params(params: dict[str, Any]) -> dict[str, Any]
```

## Inputs and outputs

| Item | Value |
|---|---|
| L1 | `cachetools.TLRUCache`, per `CacheBackend` instance, `min(size_limit_mb * 1024, 10000)` entries (`cache.py:471`) |
| L2 | `diskcache.Cache`, only with `enable_l2=True`; directory default `<tempdir>/pyeuropepmc_cache` |
| Key from `CacheBackend._normalize_key` (search, annotations, `normalize_query_key`) | `{data_type or "general"}:v{namespace_version}:{prefix}:{sha256[:16] of sorted normalised params}` |
| Other keys | article `kind:source:article_id:<hash>`; literature clients `url:params:response_format`; enrichment `url:params`; LLM `llm:generate:<hash>` |
| TTL in `set` | `expire`, else `get_ttl(data_type)` when a type is given, else `ttl` |
| Default TTLs | SEARCH 300 s, RECORD 86400 s, FULLTEXT 2592000 s, ERROR 30 s |

Reads go L1 then L2; an L2 hit is promoted to L1. Writes go to both layers.

### Who uses it

| Client | Default | TTL applied |
|---|---|---|
| `SearchClient`, `ArticleClient`, `AnnotationsClient` | off | `CacheConfig.ttl` (only a tag is passed to `set`) |
| `BaseLiteratureClient`, `BaseEnrichmentClient` | off | `CacheConfig.ttl` |
| `FullTextClient` | API cache off (file cache on) | see fulltext.md |
| `mappers/converters.py` | only when a backend is passed | by data type |
| `LLMClient` | on, L1 | SEARCH type (`agentic/llm_client.py:212`) |
| MCP server | search, article, annotations clients built with `enabled=True` | `CacheConfig.ttl` |

No environment variable switches caching.

## Invariants and error behaviour

- `ttl >= 0`, `size_limit_mb`, `l2_size_limit_mb`, `namespace_version >= 1`, all integers; `eviction_policy` one of `least-recently-stored`, `least-recently-used`, `least-frequently-used`, `none`. Violations raise `ConfigurationError(CONFIG001)`.
- L1 always evicts least-recently-used; `eviction_policy` applies to L2.
- A disabled cache returns `default` from `get` and `False` from `set`.
- Layer read and write errors are logged and counted in the statistics, not raised.
- A diskcache database without the required columns is migrated; a failed migration removes `cache.db`, its sidecar files and orphaned `.val` files, logs a warning and continues with a fresh database; no exception reaches the caller.
- A missing `cachetools` or `diskcache` disables the layer with a warning.

## Limits and measured figures

Entry limits and TTLs as above. No measured figure.

## Tests

`tests/cache/` (5 files), `tests/test_client_caching.py`, `tests/features/search/unit/test_search_caching.py`, `tests/article/unit/test_article_cache_keys.py`.

## Known gaps on main

- The 300 s SEARCH TTL is not applied by `SearchClient` (`features/literature/search.py:317` passes no `data_type`), so search results live for 24 h by default.
- `LLMClient` passes `data_type=SEARCH`, so by the TTL rule entries expire after 300 s although it is configured with a 24 h `ttl`. Read from code, not run.
- L1 sizing assumes about 1 KB per entry; the limit is an entry count, not bytes.

See ARCHITECTURE.md, section [2.8 Partial or broken on main](../ARCHITECTURE.md#28-partial-or-broken-on-main).
