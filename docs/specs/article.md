# Article client

Status: as built (main d90f3da1)

Source path: `src/pyeuropepmc/features/literature/article.py`

Back to [ARCHITECTURE.md](../ARCHITECTURE.md) and the [spec index](README.md).

## Purpose

Per-article endpoints of the Europe PMC REST API: details, citations, references, links, supplementary files, and a related-article search built from MeSH headings or keywords.

## Public interface

`ArticleClient` (`article.py:83`) subclasses `core.base.BaseAPIClient`.

```python
def __init__(self, rate_limit_delay: float = 1.0, cache_config: CacheConfig | None = None) -> None
def get_article_details(self, source: str, article_id: str, result_type: str = "core",
                        format: str = "json", **kwargs: Any) -> dict[str, Any]
def get_citations(self, source: str, article_id: str, page: int = 1, page_size: int = 25,
                  format: str = "json", callback: str | None = None, **kwargs: Any) -> dict[str, Any]
def get_references(self, source: str, article_id: str, page: int = 1, page_size: int = 25,
                   format: str = "json", callback: str | None = None, **kwargs: Any) -> dict[str, Any]
def get_citation_count(self, source: str, article_id: str, **kwargs: Any) -> int
def get_reference_count(self, source: str, article_id: str, **kwargs: Any) -> int
def get_related_articles(self, source: str, article_id: str, basis: str = "auto",
                         match: str = "any", max_terms: int = 3, terms: list[str] | None = None,
                         page_size: int = 25, cursor_mark: str = "*", result_type: str = "lite",
                         sort: str = "", **kwargs: Any) -> dict[str, Any]
def get_database_links(self, source: str, article_id: str, page: int = 1, page_size: int = 25,
                       format: str = "json", callback: str | None = None,
                       **kwargs: Any) -> dict[str, Any]
def get_supplementary_files(self, article_id: str, include_inline_image: bool = True,
                            **kwargs: Any) -> bytes
def get_lab_links(self, source: str, article_id: str, provider_id: str | None = None,
                  format: str = "json", callback: str | None = None, **kwargs: Any) -> dict[str, Any]
def get_data_links(self, source: str, article_id: str, format: str = "json",
                   callback: str | None = None, **kwargs: Any) -> dict[str, Any]
def export_results(self, results: list[dict[str, Any]], format: str = "dataframe",
                   path: str | None = None, **kwargs: Any) -> Any
def get_cache_stats(self) -> dict[str, Any]
def get_cache_health(self) -> dict[str, Any]
def clear_cache(self) -> bool
def invalidate_article_cache(self, source: str | None = None, article_id: str | None = None) -> int
def close(self) -> None
```

## Inputs and outputs

- `source` is the three-letter source code (`MED`, `PMC`, `PPR`, ...); `article_id` is the identifier in that source.
- Endpoints are relative to the REST root, for example `article/{source}/{article_id}` and `{article_id}/supplementaryFiles`.
- JSON responses are returned as dicts. `format="xml"` or `"dc"` returns `{"xml_response": text}` or `{"dc_response": text}`; a `callback` returns `{"jsonp_response": text}`.
- `get_related_articles` returns `{"query", "terms", "hitCount", "nextCursorMark", "results"}`; with no usable terms `query` is `None`, `terms` empty and no search is made. `basis` is `auto`, `mesh` or `keywords`; `match` is `any` or `all`.
- `get_supplementary_files` returns the raw response bytes.

## Invariants and error behaviour

| Situation | Exception |
|---|---|
| Invalid source, id, `result_type`, `format`, `callback`, `basis`, `match` | `ValidationError` |
| `page_size` outside 1..1000, invalid `page` | `ValidationError(VALID001)` |
| `max_terms` outside 1..10 | `ValidationError(VALID001)` |
| Request failure | the `APIClientError` from the base client, unchanged |
| Any other failure while handling the response | `APIClientError(NET001)` |

- `callback` requires `format="json"`. Citations and references accept `json` and `xml` only.
- Retries, timeout and delay come from the base client ([core.md](core.md)). `serialize_requests` is `False`.
- Caching is off by default. The key is `kind:source:article_id:<sha256[:16] of the sent parameters>` (`article.py:59`); requests with a `callback` are not cached; entries live for `CacheConfig.ttl`. Cache errors are logged and ignored.

## Limits and measured figures

Page size 1 to 1000. No measured figure.

## Tests

`tests/article/unit/` (7 files), `tests/test_client_caching.py`, `tests/cache/test_client_cache_invalidation.py`.

## Known gaps on main

- No defect found specific to this client by reading; runtime behaviour not determined.
- Grants have a model (`models/grant.py`) but no client.

See ARCHITECTURE.md, section [2.8 Partial or broken on main](../ARCHITECTURE.md#28-partial-or-broken-on-main).
