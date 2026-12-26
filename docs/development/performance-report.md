# Performance report

Import time, memory, hot paths, test suite and package size of pyEuropePMC 4.8.2, measured on commit `d90f3da1193481313ac0a39153c3a99a9a9b4f09` on 2026-12-26. Timings depend on the machine; compare them only with runs on the same one.

## Method

- Machine: Linux x86-64, Intel Xeon W-2295, 36 threads, shared with other users (1-minute load average 4.1 at the start of the full run and 3.3 at the start of the package run, which was repeated on its own). The script runs one measurement at a time.
- CPython 3.10.12, with every extra and the `dev` group installed at the versions of `poetry.lock`. The package was imported from `src/` through `PYTHONPATH`.
- Measuring tools: `python -X importtime`, `cProfile`, `/proc/self/status` and `ru_maxrss`, pytest 9.2.0, pytest-cov 7.1.0, build 1.6.1, pip 22.0.2 in the fresh environments, `du`.
- No literature service was called. The hot path and memory runs replace `socket.connect` with a function that raises, and the test suite runs with `--disable-socket`. Building the distributions and installing dependencies used the package index.

The numbers in sections a) to e) come from `benchmarks/perf_report.py`:

```bash
poetry export --without-hashes --with dev --all-extras --format requirements.txt -o constraints.txt
python benchmarks/perf_report.py all --venvs --constraints constraints.txt
```

It writes `perf.json` (every number, every profile and every file listed here) and `perf.md` to `benchmarks/perf_output/`, plus the two pytest logs. One section runs on its own with `python benchmarks/perf_report.py import` (or `memory`, `hotpaths`, `tests`, `package`); sections accumulate in the same `perf.json`. Without `--venvs` the package section builds the distributions and skips the installs. `python -m build` also has to be installed. The full run took about 50 minutes, 28 of them in one deduplication case.

## a) Import time

`python benchmarks/perf_report.py import`: each target in a fresh interpreter, `.pyc` files already written, median of 5. The time is the sum of the self times of the modules the statement loads; module counts exclude what the interpreter had loaded before it.

| Import | Median ms | Min | Max | Modules |
|---|---|---|---|---|
| `pyeuropepmc` | 114.0 | 105.3 | 130.9 | 327 |
| `pyeuropepmc.core` | 96.3 | 94.6 | 164.5 | 327 |
| `pyeuropepmc.mcp` | 108.5 | 96.2 | 138.6 | 328 |
| `pyeuropepmc.conf` | 109.3 | 97.5 | 124.9 | 328 |
| `pyeuropepmc.cache` | 112.4 | 94.8 | 115.2 | 327 |
| `pyeuropepmc.agentic` | 114.5 | 95.2 | 124.4 | 328 |
| `pyeuropepmc.storage` | 116.1 | 99.1 | 137.8 | 329 |
| `pyeuropepmc.features` | 119.0 | 97.8 | 128.3 | 328 |
| `pyeuropepmc.prompts` | 126.7 | 105.1 | 149.5 | 350 |
| `pyeuropepmc.utils` | 137.0 | 104.0 | 152.5 | 328 |
| `pyeuropepmc.models` | 186.4 | 182.7 | 228.0 | 408 |
| `pyeuropepmc.mappers` | 209.9 | 193.6 | 223.1 | 440 |
| `pyeuropepmc.builders` | 217.8 | 195.2 | 343.4 | 410 |
| `pyeuropepmc.benchmark` | 245.5 | 219.1 | 292.1 | 488 |
| `pyeuropepmc.ui` | 616.0 | 593.2 | 753.7 | 1173 |
| `pyeuropepmc.cli` | 631.4 | 599.1 | 669.7 | 1213 |
| `pyeuropepmc.claims` | 960.6 | 907.0 | 1144.1 | 1623 |
| `pyeuropepmc.mcp.server` | 1712.2 | 1677.5 | 1813.7 | 1981 |

Largest self times:

| `import pyeuropepmc` | ms | `import pyeuropepmc.mcp.server` | ms |
|---|---|---|---|
| `urllib3.util.url` | 7.2 | `pyeuropepmc.mcp.server` | 178.3 |
| `_hashlib` | 4.5 | `mcp_types._types` | 104.0 |
| `typing` | 4.1 | `mcp_types._v2025_11_25` | 89.5 |
| `logging` | 3.0 | `mcp_types._v2026_07_28` | 81.6 |
| `http.cookiejar` | 2.4 | `langsmith.schemas` | 48.1 |
| `ssl` | 2.0 | `openai.types.chat.chat_completion_message` | 47.8 |
| `pathlib` | 1.9 | `langchain_openai.chat_models.base` | 42.9 |
| `socket` | 1.9 | `langchain_core.exceptions` | 29.3 |
| `charset_normalizer.cd` | 1.8 | `langchain_core.language_models.chat_models` | 14.3 |
| `ipaddress` | 1.8 | `mcp_types.jsonrpc` | 13.2 |
| `urllib.request` | 1.6 | `langchain_core.output_parsers.base` | 12.9 |
| `charset_normalizer.constant` | 1.6 | `openai.types.responses.responses_server_event` | 11.7 |
| `urllib.parse` | 1.4 | `pyeuropepmc.mcp._pico` | 11.5 |
| `pyeuropepmc.core.error_codes` | 1.2 | `langsmith.types.sandbox_mount_config` | 11.0 |
| `inspect` | 1.2 | `pydantic_core.core_schema` | 9.7 |

In an environment with only the base dependencies (from the `package --venvs` run), `import pyeuropepmc` takes 131.5 ms (326 modules) and `import pyeuropepmc.mcp.server` 909.5 ms (859 modules).

## b) Memory

`python benchmarks/perf_report.py memory`, median of 5 processes. The server object is created when `pyeuropepmc.mcp.server` is imported. The tool call is `search_papers` with the query `cancer`, run in-process, with `requests.Session.request` returning `tests/fixtures/search_cancer.json`.

| Point | Resident MB | Peak MB | Modules in `sys.modules` |
|---|---|---|---|
| bare interpreter | 15.5 | 20.4 | 136 |
| after `import pyeuropepmc` | 26.9 | 26.4 | 361 |
| after `import pyeuropepmc.mcp.server` | 114.6 | 112.9 | 2014 |
| after `list_tools` (48 tools) | 114.7 | 113.0 | 2014 |
| after one `search_papers` call | 116.3 | 114.4 | 2028 |

Resident size is `VmRSS`; peak is `ru_maxrss`, which the kernel updates separately and which can read slightly lower.

| `python -c` | Wall time, s |
|---|---|
| `pass` | 0.030 |
| `import pyeuropepmc` | 0.158 |
| `import pyeuropepmc.mcp.server` | 1.935 |

An earlier measurement of the server import on `main` gave 1.61 s, 2014 modules and 112.5 MB peak.

## c) Hot paths

`python benchmarks/perf_report.py hotpaths`: median of 5 timed calls after one warm-up, then one more call under cProfile. The 10,000-record merge was timed once and not profiled.

### Full-text XML

The first three files are in `benchmark_xmls/xml/`, the last in `tests/fixtures/fulltext_downloads/`. "Full extraction" is the parser constructor followed by `extract_metadata`, `extract_authors_detailed`, `extract_references`, `extract_tables` and `get_full_text_sections_structured`. The other three include the constructor.

| File | Bytes | XML load ms | Full extraction ms | Plain text ms | Markdown ms |
|---|---|---|---|---|---|
| PMC13244564 | 14,938 | 0.42 | 2.38 | 0.82 | 1.33 |
| PMC13239679 | 123,558 | 2.87 | 29.07 | 12.36 | 8.10 |
| PMC13145325 | 266,331 | 9.36 | 77.45 | 21.28 | 27.01 |
| PMC12311175 | 795,100 | 20.79 | 431.75 | 34.48 | 44.96 |

### Queries, cache, export and bibliography

Query cases run 100 times per sample, the others handle 1,000 records or keys. Records are synthetic, built by `synthetic_records` in the script.

| Case | Median ms |
|---|---|
| `QueryBuilder` build, no validation, x100 | 0.34 |
| `QueryBuilder` build with validation, x100 | 47.10 |
| MCP query lint, x100 | 5.01 |
| MCP query build, x100 | 1.58 |
| cache write, L1 and L2, x1000 | 197.85 |
| cache read from L1 (memory), x1000 | 1.59 |
| cache read from L2 (disk), x1000 | 207.70 |
| export CSV (`utils.export`, pandas), 1000 records | 24.53 |
| export JSON (`utils.export`), 1000 records | 8.78 |
| MCP export: record normalisation and keys | 62.14 |
| MCP export: BibTeX | 213.24 |
| MCP export: RIS | 38.20 |
| MCP export: CSL-JSON | 10.68 |
| `BibtexManager.parse_string` | 95.99 |
| `BibtexManager.write_string` | 71.29 |
| `CitationConverter`: BibTeX entry to RIS | 4.33 |
| `CitationConverter.from_ris` | 6.09 |
| `CitationConverter`: BibTeX entry to CSL-JSON | 4.34 |

### Deduplication and merging

About 30 % of the synthetic records repeat an earlier one: with the same identifiers, with the DOI only, or with the upper-cased title only. `merge_results` kept 704 of 1,000 and 7,018 of 10,000.

| Case | 1,000 records, ms | 10,000 records, ms |
|---|---|---|
| `LiteratureMerger.merge_results` | 16,448 | 1,670,936 |
| `deduplicate_by_identifier` | 3.5 | 34.7 |
| `detect_duplicates(method="title")` | 193 | 5,059 |
| `remove_duplicates(method="doi")` | 6.8 | 60.6 |

`merge_results` compares titles only between records whose `publication_year` differs by at most 2, and these records carry one. With that key removed, 1,000 records took 88.2 s (one run):

```bash
PYTHONPATH=src:benchmarks python -c "
import time
from perf_report import synthetic_records
from pyeuropepmc.features.enrich.merger import LiteratureMerger
records = [{k: v for k, v in r.items() if k != 'publication_year'} for r in synthetic_records(1000)]
start = time.perf_counter()
LiteratureMerger().merge_results([records])
print(time.perf_counter() - start)
"
```

### Profiles

The ten entries by cumulative time for every case are in `perf.json` and `perf.md`. The rows below are the ones that carry the time in the slowest cases. Times include profiler overhead and are larger than the medians above; cumulative times of nested rows overlap.

Full extraction of PMC12311175:

| Function | Calls | Cumulative ms |
|---|---|---|
| `reference_parser.extract_references` | 1 | 430.1 |
| `reference_parser._extract_local_supplied_pmid` | 640 | 335.3 |
| `re.Pattern.search` (own time 215.2 ms) | 1920 | 215.2 |
| `fulltext_parser.get_full_text_sections_structured` | 1 | 217.0 |

Full extraction of PMC13145325:

| Function | Calls | Cumulative ms |
|---|---|---|
| `get_full_text_sections_structured` | 1 | 107.0 |
| `table_grid.build_table_grid` | 4 | 70.4 |
| `content_blocks._text_with_inlines` | 1491 | 53.7 |

Plain text and Markdown of PMC12311175:

| Function | Calls | Cumulative ms |
|---|---|---|
| `defusedxml` `fromstring` (in the constructor) | 1 | 34.1 |
| `PlaintextConverter.to_plaintext` | 1 | 24.3 |
| `MarkdownConverter.to_markdown` | 1 | 37.9 |

`QueryBuilder` with validation, 100 builds:

| Function | Calls | Cumulative ms |
|---|---|---|
| `QueryBuilder.build` | 100 | 102.4 |
| `search_query` `parse` | 100 | 100.9 |
| `search_query` `validate_query_tree` | 100 | 47.6 |
| `copy.deepcopy` | 19800 | 45.2 |

Cache, 1,000 keys:

| Case | Function | Calls | Cumulative ms |
|---|---|---|---|
| write | `CacheBackend.set` | 1000 | 250.4 |
| write | `sqlite3.Connection.execute` | 7000 | 139.5 |
| write | `pickle.dumps` | 1000 | 34.6 |
| read, L2 | `CacheBackend.get` | 1000 | 240.9 |
| read, L2 | `sqlite3.Connection.execute` | 4000 | 127.5 |
| read, L2 | `pickle.load` | 1000 | 45.3 |

Export and bibliography, 1,000 records:

| Case | Function | Calls | Cumulative ms |
|---|---|---|---|
| MCP BibTeX export | `to_bibtex` | 1 | 481.4 |
| MCP BibTeX export | `tex_escape` | 8000 | 338.7 |
| MCP BibTeX export | `_balanced` | 7488 | 128.7 |
| `parse_string` | `bibtexparser` `splitter.split` | 1 | 163.8 |
| CSV export | `pandas` `_save_chunk` | 1 | 22.2 |

Merging 1,000 records:

| Function | Calls | Cumulative ms |
|---|---|---|
| `merge_results` | 1 | 31,485 |
| `merger._title_similarity` | 48,637 | 31,286 |
| `difflib.SequenceMatcher.ratio` | 48,637 | 27,125 |
| `difflib.SequenceMatcher.find_longest_match` | 744,623 | 25,135 |

`detect_duplicates` by title, 10,000 records:

| Function | Calls | Cumulative ms |
|---|---|---|
| `detect_duplicates` | 1 | 6,302 |
| `pandas` object-array comparison (`Series.__eq__`) | 7018 | 4,088 |
| `DataFrame.__getitem__` | 14038 | 1,977 |

## d) Test suite

`python benchmarks/perf_report.py tests` runs `pytest -p no:cacheprovider --durations=20` and then the same with `--cov`, both with the settings in `pyproject.toml`, in one process.

| Measure | Value |
|---|---|
| Wall time | 101.9 s |
| Wall time with coverage | 149.4 s |
| Result | 8781 passed, 442 skipped, 613 deselected |
| Coverage, lines and branches | 85.17 % |

The 20 slowest entries:

| Seconds | Test (`call` phase unless noted) |
|---|---|
| 2.26 | `tests/mcp/unit/test_mcp_runtime_checks.py::TestUnderOptimizedPython::test_a_missing_client_is_still_reported_under_python_O` |
| 2.02 | `tests/features/enrich/unit/test_batch_enricher.py::TestBatchEnricher::test_enrich_papers_with_limit` |
| 2.00 | `tests/mcp/unit/test_mcp_enrich.py::TestWithARealEnricher::test_a_hanging_source_is_cut_off_at_the_budget` |
| 1.51 | `tests/cache/test_cache_backend.py::TestCacheBackend::test_cache_backend_ttl_expiration` |
| 1.21 | `tests/features/enrich/unit/test_enricher_status.py::TestBoundedWorkers::test_slow_sources_cannot_start_more_threads_than_the_cap` |
| 1.14 | `tests/mappers/real_data/test_xml_to_rdf.py::TestTheArticleSurvivesConversion::test_title_is_in_the_graph` (setup) |
| 1.13 | `tests/cache/test_cache_persistence_and_ttl.py::TestMaintenanceCoversBothLayers::test_invalidate_older_than_removes_entries_from_both_layers` |
| 1.13 | `tests/cache/test_cache_persistence_and_ttl.py::TestMaintenanceCoversBothLayers::test_compact_drops_expired_l2_entries` |
| 1.13 | `tests/cache/test_cache_persistence_and_ttl.py::TestL1PerEntryExpiry::test_promotion_from_l2_keeps_the_remaining_lifetime` |
| 1.11 | `tests/cache/test_cache_persistence_and_ttl.py::TestL1PerEntryExpiry::test_expire_argument_applies_to_l1` |
| 1.11 | `tests/cache/test_cache_persistence_and_ttl.py::TestL1PerEntryExpiry::test_data_type_ttl_applies_to_l1` |
| 1.11 | `tests/cache/test_cache_persistence_and_ttl.py::TestL1PerEntryExpiry::test_entries_without_an_expire_use_the_configured_ttl` |
| 1.02 | `tests/features/enrich/unit/test_batch_enricher.py::TestBatchEnricher::test_enrich_papers_with_progress` |
| 1.01 | `tests/base/base_unit_test.py::test_post_request_exception_logs_and_raises` |
| 1.01 | `tests/base/base_unit_test.py::test_get_request_exception_logs_and_raises` |
| 0.98 | `tests/test_main.py::TestMainEntry::test_main_module_normalize_help` |
| 0.91 | `tests/core/test_network.py::TestAdapter::test_a_dead_address_does_not_stall_the_request` |
| 0.90 | `tests/core/test_network.py::TestConnect::test_every_address_dead_times_out` |
| 0.83 | `tests/benchmark/test_benchmark_cli_and_runner_fixes.py::TestReproduceCommand::test_command_selects_the_benchmark_test` |
| 0.81 | `tests/test_main.py::TestMainEntry::test_main_module_invocation` |

Coverage by module (per file in `perf.json`):

| Module | Statements | Branches | Covered % |
|---|---|---|---|
| top-level modules | 327 | 94 | 86.2 |
| `agentic` | 1941 | 540 | 70.7 |
| `benchmark` | 1016 | 318 | 82.8 |
| `builders` | 96 | 42 | 88.4 |
| `cache` | 649 | 234 | 88.0 |
| `claims` | 877 | 324 | 64.2 |
| `cli` | 1018 | 308 | 33.0 |
| `conf` | 6 | 0 | 100.0 |
| `core` | 938 | 278 | 96.5 |
| `features/analytics` | 1047 | 382 | 88.0 |
| `features/bibliography` | 895 | 346 | 66.6 |
| `features/citations` | 144 | 50 | 83.5 |
| `features/common` | 56 | 16 | 87.5 |
| `features/enrich` | 3105 | 1368 | 83.2 |
| `features/fulltext` | 8664 | 3258 | 86.8 |
| `features/literature` | 3116 | 1102 | 89.3 |
| `features/review` | 263 | 92 | 96.6 |
| `features/search` | 1512 | 560 | 89.6 |
| `mappers` | 2032 | 922 | 87.1 |
| `mcp` | 3697 | 1256 | 98.0 |
| `models` | 1162 | 370 | 96.5 |
| `prompts` | 42 | 12 | 100.0 |
| `storage` | 182 | 44 | 97.3 |
| `ui` | 194 | 54 | 91.1 |
| `utils` | 761 | 176 | 88.3 |

## e) Package size

`python benchmarks/perf_report.py package --venvs --constraints constraints.txt`. The distributions are built with `python -m build` from a copy of the tree. KB and MB are 1,024-based.

| Artifact | KB | Files | Unpacked KB |
|---|---|---|---|
| wheel | 933.0 | 249 | 3,510.7 |
| sdist | 801.4 | 248 | 3,523.9 |

| Type | Files in wheel | KB | Files in sdist | KB |
|---|---|---|---|---|
| `.py` | 224 | 3,288.3 | 224 | 3,288.3 |
| `.json` (`mcp/data/mesh_common.json`) | 1 | 64.0 | 1 | 64.0 |
| `.md` (in the sdist including the README) | 10 | 31.3 | 11 | 53.9 |
| `.html` (`ui/templates/`) | 4 | 30.1 | 4 | 30.1 |
| `.ttl` (`conf/`) | 2 | 28.7 | 2 | 28.7 |
| `.yml` (`conf/rdf_map.yml`) | 1 | 16.1 | 1 | 16.1 |
| `.ini` (`conf/rdfizer_config.ini`) | 1 | 0.7 | 1 | 0.7 |
| `py.typed` | 1 | 0.0 | 1 | 0.0 |
| `METADATA` / `PKG-INFO` | 1 | 27.2 | 1 | 27.2 |
| `RECORD` | 1 | 23.2 | | |
| `LICENSE` | 1 | 1.0 | 1 | 1.0 |
| `entry_points.txt`, `WHEEL` | 2 | 0.2 | | |
| `pyproject.toml` | | | 1 | 14.0 |

The `.md` files in the wheel are `mcp/README.md` (24,131 bytes) and nine prompt templates. The largest Python files are `mcp/server.py` (162,744 bytes), `features/fulltext/fulltext_client.py` (150,157) and `features/fulltext/extensions/content_blocks.py` (101,392).

### Installed size

Each row is a fresh virtual environment with the wheel and one extra. Sizes are apparent file sizes, including the `.pyc` files pip writes. The installed package itself is 6.0 MB. "Distributions" and "added" do not count pyEuropePMC, pip or setuptools. For an extra, "added" is what it installs beyond the base install. The `site-packages` column includes pip and setuptools.

| Install | Direct dependencies | Distributions | Added | Added MB | `site-packages` MB |
|---|---|---|---|---|---|
| base | 17 | 55 | 55 | 70.9 | 92.3 |
| `agentic` | 5 | 84 | 29 | 71.3 | 163.6 |
| `all` | 25 | 184 | 129 | 471.7 | 541.5 |
| `analytics` | 2 | 61 | 6 | 123.2 | 215.5 |
| `benchmark` | 1 | 61 | 6 | 20.4 | 112.7 |
| `bibliography` | 1 | 57 | 2 | 1.3 | 93.6 |
| `enrichment` | 1 | 58 | 3 | 1.2 | 93.5 |
| `export` | 3 | 63 | 8 | 124.8 | 217.1 |
| `rdf` | 0 | | | | |
| `semanticscholar` | 1 | 58 | 3 | 1.2 | 93.5 |
| `signing` | 1 | 55 | 0 | 0.0 | 92.3 |
| `standard` | 13 | 146 | 91 | 377.1 | 446.9 |
| `ui` | 2 | 62 | 7 | 6.2 | 98.5 |
| `visualization` | 4 | 69 | 14 | 204.7 | 297.0 |
| `zotero` | 1 | 61 | 6 | 4.4 | 96.7 |

`rdf` is declared empty, so it has no row in the built metadata and was not installed.

Largest distributions, MB:

| Install | Distributions added |
|---|---|
| base | cryptography 15.2, rapidfuzz 11.6, pygments 7.3, pydantic-core 5.3, rdflib 3.6, pydantic 3.2, pyyaml 2.8, rich 2.3, mcp 2.1 |
| `agentic` | zstandard 22.9, openai 16.3, langsmith 6.4, langchain-core 4.2, tiktoken 3.7, regex 3.1 |
| `analytics` | numpy 63.3, pandas 57.7 |
| `benchmark` | hf-xet 11.5, huggingface-hub 5.8, fsspec 1.4 |
| `bibliography` | pylatexenc 1.0, bibtexparser 0.3 |
| `export` | numpy 63.3, pandas 57.7, xlsxwriter 1.4 |
| `semanticscholar`, `enrichment` | httpx 0.5, httpcore 0.5, semanticscholar 0.2 |
| `standard` | numpy 63.3, pandas 57.7, jupyterlab 40.3, babel 32.4, matplotlib 27.2, fonttools 24.6, pillow 19.6, debugpy 16.5, notebook 16.4 |
| `ui` | tornado 3.1, werkzeug 1.4, jinja2 0.9, flask 0.6 |
| `visualization` | numpy 63.3, pandas 57.7, matplotlib 27.2, fonttools 24.6, pillow 19.6, kiwisolver 6.4 |
| `zotero` | whenever 2.2, pylatexenc 1.0, pyzotero 0.5 |

## Observations

- The server import (1712 ms, 114.6 MB) is the largest start-up cost. `mcp_types`, the `langchain`, `langsmith` and `openai` modules and the body of `mcp/server.py` head the self-time list. With only the base dependencies the same import takes 910 ms and loads 859 modules instead of 1981.
- `import pyeuropepmc` stays light: 114 ms and 26.9 MB against 1712 ms and 114.6 MB for the server.
- Importing `claims`, `cli` or `ui` costs 0.6 to 1.0 s and loads 1173 to 1623 modules.
- `LiteratureMerger.merge_results` is by far the slowest hot path: 16.4 s for 1,000 records and 1,671 s for 10,000, a factor of 102 for 10 times the records. `SequenceMatcher.ratio` accounts for 27.1 of 31.5 profiled seconds. Without `publication_year` the 1,000-record case takes 88 s.
- `detect_duplicates` by title grows by a factor of 26 from 1,000 to 10,000 records; it filters the whole DataFrame once per distinct title.
- On the 795 KB article, `_extract_local_supplied_pmid` searches the raw XML with a regular expression once per reference and takes 335 of the 430 ms of `extract_references`. Full extraction grows from 77 ms to 432 ms while the file grows three times.
- `QueryBuilder` validation costs 0.47 ms per query, about 140 times an unvalidated build; the time is in `search_query`.
- With `QueryBuilder(validate=True)`, a query with `date_range` does not build: the PubMed parser rejects `(PUB_YEAR:[2020 TO 2025])` with "Search field [2020 TO 2025] is not supported" and `build()` raises `QueryBuilderError`. The default constructor does not validate. Reproduce with `QueryBuilder(validate=True).keyword("cancer", field="title").and_().date_range(start_year=2020, end_year=2025).build()`.
- In the MCP BibTeX export, `tex_escape` takes 339 of 481 profiled ms; it looks every character up in a dictionary.
- Disk cache reads and writes (about 0.2 ms per key) are mostly SQLite; memory reads are about 130 times faster.
- The test suite takes 102 s and no single test more than 2.3 s. Coverage is lowest in `cli` (33.0 %), `claims` (64.2 %) and `features/bibliography` (66.6 %).
- The wheel is 933 KB and 94 % of its unpacked size is Python source. Dependencies outweigh the package: 6.0 MB installed against 70.9 MB for the base dependencies.
- cryptography is the largest base dependency (15.2 MB). `mcp` requires it through `pyjwt[crypto]`, so the `signing` extra adds nothing to a base install.
- numpy and pandas are 121 MB of the 123 to 205 MB added by `analytics`, `export` and `visualization`.

## Candidates for making it smaller

This section combines the measurements above with a second analysis of the same commit, made on the same machine with vulture 2.16, deptry 0.25.1, `ruff check src --select ARG`, an import graph and a comparison of function bodies. Its commands:

- `vulture src/ --min-confidence 60`, also with `tests/ examples/ scripts/ benchmarks/` added, then `grep -rnw NAME .` for each hit;
- import times as `time.perf_counter()` around the `import` statement, median of 9 fresh processes (load average 4 to 8, so read them as plus or minus 20 ms);
- dependency sizes from installed file sizes in a fresh virtual environment holding the built wheel: "unique" is what leaves the install when that one dependency line is removed.

Sizes in MB below are 1,024-based, like the rest of this page; the second analysis counted in millions of bytes and its figures are converted. Line counts are its counts of the code concerned, not of a finished patch.

### Ranked candidates

Ranked within three groups: installed size, import time, then lines and files. "Decision" means a maintainer has to choose, because behaviour, a documented install target or an importable name is affected. Nothing public is proposed for removal here.

| # | What | Evidence | Saving | Risk | Status |
|---|---|---|---|---|---|
| 1 | Jupyter packages in the `standard` extra | no import in the package; fresh install per extra | about 170 MB, 71 distributions | changes what `pyeuropepmc[standard]` installs | decision |
| 2 | `mcp` to an extra | imported only under `mcp/`; unique size | 25.8 MB, 22 distributions (15.2 MB is cryptography) | plain `pyeuropepmc-mcp` and the `uvx` entry in `server.json` stop working on a base install | decision |
| 3 | `rapidfuzz` to an extra | one import, in `utils/text_match.py`, which no other module calls | 11.6 MB, 1 distribution | the public matching functions would need the extra | decision |
| 4 | `typer` to an extra | imported only under `cli/` | 11.0 MB, 7 distributions | the CLI is an entry point | decision |
| 5 | `rdflib` and `pyyaml` to the `rdf` extra | imported by `mappers/` and the annotation-to-RDF code | 7.3 MB, 4 distributions | RDF mapping would need the extra | decision |
| 6 | `requests-cache`, the `langchain` meta-package, `tornado` in extras | no import of any of them in the package | about 0.9 MB and 1.1 MB; `tornado` not measured | documented extras change | decision |
| 7 | `beautifulsoup4`, `tqdm`, `python-dotenv` | one to two call sites each | 0.9, 0.4 and 0.1 MB | parsing, progress output and `.env` lookup could differ | decision |
| 8 | `tenacity` | no import in `src/`, `tests/`, `examples/` or `scripts/` | 0.2 MB; direct base dependencies 17 to 16 | low | draft PR #602 |
| 9 | Lazy imports of the MCP server and `agentic/llm_client.py` | `python -X importtime -c "import pyeuropepmc.mcp.server"` | not re-measured here | low | PR #535 |
| 10 | LangGraph import in `cli/claim.py` moved into the commands | `import pyeuropepmc.cli`, agentic extra installed | 624 to 272 ms | low | draft PR #599 |
| 11 | Lazy cache, client and exception exports in `__init__.py` | `import pyeuropepmc` with the three imports removed | up to about 105 ms (120 to 15) | changes the public package module; first use still pays | decision |
| 12 | Type-only import in `features/fulltext/index.py` | `import pyeuropepmc.features.fulltext` | 214 to 144 ms | low | draft PR #601 |
| 13 | Private code with no caller anywhere, including tests | vulture and `grep -rnw` | about 500 lines | low | partly prepared, not proposed (below) |
| 14 | Private code that only tests call | vulture with and without `tests/` | about 290 lines plus their tests | removes tests | decision |
| 15 | Two Unpaywall clients | both public, different base classes (#574) | about 200 lines | public classes | decision |
| 16 | Identical helpers in `mappers/` and the parsers | comparison of function bodies | 158 lines in four groups | low | part in draft PR #600 |
| 17 | The same public methods repeated across clients (`export_results`, cache methods, progress callbacks) | comparison of function bodies | about 180 lines | public methods would move to a mixin | decision |
| 18 | Re-export module `features/literature/query.py` and `generate_compact_institution_id` | no caller in the repository; both are importable names | about 110 lines | needs a deprecation period | decision |
| 19 | `mcp/README.md` inside the wheel and sdist | no runtime read; `python -m build` | about 10 KB of the wheel | low | draft PR #603 |
| 20 | Large tracked files that are not shipped | `git ls-files` and file sizes | see the list below | some are used by tests or guides | decision |

Checked and not proposed: `backoff` (replacing it did not reduce import time), `mcp/data/mesh_common.json` (64.0 KB of runtime data), `benchmark/` and `ui/` (public CLI command and documented web UI), and `defusedxml`, `diskcache`, `cachetools`, `requests`, `search-query` and `pydantic`.

### Changes already proposed

Draft pull requests, with the figures they give:

- #599: import LangGraph in the CLI only when a claim command runs, about 670 to 300 ms. The second analysis measured 624 to 272 ms with the method above, and section a) has 631 ms for `pyeuropepmc.cli` today as the sum of `-X importtime` self times. The three were taken in separate runs.
- #600: share duplicated mapper and parser helpers, +16/-66 lines. It covers part of row 16; the identical methods in `mappers/semantic_enrichment.py` and `mappers/provenance.py` (about 80 lines) and `_is_valid_uri` (27 lines) are not in it.
- #601: import `LiteratureResult` in the full-text index only for type checking, 225 to 145 ms (second analysis: 214 to 144 ms).
- #602: remove `tenacity`, 17 to 16 direct base dependencies.
- #603: leave the MCP README out of the wheel and sdist; the wheel goes from 955,422 to 945,172 bytes. A trial build in the second analysis gave 945,159 bytes. The 955,422 bytes are the 933.0 KB of section e).

Earlier: #535 imports parts of the MCP server and the LLM client lazily.

Removal of dead private code is prepared but not yet proposed: 113 lines once files changed by open pull requests are excluded, out of about 500 found. The rest waits for those pull requests.

### Needs a decision

- Move `mcp`, `typer`, `rapidfuzz`, `rdflib` and `pyyaml` to extras? Together they account for most of the base dependency size, and a bare install would lose the features named in rows 2 to 5.
- Keep the Jupyter packages in the `standard` extra?
- Make the core exports of `pyeuropepmc/__init__.py` lazy?
- Delete private code that only tests use, with those tests? One such method, `_text_excluding`, is also described in [XML parser internals](xml-parser-internals.md).
- Merge the two Unpaywall clients (#574)?
- Deprecate, then remove, public names with no caller in the repository? Code outside it may import them.
- Remove large tracked files? They are not in the wheel or sdist. In millions of bytes of checkout: `benchmark_xmls/` 7.0 (used by the parser benchmark), `examples/` 5.6, `docs/` 1.6 (of it a third-party PDF of 0.9), `test_output/` 1.2 (the directory name appears in tests, so check first), `analysis_results/` 0.1, and the small `issues/` folder and `REFACTORING_SUMMARY.md`. History is 16.7 million bytes, so this shrinks checkouts more than clones.

Some public parameters are accepted and then ignored, among them `use_cache` in the ORCID, Semantic Scholar and Europe PMC enrichment clients, `timeout` in `figures.py` and `progress_callback` in `benchmark/dataset.py`. These look like defects to fix rather than code to remove, and also need a decision.

### Performance findings outside size

- `LiteratureMerger.merge_results` cost grows roughly with the square of the input: 16.4 s for 1,000 records (median of 5) and 1,671 s for 10,000 (timed once). Title comparison with `difflib.SequenceMatcher` takes most of it.
- Records without `publication_year` are all compared with each other: 1,000 records took 88 s (one run).
- In full extraction of the 795 KB article, the regular expression search run once per reference takes 335 of the 430 ms of reference parsing (profiled).
- Suspected defect: `QueryBuilder(validate=True)` raises `QueryBuilderError` for a query with `date_range`, because the validator parses the query as PubMed syntax and rejects the year range.

The commands for these are in section c) and under Observations.
