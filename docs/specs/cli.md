# CLI

Status: as built (main d90f3da1)

Source paths (under `src/pyeuropepmc/cli/`): `__init__.py`, `__main__.py`, `benchmark.py`, `claim.py`, `normalize.py`, `unified_search.py`; not registered: `agentic.py`

Back to [ARCHITECTURE.md](../ARCHITECTURE.md) and the [spec index](README.md).

## Purpose

Typer command line over selected features. There are no commands for plain Europe PMC search, article or full-text download.

## Entry points

| Invocation | Target |
|---|---|
| `pyeuropepmc` | `pyeuropepmc.cli:app` |
| `python -m pyeuropepmc`, `python -m pyeuropepmc.cli` | same app |
| `pyeuropepmc-mcp` | `pyeuropepmc.mcp.server:_main_entry` ([mcp-server.md](mcp-server.md)) |

A `.env` file is loaded before the commands are imported ([core.md](core.md)). `pyeuropepmc` with no arguments shows help. Groups: `benchmark`, `claim`, `normalize`, `unified_search`; command `mcp`.

## `pyeuropepmc mcp`

Passes all remaining arguments, including `--help`, to the MCP server parser.

## `pyeuropepmc unified_search`

| Command | Arguments and options (default) |
|---|---|
| `search QUERY` | `-s/--source` repeatable (`europepmc`, `pubmed`, `arxiv`); `-l/--limit` (25); `-m/--mode` (`BALANCED`; see known gaps); `-o/--output` JSON file |
| `compare-sources QUERY` | `-s/--source` (`europepmc`, `pubmed`, `arxiv`); `-l/--limit` (10) |

`search` prints a deduplication summary, match levels, per-source times and five records. `--output` writes `{query, sources, limit, dedup_mode, summary, results:[{title, source, doi, pmid, publication_year}]}`. Errors print a traceback and exit 1.

## `pyeuropepmc normalize`

Needs `rich` (installed with `typer`).

| Command | Arguments and options (default) |
|---|---|
| `text INPUT_PATH` | `-o/--output` (stdout); `--no-entities`, `--no-markup`, `--no-sections`, `--no-ids`; `--remove-structural/--no-remove-structural` (off) |
| `sections INPUT_PATH` | `-o/--output`; `--no-entities`, `--no-markup`, `--no-sections` |
| `bioc INPUT_PATH` | `-o/--output` |
| `classify HEADING` | none |
| `batch INPUT_DIR OUTPUT_DIR` | `--output-format` (`text`; `text`, `sections`, `bioc`); `--no-entities`, `--no-markup`, `--no-sections`; `--recursive/--no-recursive` (off) |

## `pyeuropepmc claim`

`verify` and `stream` need the `agentic` extra (exit 1 without LangGraph). Text comes from `--file`, else the argument, else stdin.

| Command | Arguments and options (default) |
|---|---|
| `verify [TEXT]` | `-F/--file`; `-a/--auto-accept` (off); `--llm/--no-llm` (on); `-f/--bib-format` (`bibtex`; `bibtex`, `ris`, `json`); `-p/--parallel` (0); `-r/--max-retries` (2); `-o/--output` (`text`; `text`, `json`, `quiet`) |
| `stream [TEXT]` | the same without `--output` |
| `serve` | `-h/--host` (`127.0.0.1`); `-p/--port` (5000); `-d/--debug` (off). Starts the Flask UI ([ui.md](ui.md)) |

## `pyeuropepmc benchmark`

| Command | Arguments and options (default) |
|---|---|
| `list-datasets` | `-v/--verbose` |
| `dataset-info NAME` | none |
| `download NAME` | `-d/--data-dir`; `-f/--force` |
| `run DATASET_NAME` | `-d/--data-dir`; `-l/--local-path`; `-n/--limit`; `-o/--output`; `-p/--profile`; `-m/--profile-memory`; `-s/--skip-errors/--no-skip-errors` (on). `DATASET_NAME` `local` uses `--local-path` |
| `run-file FILEPATH` | `-o/--output` |
| `profile FILEPATH` | `-t/--top` (20) |
| `profile-memory FILEPATH` | `-t/--top` (15) |
| `report FILEPATH` | `-v/--verbose` |
| `fetch-xmls` | `-t/--target` (55); `-o/--output-dir` (`benchmark_xmls/xml`); `-r/--rate-limit` (0.5) |
| `run-extra` | `-d/--xml-dir` (`benchmark_xmls/xml`); `-o/--output` (`benchmark_xmls/benchmark_results.json`) |

## Not registered

`cli/agentic.py` defines a click group `agentic` that no module imports:

| Command | Options |
|---|---|
| `cite-analyze DOI` | `--use-llm/--no-use-llm`, `--format json|text` |
| `screen-papers` | `-q/--query` (required), `-i/--include`, `-x/--exclude`, `--use-llm`, `--format` |
| `analyze-question` | `-q/--question` (required), `--expand/--no-expand`, `--use-llm`, `--format` |
| `analyze-preprint PMCID` | `--use-llm`, `--format` |
| `literature-review` | `-q/--question` (required), `-o/--prisma-output`, `--use-llm`, `--format` |
| `knowledge-graph` | `-p/--papers`, `--use-llm`, `--format` |
| `clinical-trials` | `-q/--query`, `-p/--paper-id`, `--use-llm`, `--format` |

`claims/cli.py` (`cli_main`) also has no entry point.

## Invariants and error behaviour

Missing `typer` raises `OptionalDependencyError` at import. `benchmark`, `claim` and `normalize` failures use `typer.Exit(code=1)`; `unified_search search` prints a traceback and calls `sys.exit(1)`; `compare-sources` has no error handling.

## Limits and measured figures

No measured figure.

## Tests

`tests/cli/` (`test_cli_app.py`, `test_claim_detail_output.py`, `test_normalize.py`), `tests/test_main.py`, `tests/benchmark/test_benchmark_cli_and_runner_fixes.py`.

## Known gaps on main

- `agentic` group: not wired (`cli/__init__.py:36-58`), its closing comment says `pyproject.toml` registers it, and its calls pass arguments that the agent methods do not accept (`cli/agentic.py:56-205` against `agentic/agents.py:143-810`).
- `unified_search search --mode` accepts `1` (BALANCED), `2` (FOCUSED) and `3` (RELAXED); the names shown in the help text are rejected. Typer builds the choice from the `auto()` values (read in typer 0.24.1; `poetry.lock` has 0.29; not run).
- `docs/migration/v1-to-v2.md:208` shows `pyeuropepmc benchmark run` without the required dataset name.

See ARCHITECTURE.md, section [2.8 Partial or broken on main](../ARCHITECTURE.md#28-partial-or-broken-on-main).
