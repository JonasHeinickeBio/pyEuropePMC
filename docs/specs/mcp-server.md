# MCP server

Status: as built (main d90f3da1)

Source paths (under `src/pyeuropepmc/mcp/`): `server.py` (tools, resources, prompts, CLI), `_auth.py`, `_query.py`, `_pico.py`, `_mesh.py`, `_batch.py`, `_export.py`, `_analytics.py`, `_annotations.py`, `_links.py`, `_enrich.py`, `_fulltext.py`, `_openaccess.py`, `_pdf.py`, `_rhetoric.py`, `_status.py`, `_prompts.py`, `data/`, `README.md`

Back to [ARCHITECTURE.md](../ARCHITECTURE.md) and the [spec index](README.md).

## Purpose

Exposes search, records, citations, full text, annotations, query building, export, service status, LLM analysis and BibTeX helpers to MCP clients as server `pyeuropepmc-mcp`: 48 tools, 3 resources, 3 prompts.

## Server and transport

`pyeuropepmc-mcp` or `pyeuropepmc mcp`. Entry `_main_entry(argv: list[str] | None = None)`. MCP SDK 2.x (`MCPServer`) with a fallback to 1.x (`FastMCP`).

| Option | Environment variable | Default |
|---|---|---|
| `--transport stdio\|sse\|streamable-http` | `PYEUROPEPMC_MCP_TRANSPORT` | `stdio` |
| `--host` | `PYEUROPEPMC_MCP_HOST` | `127.0.0.1` |
| `--port` | `PYEUROPEPMC_MCP_PORT` | `8000` |
| `--allowed-host` (repeatable; SDK 2.x only) | `PYEUROPEPMC_MCP_ALLOWED_HOSTS` (comma separated) | none |
| `--auth-token-file PATH` | `PYEUROPEPMC_MCP_AUTH_TOKEN_FILE` | none |
| (no option) | `PYEUROPEPMC_MCP_AUTH_TOKEN` (comma separated) | none |
| `--generate-token` | | prints a token and exits |
| `--log-level` | `PYEUROPEPMC_MCP_LOG_LEVEL` | `INFO`, to stderr |

A token value on the command line (`--auth-token`) is refused.

### Authentication (`_auth.py`)

- Applies to the HTTP transports only. With a token, each request needs `Authorization: Bearer <token>`; otherwise 401. WebSocket is closed with code 1008.
- Tokens: at least 16 printable ASCII characters without spaces (`MIN_TOKEN_CHARS`); constant-time comparison of SHA-256 digests; several tokens allow rotation.
- A configured but empty variable or token file stops the start.
- Without a token on a non-loopback host the server starts and logs a warning.

### Other environment variables

| Variable | Used for |
|---|---|
| `UNPAYWALL_EMAIL`, else `CROSSREF_EMAIL` | `find_open_access`, `download_papers_pdf`, Unpaywall in `enrich_paper`, the Unpaywall XML fallback behind `get_paper_fulltext` |
| `OPENALEX_EMAIL` | `enrich_paper` |
| `SEMANTIC_SCHOLAR_API_KEY` | `enrich_paper`, `citation_snowball`, the `semantic_scholar` source of `unified_search`, the DOI route of `download_papers_pdf` |
| `CORE_API_KEY` | the `core` source of `unified_search` |
| `PYEUROPEPMC_MCP_DOWNLOAD_DIR` | PDF folder, default `~/Downloads/pyeuropepmc` |
| `OPENAI_API_KEY`, `OPENAI_MODEL`, `OPENAI_BASE_URL` | LLM tools ([agentic.md](agentic.md)) |

## Tools

`*` marks a required parameter. Ranges are declared limits. All tools are annotated read-only except `clear_cache` and `download_papers_pdf`. `local` tools have `openWorldHint=False`.

Shared parameter sets used below:

- `ID3` = `pmcid: str = ""`, `pmid: str = ""`, `doi: str = ""` (give one).
- `FILTERS` = `date_from: str = ""`, `date_to: str = ""` (YYYY, YYYY-MM or YYYY-MM-DD), `open_access: bool = False`, `has_fulltext: bool = False`, `source: str = ""`.

### Search and records

| Tool | Parameters |
|---|---|
| `unified_search` | `query*: str`; `sources: list[str] \| None = None`; `limit: int = 25` (1-200, per source); `diagnostics: bool = False` |
| `search_papers` (titled Legacy) | `query*`; `limit: int = 25` (1-1000); `sort: str = ""`; `result_type: str = "core"`; FILTERS; `synonym: bool = False` |
| `count_papers` | `query*`; FILTERS; `synonym: bool = False` |
| `get_paper_details` | `pmid: str = ""`, `pmcid: str = ""`, `doi: str = ""` |
| `get_papers_batch` | `ids*: list[str]` (1-100); `fields: list[str] \| None = None` |
| `search_authors` | `query*`; `limit: int = 25` (1-1000) |
| `clinical_trial_search` | `query: str = ""`; `condition`, `intervention`, `status: str \| None = None`; `limit: int = 25` (1-1000) |

Batch fields: `id, source, pmid, pmcid, doi, title, authors, journal, year, cited_by, is_open_access, pub_types, abstract`; default is all but the last two.

### Query (`local` except `evaluate_query`, `mesh_expand`)

| Tool | Parameters |
|---|---|
| `validate_query` | `query*: str` |
| `build_query` | `all_of`, `any_of`, `none_of: list[str] \| None = None`; FILTERS; `cites: str = ""` |
| `translate_query` | `query*`; `target: "pubmed"\|"arxiv"\|"openalex"\|"semantic_scholar"\|"crossref" = "pubmed"` |
| `evaluate_query` | `query*`; `included_pmids*: list[str]` (1-200); `excluded_pmids: list[str] \| None = None` (max 200) |
| `pico_decompose` | `question*: str` (min 3 characters); `framework: str = "PICO"` (PICO, PICOS, PICOT, SPIDER); `query_elements: list[str] \| None = None`; `mesh: bool = False` |
| `mesh_expand` | `terms*: list[str]` (1-20); `use_api: bool = False`; `combine: str = "and"`; `max_entry_terms: int = 6` (0-20); `time_budget: float = 30` (2-120 s) |

### Citations

| Tool | Parameters |
|---|---|
| `get_paper_citations` | `pmid*: str`; `limit: int = 100` (1-1000); `source: str = "MED"` |
| `get_paper_references` | `article_id*: str`; `source: str = "MED"`; `limit: int = 100` (1-1000) |
| `citation_snowball` | `identifier*: str`; `strategy: "forward"\|"backward"\|"both" = "forward"`; `max_papers: int = 50` (1-1000); `max_depth: int = 1` (0 = direct neighbours of the seed only; 1 also walks their neighbours; no unlimited value); `min_citations: int = 0` |

### Full text and files

| Tool | Parameters |
|---|---|
| `get_paper_fulltext` | ID3; `format: "markdown"\|"sections"\|"outline" = "markdown"`; `sections: list[str] \| None = None`; `include_references: bool = False`; `max_chars: int = 30000` (1000-500000) |
| `get_papers_fulltext_batch` | `ids*: list[str]` (1-20); `sections: list[str] \| None = None`; `max_chars_per_paper: int = 8000` (1000-100000); `max_total_chars: int = 60000` (1000-300000) |
| `paper_figures` | ID3; `include_tables: bool = True`; `include_supplements: bool = True` |
| `tag_paper_sentences` | ID3; `roles`, `sections: list[str] \| None = None`; `min_confidence: float = 0.3` (0-1); `max_chars: int = 30000` (1000-500000); `use_llm: bool = False` |
| `fulltext_index_query` (`local`) | `query*: str`; `limit: int = 25` (1-1000); `index_path: str \| None = None` |
| `download_papers_pdf` | `ids*: list[str]` (1-20); `overwrite: bool = False` |
| `find_open_access` | `doi: str = ""`, `pmid: str = ""`, `pmcid: str = ""` |

### Annotations, links, enrichment

| Tool | Parameters |
|---|---|
| `get_paper_annotations` | ID3; `annotation_type`, `section`, `provider: str = ""`; `limit: int = 50` (1-1000) |
| `find_papers_by_entity` | `entity*: str`; `annotation_type`, `section`, `provider: str = ""`; `limit: int = 5` (1-8); `cursor: str = ""` |
| `get_paper_data_links` | ID3; `category`, `scheme: str = ""`; `limit: int = 100` (1-1000) |
| `get_paper_lab_links` | ID3; `provider: str = ""` |
| `enrich_paper` | ID3; `sources: list[str] \| None = None`; `include: list[str] \| None = None`; `time_budget: float = 30` (2-120 s); `ror_details: bool = False` |

### Analytics and export

| Tool | Parameters |
|---|---|
| `analyze_search` | `query*`; `metrics: list[str] \| None = None`; `limit: int = 500` (1-1000); `top_n: int = 10` (1-100); `sort: str = ""`; FILTERS; `year_window: int = 30` (1-60) |
| `export_papers` | `format: "bibtex"\|"ris"\|"csl-json"\|"csv"\|"json"\|"markdown" = "bibtex"`; `query: str = ""` or `ids: list[str] \| None = None` (max 200); `limit: int = 100` (1-1000); `skip: int = 0` (0-999); `fields: list[str] \| None = None`; `include_abstract: bool = False`; `max_chars: int = 60000` (1000-500000) |

### Service

| Tool | Parameters |
|---|---|
| `epmc_status` | none |
| `cache_status` (`local`) | none |
| `clear_cache` | `scope*: "search"\|"article"\|"annotations"\|"xml"\|"all"` |

### LLM (need the `agentic` extra and a provider)

| Tool | Parameters |
|---|---|
| `analyze_citations` | `pmid*`; `context: str = "general"`; `task: str = "Provide a comprehensive analysis of the citation context for this paper."` |
| `compare_citations` | `pmid1*`, `pmid2*`; `task: str = "Compare these two papers and their citations."` |
| `summarize_citations` | `pmid*`; `citation_count: int = 0` |
| `paper_screening` | `query*`; `inclusion_criteria*`, `exclusion_criteria*: list[str]`; `limit: int = 25` (1-500) |
| `research_question_analysis` | `research_question*`; `time_frame: str = "all"` |
| `preprint_analysis` | `pmid*`; `preprint_server: str = ""` |
| `literature_review` | `research_topic*`; `key_concepts*: list[str]`; `time_frame: str = "all"`; `excluded_topics: list[str] \| None = None` |
| `knowledge_graph` | `research_domain*`; `entities`, `relationships: list[str] \| None = None` |

### BibTeX and references

| Tool | Parameters |
|---|---|
| `bib_parse_string`, `bib_validate`, `bib_to_ris`, `bib_to_csl` (`local`) | `content*: str` |
| `bib_merge` (`local`) | `libraries*: list[str]` |
| `ref_resolve_doi` | `doi*: str` |
| `ref_resolve_pmid` | `pmid*: str` |

## Resources and prompts

| Resource | Content |
|---|---|
| `epmc://paper/{pmcid}` | full text |
| `epmc://paper/{pmcid}/references` | reference list |
| `epmc://paper/{pmcid}/outline` | outline as JSON |

| Prompt | Arguments |
|---|---|
| `literature_review` | `topic: str`, `years: str = ""`, `max_papers: int = 20` |
| `critical_appraisal` | `pmcid: str` |
| `citation_trace` | `pmid: str`, `direction: str = "both"` |

## Inputs and outputs

- Most tools return `dict[str, Any]`. `search_papers`, `search_authors`, `get_paper_citations` and `bib_to_csl` return a list; `bib_to_ris` returns a string.
- `download_papers_pdf` writes `<PMCID>.pdf` (or a name derived from the DOI) and appends to `manifest.jsonl` in the download folder; at most 100 MiB per file (`_pdf.py`, `MAX_PDF_BYTES`).

## Invariants and error behaviour

- Failures are raised as `ToolError` (`isError: true` to the client); resources convert it to `ResourceError`.
- A tool whose optional dependency is missing stays listed and answers with the install command.
- Clients are built once per process, lazily, behind a lock (`server.py`, `_Lazy`), with caching enabled for the search, article and annotations clients. Blocking work runs through `_run_blocking`.
- `enrich_paper` and `mesh_expand` (with `use_api`) are bounded by `time_budget`.
- Retries, rate limits and timeouts are those of the underlying clients ([core.md](core.md)).

## Limits and measured figures

Measured on main: importing the server module takes 1.61 s, loads 2014 modules and has 112.5 MB peak RSS on a Linux test server (all extras installed). Draft PR #535 (proposed, not merged) lowers these figures.

## Tests

`tests/mcp/unit/` (`test_mcp_*.py`), `tests/mcp/e2e/` (marker `e2e`, not in the default run). A CI job runs against MCP SDK 1.x.

## Known gaps on main

- The `citation_snowball` parameter description says `max_depth` 0 = no limit; the walker returns only direct neighbours for 0 (`features/citations/walker.py`, `_walk`).
- `fulltext_index_query` opens a new `FullTextIndex` on each call; no code in the package was found that fills the index.
- `fulltext_index_query` is annotated read-only but opens the index with `create=True`, so it can create the database file (`features/fulltext/index.py:215`).
- HTTP transports are open unless a token is configured; no rate limit per client.
- `tag_paper_sentences use_llm=true` is stated in `docs/features/mcp-server.md` to be tested with a fake client only.

See ARCHITECTURE.md, section [2.8 Partial or broken on main](../ARCHITECTURE.md#28-partial-or-broken-on-main).
