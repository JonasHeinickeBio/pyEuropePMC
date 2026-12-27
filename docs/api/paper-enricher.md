# PaperEnricher

`PaperEnricher` looks a paper up in Europe PMC and other scholarly APIs and merges the answers into one record. This page lists the interface; the [enrichment guide](../guides/enrichment.md) describes the sources, every configuration option, the result keys and the merge rules.

```python
from pyeuropepmc import EnrichmentConfig, PaperEnricher
```

The enricher is part of the base install. The Semantic Scholar source needs `pip install "pyeuropepmc[enrichment]"`; without it that source is skipped.

## Constructor

`PaperEnricher(config, max_workers=None)`

| Parameter | Type | Default | Meaning |
|---|---|---|---|
| `config` | `EnrichmentConfig` | required | Which sources to use, their contact addresses and keys, cache and delay. See [Configuration](../guides/enrichment.md#configuration) |
| `max_workers` | `int` or `None` | `None` | Most source requests in flight across all calls; `None` means four per source, at least four |

## Methods and return types

| Method | Returns |
|---|---|
| `enrich_paper(identifier=None, save_responses=False, save_dir=None, *, only_sources=None, time_budget=None)` | `dict` for one paper; also accepts `doi=`, `pmid=` or `pmcid=` |
| `enrich_papers_batch(identifiers, save_responses=True, save_dir=None)` | `dict` of identifier to result, or to `{"error", "identifier"}` |
| `enrich_from_metadata_files(metadata_files)` | `dict` of file path to `{"original", "enriched", "merged"}`, or to `{"error"}`; each JSON file needs a `doi` or `pmcid` |
| `generate_enrichment_report(enrichment_result)` | `str` summary of one result |
| `close()` | Closes the source clients; also done on leaving a `with` block |

A result has `identifier`, `doi`, `pmid`, `sources`, `source_status`, one key per source and `merged`. `source_status` gives each source `ok`, `empty`, `error`, `timeout` or `skipped`. See [Result](../guides/enrichment.md#result).

## Workflow

```mermaid
flowchart TD
    id[DOI, PMID or PMCID] --> resolve[Look up the other IDs in Europe PMC]
    resolve --> sources[Query the enabled sources in parallel]
    sources --> merge[Merge the answers]
    merge -->|ROR enabled and authors found| ror[Look up institutions in ROR and merge again]
    merge --> result[Result dict]
    ror --> result
```

The ID lookup runs even when `enable_europepmc=False`.

## Examples

Building an enricher sends no request:

```python
from pyeuropepmc import EnrichmentConfig, PaperEnricher

config = EnrichmentConfig(enable_semantic_scholar=False, enable_ror=False)
with PaperEnricher(config) as enricher:
    print(sorted(enricher.clients))  # ['crossref', 'europepmc', 'icite', 'openalex']
```

```python
# Needs network access.
from pyeuropepmc import EnrichmentConfig, PaperEnricher

with PaperEnricher(EnrichmentConfig(crossref_email="you@example.org")) as enricher:
    result = enricher.enrich_paper("10.1371/journal.pone.0308090", time_budget=30)

print(result["merged"].get("title"))
for name, status in result["source_status"].items():
    print(name, status["status"])
```

## Errors and rate limits

- `EnrichmentConfig(enable_unpaywall=True)` without an email raises `ValueError`.
- `enrich_paper()` without an identifier raises `ValueError`.
- A source that fails does not raise; see its entry in `source_status`. `merged` is `{}` when no source returned data.
- A source that misses `time_budget` is reported as `timeout` and left out of the merge. Its request is not cancelled.
- Each client waits `rate_limit_delay` seconds between its requests. Retries are described in [Errors and retries](../guides/enrichment.md#errors-and-retries).
