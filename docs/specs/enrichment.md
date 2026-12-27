# Enrichment

Status: as built (main d90f3da1)

Source paths (under `src/pyeuropepmc/features/enrich/`): `enricher.py`, `config.py`, `base.py`, `batch_enricher.py`, `file_enricher.py`, `data_merger.py`, `reporter.py`, `sources/`

Back to [ARCHITECTURE.md](../ARCHITECTURE.md) and the [spec index](README.md). `merger.py` is described in [sources-unified-search.md](sources-unified-search.md).

## Purpose

Add metadata to a paper identified by DOI, PMID or PMCID from several services and merge the answers.

## Public interface

```python
class EnrichmentConfig:                     # config.py:12
    def __init__(self, enable_europepmc: bool = True, enable_crossref: bool = True,
        enable_datacite: bool = False, enable_unpaywall: bool = False,
        enable_semantic_scholar: bool = True, enable_openalex: bool = True,
        enable_icite: bool = True, enable_ror: bool = True,
        unpaywall_email: str | None = None, crossref_email: str | None = None,
        datacite_email: str | None = None, semantic_scholar_api_key: str | None = None,
        openalex_email: str | None = None, ror_email: str | None = None,
        ror_client_id: str | None = None, cache_config: CacheConfig | None = None,
        rate_limit_delay: float = 1.0) -> None

class PaperEnricher:                        # enricher.py:42
    def __init__(self, config: EnrichmentConfig, max_workers: int | None = None)
    def enrich_paper(self, identifier: str | None = None, save_responses: bool = False,
        save_dir: str | Path | None = None, *, only_sources: Iterable[str] | None = None,
        time_budget: float | None = None, **kwargs: Any) -> dict[str, Any]
    def enrich(self, papers: list[dict[str, Any]] | None = None, **kwargs: Any) -> dict[str, Any]
    def enrich_papers_batch(self, identifiers: list[str], save_responses: bool = True,
        save_dir: str | Path | None = None, **kwargs: Any) -> dict[str, dict[str, Any]]
    def enrich_from_metadata_files(self, metadata_files: list[str | Path], **kwargs: Any) -> dict
    def generate_enrichment_report(self, enrichment_result: dict[str, Any]) -> str
    def close(self) -> None

class BatchEnricher:                        # batch_enricher.py:20
    enrich_papers(identifiers, show_progress=True, max_workers=None, **kwargs)
    enrich_papers_with_progress(identifiers, show_progress=True, **kwargs)
class FileEnricher:                         # file_enricher.py:18
    enrich_from_files(metadata_files, **kwargs)
    enrich_from_directory(directory, pattern="*.json", recursive=False, **kwargs)
    save_enriched_files(enrichment_results, output_directory, overwrite=False)
class DataMerger:        merge_results(results)
class EnrichmentReporter: generate_report(enrichment_result), generate_batch_summary(batch_results)

class BaseEnrichmentClient(BaseHTTPClient): # base.py:39
    def __init__(self, base_url, rate_limit_delay=1.0, timeout=15, cache_config=None,
                 user_agent=None, api_key_missing=False) -> None
    def enrich(self, identifier: str | None = None, use_cache: bool = True,
               **kwargs: Any) -> dict[str, Any] | None
```

### Source clients (`sources/`)

| Class | File | Constructor defaults | Service |
|---|---|---|---|
| `CrossRefClient` | `crossref.py` | `rate_limit_delay=1.0, timeout=15, cache_config=None, email=None` | `api.crossref.org/works` |
| `DataCiteClient` | `datacite.py` | same as CrossRef | `api.datacite.org/dois` |
| `OpenAlexClient` | `openalex.py` | same, plus `enable_ror_enrichment=True` | `api.openalex.org/works` |
| `SemanticScholarClient` | `semantic_scholar.py` | `rate_limit_delay=1.2, timeout=15, cache_config=None, api_key=None` | `api.semanticscholar.org` graph and recommendations |
| `ProfessionalSemanticScholarClient` | `semanticscholar_pro.py` | `rate_limit_delay=1.1, timeout=15, api_key=None, use_cache=True` | `semanticscholar` library |
| `OrcidClient` | `orcid.py` | `rate_limit_delay=1.0, timeout=15, cache_config=None` | `pub.orcid.org/v3.0` |
| `ICiteClient` | `icite.py` | `rate_limit_delay=0.5, timeout=15, **kwargs` | `icite.od.nih.gov/api` |
| `RorClient` | `ror.py` | `email=None, client_id=None, cache_config=None, rate_limit_delay=1.0` | `api.ror.org/v2` |
| `UnpaywallClient` | `unpaywall.py:19` | `email` (required), `rate_limit_delay=1.0, timeout=15, cache_config=None` | `api.unpaywall.org/v2` |
| `UnpaywallClient` | `unpaywall_client.py:21` (core base client) | `email` (required), `rate_limit_delay=0.6` | `api.unpaywall.org/v2/` |
| `EuropePMCEnrichmentClient` | `europepmc.py` | `rate_limit_delay=1.0, timeout=15, cache_config=None` | wraps `SearchClient` |

Method signatures beyond `enrich` (Semantic Scholar recommendations and batch calls, ORCID `get_profile`/`get_works`, iCite `enrich_many`, Unpaywall `lookup_by_doi` and accessors) are in the source files.

## Inputs and outputs

- `enrich_paper` takes a DOI, DOI URL, PMID or PMCID; `doi=`, `pmid=`, `pmcid=` are aliases.
- Result: `{"identifier", "doi", "pmid", "sources": [...], "source_status": {...}, "<source>": data, "merged": {...}}`. `source_status[name]["status"]` is `ok`, `empty`, `error`, `timeout` or `skipped`, with `seconds`, `error` or `reason`.
- iCite is queried by PMID only (`_PMID_KEYED`).
- With `save_responses=True` raw and merged JSON are written to `save_dir`, default `./enrichment_responses`.
- Credentials come from the arguments or the environment variables in [core.md](core.md).

## Invariants and error behaviour

- `EnrichmentConfig` raises `ValueError` if `enable_unpaywall` without an e-mail. `enrich_paper` raises `ValueError` without an identifier.
- A client that fails to initialise is logged and skipped; a failing source is recorded in `source_status`.
- `time_budget` is `None` by default (no limit). A source over budget is reported `timeout`; its request is not cancelled.
- `BaseEnrichmentClient._make_request`: 3 attempts; 429 waits `Retry-After` or `2**attempt * max(1.0, rate_limit_delay * 3)` without an API key and `2**attempt * max(1.0, rate_limit_delay)` with one, capped at 60 s; 404 returns `None`; a 403 on the first attempt with an API key header retries without the key; other HTTP errors raise `APIClientError` with a message only (no specific code). Cache key `url:params`.
- ROR enrichment of merged authors runs when `enable_ror` and authors are present.

## Limits and measured figures

No measured figure.

## Tests

`tests/features/enrich/unit/` (16 files), `tests/mcp/unit/test_mcp_enrich.py`, `tests/scripts/test_semantic_scholar_pro_examples.py`, `tests/integration/test_showcase_enrichment.py` (`integration`).

## Known gaps on main

- Two classes named `UnpaywallClient`: `sources/unpaywall.py:19` (used by the enricher and exported by `features.enrich`) and `sources/unpaywall_client.py:21` (used by the full-text client, `oa_pdf.py` and the MCP server).
- `BaseEnrichmentClient` raises `APIClientError` without a status-specific error code, unlike the literature base client.

See ARCHITECTURE.md, section [2.8 Partial or broken on main](../ARCHITECTURE.md#28-partial-or-broken-on-main).
