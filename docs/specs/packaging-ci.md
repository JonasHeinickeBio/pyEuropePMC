# Packaging and CI

Status: as built (main d90f3da1)

Source paths: `pyproject.toml`, `poetry.lock`, `requirements.txt`, `.pre-commit-config.yaml`, `.github/workflows/`, `server.json`, `Makefile`, `tox.ini`, `tests/conftest.py`

Back to [ARCHITECTURE.md](../ARCHITECTURE.md) and the [spec index](README.md).

## Purpose

Build, dependencies, release, automated checks and test layout.

## Package

| Item | Value |
|---|---|
| Name, version | `pyeuropepmc` 4.8.2 |
| Python | `>=3.11.5,<4.0` |
| Build backend | `poetry-core`; dependencies in `[tool.poetry.dependencies]` |
| Scripts | `pyeuropepmc`, `pyeuropepmc-mcp` ([cli.md](cli.md)) |
| Dev tools | PEP 735 group `dev` |
| MCP registry | `server.json`: `io.github.JonasHeinickeBio/pyeuropepmc`, `uvx` with argument `mcp`, stdio |

Core dependencies: backoff, beautifulsoup4, cachetools, click, defusedxml, diskcache, mcp (`>=1.20,<4`), pydantic (`>=2.7.4`), python-dotenv, pyyaml, rapidfuzz, rdflib, requests, search-query, tenacity, tqdm, typer.

| Extra | Packages |
|---|---|
| `analytics` | numpy, pandas |
| `visualization` | matplotlib, numpy, pandas, seaborn |
| `export` | pandas, tabulate, xlsxwriter |
| `rdf` | none |
| `ui` | flask, tornado |
| `signing` | cryptography |
| `bibliography` | bibtexparser |
| `zotero` | pyzotero |
| `agentic` | jinja2, langchain, langchain-openai, langgraph, openai |
| `semanticscholar`, `enrichment` | semanticscholar |
| `benchmark` | huggingface-hub |
| `standard` | ipykernel, ipython, ipywidgets, jupyterlab, matplotlib, notebook, numpy, pandas, requests-cache, rich, seaborn, tabulate, xlsxwriter |
| `all` | 25 packages covering the extras above |

## Workflows (`.github/workflows/`)

| File | Trigger | Jobs |
|---|---|---|
| `cdci.yml` | push main, PR, merge group, manual | quality, test (Python 3.11, all extras, coverage), code-health |
| `unit-tests.yml` | push main, PR, merge group, manual | light-core, mcp-sdk-1x |
| `python-compatibility.yml` | push main, PR, merge group, weekly, manual | syntax check and tests, Python 3.11-3.13, OS matrix |
| `integration-tests.yml` | push main, daily, manual | functional tests (`-m functional --run-integration`) |
| `release.yml` | tag `v*`, manual (testpypi or pypi) | verify, build, attest, publish, github-release, publish-mcp-registry |
| `changelog.yml` | tag `v*.*.*`, manual | changelog entry |
| `changelog-check.yml` | PR touching the changelog or its checker | check |
| `deploy-docs.yml` | `docs/**` on push main or PR, manual | build, deploy |
| `zizmor.yml` | workflow changes on push main, every PR, merge group, weekly, manual | workflow security lint |
| `benchmark.yml` | weekly, manual | run benchmarks, update README and history |
| `europepmc-health.yml` | every 30 minutes, manual | probe |
| `analyze_repo.yml` | weekly, manual | analyse and suggest issues |
| `enhanceIssue.yml`, `summary.yml`, `greetings.yml`, `labeler.yml`, `stale.yml` | issue, PR or schedule | repository housekeeping |

## Pre-commit

ruff and ruff-format (`rev: v0.17.7`), bandit, file checks, pygrep hooks, zizmor, mypy, `poetry check --lock`, export of `requirements.txt`.

## Quality settings (`pyproject.toml`)

- ruff: line length 99, banned-API list, mccabe 15.
- mypy: strict, `python_version` 3.12; `ignore_errors` for `agentic.*`, `claims.*`, `cli.claim`, `cli.agentic`, `ui.*`, `prompts.*`.
- coverage: branch, `fail_under = 75`.

## Tests

- pytest addopts: `-ra -q --strict-markers --disable-socket --allow-unix-socket --timeout=120 -m 'not slow and not functional and not network and not benchmark and not e2e'`; `asyncio_mode = auto`; `pythonpath` includes `tests/mcp`.
- Markers: `slow, integration, unit, network, functional, benchmark, e2e, gui, model`.
- `tests/conftest.py` marks by path and name; unmarked tests become `unit`; network categories get sockets back. Options `--run-real`, `--run-integration`. A live-service outage (timeouts, HTTP 502-504) turns functional, network and integration failures into skips.
- Directories under `tests/`: `agentic, article, base, benchmark, builders, cache, claims, cli, core, exceptions, extensions, features, filters, fixtures, ftp_downloader, integration, mappers, mcp, models, parser, scripts, security, storage, unit, utils`.
- `tests/fixtures/fulltext_downloads/*.pdf|*.xml` are stored with Git LFS.
- Makefile targets include `lint, format, quality, test, test-coverage, quality-full`; `tox.ini` has `lint`, `type-check`, `integration` environments.

## Limits and measured figures

The whole default test suite takes about 3 minutes on a Linux test server (all extras installed).

## Known gaps on main

- `.pre-commit-config.yaml` pins ruff `v0.17.7` with a comment that it is the version `poetry.lock` resolves; `poetry.lock` has 0.17.8.
- `rdfizer` and `sentence_transformers` are used as optional imports but are in no extra.
- No import of `requests-cache` or `tornado` was found; `tenacity` is declared with no direct import found.

See ARCHITECTURE.md, section [2.8 Partial or broken on main](../ARCHITECTURE.md#28-partial-or-broken-on-main).
