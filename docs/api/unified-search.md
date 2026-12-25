# UnifiedSearch

`UnifiedSearch` sends one query to several literature sources in parallel and merges duplicate records. This page lists the interface; [Multi-source search](../features/multi-source-search.md) describes the sources, query translation, sorting, rate limits and the status records in detail.

```python
from pyeuropepmc import UnifiedSearch  # also pyeuropepmc.features.search
```

## Constructor

`UnifiedSearch(sources=None, dedup_mode=DedupMode.BALANCED, timeout=30, rate_limit_delay=None, api_key=None, max_workers=None, translate=True, credentials=None, primary=..., primary_limit_factor=2.0, rate_limits=None, source_concurrency=1)`

All parameters are described in [the parameter table](../features/multi-source-search.md#unifiedsearch). `sources=None` means `["europepmc", "pubmed", "arxiv"]`.

The `semantic_scholar` source needs `pip install "pyeuropepmc[semanticscholar]"`. The other sources are part of the base install; `core` also needs a CORE API key.

## Methods and return types

| Member | Returns |
|---|---|
| `search(query, limit=25, sort=None, sources=None, diagnostics=False, **kwargs)` | `tuple[list[LiteratureResult], MergeReport]`, merged and deduplicated |
| `search_all(query, limit=25, **kwargs)` | `tuple[dict[str, list[LiteratureResult]], dict[str, str]]`: records and error messages per source |
| `delay_for(source)` | Seconds between requests to that source |
| `limits` | `{source: {"rate_limit_delay", "max_concurrency"}}` |
| `available_sources` | Names of all registered sources |
| `close()` | Closes the source clients; also done on leaving a `with` block |

[`LiteratureResult`](../features/multi-source-search.md#literatureresult) is a Pydantic model; [`MergeReport`](../features/dedup.md#mergereport) describes what was merged and, in `metadata`, what each source returned.

## Workflow

```mermaid
flowchart LR
    query[Query] --> translate[Translate per source]
    translate --> run[Query the sources in parallel]
    run -->|a source fails| error[Recorded in metadata source_errors]
    run --> merge[LiteratureMerger removes duplicates]
    merge --> result[records and MergeReport]
```

## Examples

Inspecting the limits sends no request:

```python
from pyeuropepmc import UnifiedSearch

with UnifiedSearch(sources=["europepmc", "arxiv"], rate_limits={"europepmc": 0.5}) as searcher:
    print(searcher.limits)
```

```python
# Needs network access.
from pyeuropepmc import UnifiedSearch

with UnifiedSearch(sources=["europepmc", "pubmed"]) as searcher:
    records, report = searcher.search("long COVID biomarkers", limit=10, diagnostics=True)

for record in records[:5]:
    print(record.title, record.doi, record.matched_sources)
for name, row in report.metadata["source_status"].items():
    print(name, row["status"], row["records"])
```

## Errors and rate limits

- The constructor raises `ValueError` for an unknown source, a `primary` outside `sources`, a negative delay, or a `rate_limits` or `source_concurrency` entry that does not fit. `search()` raises `ValueError` for an unknown name in `sources`.
- A source that fails does not raise. Its message is in `report.metadata["source_errors"]`, and with `diagnostics=True` its status is `error`, `rate_limited` or `unavailable`. Check these before treating a result set as complete.
- Delays, concurrency and retries are described in [Rate limits](../features/multi-source-search.md#rate-limits).
