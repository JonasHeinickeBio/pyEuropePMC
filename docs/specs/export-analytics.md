# Export, analytics, search logging, artifact storage

Status: as built (main d90f3da1)

Source paths (under `src/pyeuropepmc/`): `features/analytics/analytics.py`, `features/analytics/visualization.py`, `utils/export.py`, `utils/search_logging.py`, `utils/text_match.py`, `utils/helpers.py`, `storage/artifact_store.py`, `mcp/_export.py`

Back to [ARCHITECTURE.md](../ARCHITECTURE.md) and the [spec index](README.md).

## Purpose

Tabulate, filter, export and plot result lists; record search sessions for systematic reviews; store downloaded artifacts by content hash.

## Public interface

### Export (`utils/export.py`, needs pandas)

```python
def to_dataframe(results: list[dict[str, Any]]) -> "pd.DataFrame"
def to_csv(results, path: str | None = None) -> str
def to_excel(results, path: str | None = None) -> bytes
def to_json(results, path: str | None = None, pretty: bool = False) -> str
def to_markdown_table(results) -> str
def filter_fields(results, fields: list[str]) -> list[dict[str, Any]]
def map_fields(results, field_map: dict[str, str]) -> list[dict[str, Any]]
```

### Analytics (`analytics.py`; input is a list of dicts or a DataFrame)

```python
to_dataframe(papers)
publication_year_distribution(papers) / citation_statistics(papers) / quality_metrics(papers)
detect_duplicates(papers, method="title") / remove_duplicates(papers, method="title", keep="first")
publication_type_distribution(papers) / journal_distribution(papers, top_n=10)
author_statistics(papers, top_n=10) / geographic_analysis(papers, top_n=10)
access_distribution(papers, top_n_licenses=10) / citation_by_access_type(papers)
disease_comparison_trends(papers, disease_terms)
author_collaboration_network(papers, top_n=10) / funding_source_analysis(papers, top_n=10)
```

### Plots (`visualization.py`; each returns `matplotlib.figure.Figure` and accepts `title`, `figsize`, `save_path`)

`plot_publication_years`, `plot_citation_distribution` (`log_scale=False`), `plot_quality_metrics`, `plot_publication_types`, `plot_journals`, `plot_trend_analysis`, `plot_access_distribution`, `plot_license_distribution`, `plot_fulltext_availability`, `plot_citation_by_access_type`, `plot_disease_comparison_trends`, `plot_author_collaboration_network` (`top_n=20`), `plot_funding_sources`, `create_summary_dashboard`.

### Search logging (`utils/search_logging.py`)

```python
start_search(title: str, executed_by: str | None = None) -> SearchLog
record_query(log, database, query, filters=None, results_returned=None, notes=None,
             raw_results=None, raw_results_dir=None, raw_results_filename=None,
             platform=None, export_path=None) -> None
record_peer_review(log, peer_reviewed=None) / record_platform(log, platform)
record_export(log, export_path, format) / record_results(log, deduplicated_total, final_included)
prisma_summary(log) -> dict[str, Any]
zip_results(files, zip_path) -> str / sign_file(file_path, private_key_path) -> str
sign_and_zip_results(files, zip_path, cert_path=None, private_key_path=None) -> str | tuple[str, str]
generate_private_key(private_key_path, public_key_path=None, name=None, email=None, info=None,
                     key_size=2048, publish_public=False) -> tuple[str, str | None]
SearchLog.add_entry / to_dict / export(path, format="json") / save(path, *, indent=2)
```

### Artifact store (`storage/artifact_store.py:93`)

```python
ArtifactStore(base_dir: Path, size_limit_mb: int = 10000, min_free_space_mb: int = 1000)
store(artifact_id, content: bytes, mime_type=None, etag=None, last_modified=None) -> ArtifactMetadata
retrieve(artifact_id) -> tuple[bytes, ArtifactMetadata] | None
get_metadata / exists / delete / get_disk_usage / compact / clear
```

### Text matching and file helpers

`utils/text_match.py`: `normalize, tokens, token_jaccard, token_fuzzy_score, any_match(..., fuzz_threshold=85, jaccard_threshold=0.5, use_semantic=False, semantic_threshold=0.7), semantic_score, all_needles_match, any_needles_match, semantic_chunk_match(semantic_threshold=0.72), SemanticModel`. `utils/helpers.py`: `atomic_write, atomic_download, write_validated, copy_capped, DownloadTooLarge, save_to_json, save_to_json_with_merge, load_json, deep_merge_dicts, safe_int, warn_if_empty_hitcount`.

## Inputs and outputs

- Result lists are the dicts returned by the clients. Clients expose `export_results(results, format="dataframe", path=None)` with formats `dataframe, csv, excel, json, markdown`.
- MCP export formats (BibTeX, RIS, CSL-JSON and others) are in [mcp-server.md](mcp-server.md).

## Invariants and error behaviour

- `utils/export.py` raises `ImportError` when pandas or an export library is missing.
- `detect_duplicates` / `remove_duplicates` raise `ValueError` for an unknown `method`.
- `SearchLog.export` raises `ValueError` for an unsupported format; key generation raises `ImportError` without `cryptography`.

## Limits and measured figures

No measured figure.

## Tests

`tests/features/analytics/unit/`, `tests/features/analytics/functional/` (`functional`), `tests/utils/` (`test_export_functions.py`, `test_search_logging*.py`, `test_helpers_coverage.py`), `tests/storage/`, `tests/filters/unit/test_text_match.py`, `tests/features/search/unit/test_search_export.py`, `tests/mcp/unit/test_mcp_export.py`, `test_mcp_analytics.py`.

## Known gaps on main

- Two `to_dataframe` functions (`utils/export.py:27`, `features/analytics/analytics.py:69`).
- `ArtifactStore` has no caller inside the package besides being exported.
- `sentence_transformers`, used by semantic matching, is in no extra.

See ARCHITECTURE.md, section [2.8 Partial or broken on main](../ARCHITECTURE.md#28-partial-or-broken-on-main).
