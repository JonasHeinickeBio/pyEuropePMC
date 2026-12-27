# Component specifications

"As built" means that each file describes what the code does at main commit `d90f3da1`. Signatures and defaults are taken from the source. Where older documentation differs, the code is followed and the difference is listed under known gaps. Planned work is in `planned/`. Overview: [ARCHITECTURE.md](../ARCHITECTURE.md).

Paths below are under `src/pyeuropepmc/` unless they start at the repository root.

| Component | File | Source paths |
|---|---|---|
| Core: HTTP, retries, errors, logging, configuration | [core.md](core.md) | `core/`, `features/common/`, `utils/`, `__init__.py` |
| Search and query helpers (MeSH, PICO) | [search.md](search.md) | `features/literature/search.py` and related, `features/review/` |
| Article | [article.md](article.md) | `features/literature/article.py` |
| Full text, downloads, FTP and bulk | [fulltext.md](fulltext.md) | `features/fulltext/`, `features/literature/ftp_downloader.py` |
| Annotations | [annotations.md](annotations.md) | `features/literature/annotations.py`, `features/fulltext/annotation_parser.py` |
| Other sources and unified search | [sources-unified-search.md](sources-unified-search.md) | `features/search/`, `features/literature/adapters.py`, `features/enrich/merger.py` |
| Enrichment | [enrichment.md](enrichment.md) | `features/enrich/` |
| Cache | [cache.md](cache.md) | `cache/` |
| Bibliography and claims | [bibliography-claims.md](bibliography-claims.md) | `features/bibliography/`, `claims/` |
| Mappers, RDF, pipeline, models and builders | [mappers-rdf.md](mappers-rdf.md) | `mappers/`, `pipeline.py`, `models/`, `builders/` |
| Citations | [citations.md](citations.md) | `features/citations/walker.py` |
| Export, analytics, storage, text matching | [export-analytics.md](export-analytics.md) | `features/analytics/`, `storage/`, `utils/` |
| Agentic (LLM) layer | [agentic.md](agentic.md) | `agentic/`, `prompts/` |
| CLI | [cli.md](cli.md) | `cli/` |
| Web UI | [ui.md](ui.md) | `ui/` |
| MCP server | [mcp-server.md](mcp-server.md) | `mcp/` |
| Benchmark | [benchmark.md](benchmark.md) | `benchmark/` |
| Packaging and CI | [packaging-ci.md](packaging-ci.md) | `pyproject.toml`, `.github/workflows/`, `tests/` |

## Heading scheme

Component files use these headings where applicable:

1. `Status: as built (main d90f3da1)` and source paths
2. Purpose
3. Public interface
4. Inputs and outputs
5. Invariants and error behaviour
6. Limits and measured figures (measured values only)
7. Tests
8. Known gaps on main

A component may add a configuration section. "Not determined" marks what could not be established by reading the code.

## Target specifications (to build)

As built: the component files above describe the code that is on `main`.
To build: the files below describe the intended behaviour of tasks that are not implemented yet.

| File | Tasks |
|---|---|
| [planned/api.md](planned/api.md) | TASK-33, TASK-34, TASK-35, TASK-36, TASK-37, TASK-38, TASK-39 |
| [planned/audit-remainder.md](planned/audit-remainder.md) | TASK-24, TASK-25, TASK-27 |
| [planned/docs-refactoring.md](planned/docs-refactoring.md) | TASK-32 |
| [planned/follow-up-fixes.md](planned/follow-up-fixes.md) | TASK-06, TASK-07, TASK-08, TASK-10, TASK-11, TASK-12, TASK-13, TASK-14, TASK-15, TASK-16, TASK-17, TASK-18, TASK-19, TASK-20, TASK-21, TASK-22, TASK-41, TASK-42, TASK-43, TASK-44 |
| [planned/quality.md](planned/quality.md) | TASK-09, TASK-28, TASK-29 |
