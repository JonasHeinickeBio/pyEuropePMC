# Architecture and completion plan

State of this page: `main` at `d90f3da1` (4.8.2) and the draft pull requests open on 25 December 2026.
Sections 2 to 5 each say whether they describe built, proposed or unbuilt code.
Component details are in the [specifications](specs/README.md); target specifications for unbuilt work are in `specs/planned/`.

Contents: [Purpose and context](#1-purpose-and-context), [Built](#2-built-on-main),
[Proposed](#3-proposed-not-merged), [Missing](#4-what-is-missing-to-finish), [Plan](#5-the-plan),
[Decisions and risks](#6-open-decisions-and-risks).

## 1. Purpose and context

pyEuropePMC is a Python client for Europe PMC and related literature services.
It searches, retrieves open access full text, parses JATS XML and walks citations.
It also builds bibliographies, maps articles to RDF and checks claims against the literature.
The same code is reachable as a library, a command line, a local review web page and an MCP server.
It is published on PyPI as `pyeuropepmc` under the MIT licence and supports Python 3.11.5 to 3.13.

```mermaid
flowchart LR
    lib["Library users"]
    shell["Command line users"]
    browser["Review UI in a browser"]
    mcpc["MCP clients"]
    pkg["pyeuropepmc"]
    epmc["Europe PMC<br/>www.ebi.ac.uk, europepmc.org, ftp.ebi.ac.uk"]
    search["Search sources<br/>NCBI, arXiv, ClinicalTrials.gov, Zenodo, DOAJ, DBLP, HAL, CORE"]
    meta["Metadata<br/>Crossref, DataCite, OpenAlex, Semantic Scholar, ORCID, iCite, ROR, Unpaywall"]
    oa["Other full text<br/>PMC Open Access on AWS, NCBI, bioRxiv, medRxiv"]
    mesh["NLM MeSH<br/>id.nlm.nih.gov"]
    zot["Zotero"]
    llm["OpenAI compatible LLM API"]
    hf["Hugging Face datasets"]
    lib --> pkg
    shell --> pkg
    browser --> pkg
    mcpc --> pkg
    pkg --> epmc
    pkg --> search
    pkg --> meta
    pkg --> oa
    pkg --> mesh
    pkg --> zot
    pkg --> llm
    pkg --> hf
```

Zotero and the LLM API are used only when the matching extra is installed and credentials are set.
Hugging Face serves the benchmark datasets.

## 2. Built on `main`

Status: as built on main (`d90f3da1`).

Paths below are relative to `src/pyeuropepmc/`.

### 2.1 Layers

```mermaid
flowchart TB
    subgraph front ["Front ends"]
        cli["cli/"]
        ui["ui/app.py"]
        mcp["mcp/server.py"]
    end
    subgraph flows ["Workflows"]
        agentic["agentic/"]
        claims["claims/ and prompts/"]
        pipe["pipeline.py"]
    end
    subgraph feat ["Features"]
        unified["features/search/"]
        enrich["features/enrich/"]
        lit["features/literature/"]
        full["features/fulltext/"]
        bib["features/bibliography/"]
        cit["features/citations/"]
        out["features/analytics/ and utils/export.py"]
        maps["mappers/, models/, builders/"]
    end
    subgraph base ["Base"]
        core["core/base.py"]
        common["features/common/base.py"]
        cache["cache/cache.py"]
    end
    cli --> agentic
    cli --> ui
    cli --> unified
    ui --> claims
    mcp --> agentic
    mcp --> unified
    mcp --> full
    mcp --> out
    claims --> agentic
    claims --> lit
    pipe --> full
    pipe --> maps
    unified --> enrich
    unified --> lit
    cit --> enrich
    bib --> lit
    lit --> core
    full --> core
    unified --> common
    enrich --> common
    lit --> cache
    full --> cache
    common --> cache
```

The arrows are a selection of the imports between areas, not the full import graph.

There are two HTTP base classes. `core/base.py` `BaseAPIClient` serves the Europe PMC clients.
`features/common/base.py` `BaseHTTPClient` serves the search and enrichment clients of other services
and carries the alias `BaseAPIClient` as well.

### 2.2 Components

| Component | Path | Role | Specification |
|---|---|---|---|
| Public API | `__init__.py`, `_lazy.py`, `_optional_imports.py` | lazy exports, missing extra errors | [packaging-ci](specs/packaging-ci.md) |
| Core | `core/` | Europe PMC base client, exceptions, error codes, safe XML | [core](specs/core.md) |
| Cache | `cache/cache.py` | memory and optional disk cache | [cache](specs/cache.md) |
| Search | `features/literature/search.py`, `query_builder.py`, `search_parser.py` | `SearchClient`, query building, response parsing | [search](specs/search.md) |
| Article and FTP | `features/literature/article.py`, `ftp_downloader.py` | article details and links, bulk PDF packages | [article](specs/article.md) |
| Annotations | `features/literature/annotations.py` | text mining annotations | [annotations](specs/annotations.md) |
| Full text | `features/fulltext/` | XML, PDF and HTML download, JATS parser, converters, FTS5 index | [fulltext](specs/fulltext.md) |
| Unified search | `features/search/`, `features/enrich/merger.py` | 11 sources, query translation, deduplication | [sources-unified-search](specs/sources-unified-search.md) |
| Enrichment | `features/enrich/` | metadata from other services | [enrichment](specs/enrichment.md) |
| Bibliography and claims | `features/bibliography/`, `claims/` | BibTeX, RIS, CSL-JSON, Zotero, claim checking | [bibliography-claims](specs/bibliography-claims.md) |
| Citations | `features/citations/walker.py` | citation snowballing | [citations](specs/citations.md) |
| Export and analytics | `utils/export.py`, `features/analytics/` | tables, statistics, plots | [export-analytics](specs/export-analytics.md) |
| Mappers and models | `mappers/`, `models/`, `builders/`, `conf/` | entity models and RDF | [mappers-rdf](specs/mappers-rdf.md) |
| Agentic | `agentic/`, `prompts/` | LLM client, analysis classes, LangGraph claim workflow | [agentic](specs/agentic.md) |
| CLI | `cli/` | `pyeuropepmc` command | [cli](specs/cli.md) |
| Review UI | `ui/app.py` | local Flask page for claim review | [ui](specs/ui.md) |
| MCP server | `mcp/` | 48 tools, 3 resources, 3 prompts over stdio, SSE or HTTP | [mcp-server](specs/mcp-server.md) |
| Benchmark | `benchmark/` | XML parser benchmarks | [benchmark](specs/benchmark.md) |

`storage/artifact_store.py` (`ArtifactStore`) is exported but no other module in the package calls it.

### 2.3 A search call

```mermaid
sequenceDiagram
    participant U as Caller
    participant S as SearchClient
    participant C as CacheBackend
    participant B as BaseAPIClient
    participant E as Europe PMC
    U->>S: search(query, pageSize)
    S->>S: validate query and build parameters
    S->>C: get(key)
    alt cache hit
        C-->>S: stored response
        S-->>U: dict or str
    else cache miss or cache disabled
        S->>B: _get(search, params)
        loop up to 5 tries
            B->>E: GET /europepmc/webservices/rest/search
            E-->>B: response or error
        end
        B->>B: sleep rate_limit_delay
        B-->>S: response
        S->>C: set(key, result)
        S-->>U: dict or str
    end
```

The defaults are a 15 s timeout, 1.0 s `rate_limit_delay` and up to 5 tries on connection errors, timeouts
and HTTP 408, 425, 429, 500, 502, 503 and 504. The delay is a pause after each request.
`SearchClient` also serialises its GET requests with a lock.
`search()` returns the raw response; `search_and_parse()` returns parsed records and `search_all()`
follows `cursorMark` pages.

### 2.4 An MCP tool call

```mermaid
sequenceDiagram
    participant M as MCP client
    participant T as search_papers
    participant Q as Worker thread
    participant S as SearchClient
    participant E as Europe PMC
    M->>T: tools/call search_papers
    T->>T: build filters and check sort
    T->>Q: _run_blocking(search_all)
    Q->>S: search_all(query, max_results)
    loop one request per result page
        S->>E: GET search
        E-->>S: page
    end
    S-->>Q: records
    Q-->>T: records
    T-->>M: serialised list
```

The server creates each client once, on first use. Blocking calls run in a worker thread
(`anyio.to_thread.run_sync`), so the event loop stays free.

### 2.5 Caching and rate limiting

| Layer | What | Default |
|---|---|---|
| Response cache, memory | `cachetools.TLRUCache` per cache instance | off for library clients, on in the MCP server |
| Response cache, disk | `diskcache`, only with `enable_l2=True` | off, 5000 MB limit |
| Full text file cache | files by PMCID under the temporary directory | on, 30 days, verified on read |

- `CacheConfig` has `ttl=86400` and per type values (search 300 s, record 1 day, full text 30 days, error 30 s).
  A per type value applies only when the caller passes `data_type` to `set`.
  `SearchClient`, `ArticleClient` and `AnnotationsClient` pass only a tag, so their entries live 24 hours;
  the 300 s search value is not applied to them.
- `LLMClient` stores with the search data type, so its entries expire after 300 s although its `cache_ttl` is 86400.
- No environment variable switches the library cache (`LLM_CACHE_ENABLED` is read only by the unregistered
  `agentic` commands); use `cache_config=` or the MCP tools `cache_status` and `clear_cache`.
- Europe PMC clients pause after each request. `BaseHTTPClient` reserves a time slot before each request.
  `UnifiedSearch` waits 1.2 s per source by default; without an explicit `rate_limit_delay` or `rate_limits`
  entry, arXiv, DBLP and Zenodo wait 3.0 s.

Details: [cache](specs/cache.md), [core](specs/core.md).

### 2.6 Extras

The base install covers search, full text, parsing, the CLI and the MCP server.

| Extra | Enables |
|---|---|
| `analytics` | pandas statistics |
| `visualization` | plots |
| `export` | CSV and Excel export |
| `rdf` | nothing extra; `rdflib` is a core dependency |
| `ui` | Flask review page |
| `signing` | signed search logs |
| `bibliography` | BibTeX handling |
| `zotero` | `ZoteroClient` |
| `agentic` | LLM client, analysis classes, claim workflow |
| `semanticscholar`, `enrichment` | the `semanticscholar` library |
| `benchmark` | benchmark dataset download |
| `standard` | notebook and plotting tools |
| `all` | union of the above |

RML mapping needs the `rdfizer` package and semantic text matching needs `sentence_transformers`;
neither is in an extra.

### 2.7 Packaging, release, tests and CI

- Build backend `poetry-core`; console scripts `pyeuropepmc` and `pyeuropepmc-mcp`; `server.json` describes the MCP registry entry.
- A release is a manual version bump and a `v*` tag. `release.yml` verifies, builds, attests, publishes to PyPI, creates the GitHub release and publishes to the MCP registry.
- Tests live in `tests/`. The default run blocks sockets, has a 120 s timeout and leaves out the `slow`, `functional`, `network`, `benchmark` and `e2e` markers. Coverage must reach 75 %.
- `cdci.yml` runs ruff, mypy, `poetry check --lock`, bandit, the tests with all extras and CodeScene. Other workflows cover the core only install, Python and OS compatibility, daily functional tests, a Europe PMC health probe, weekly benchmarks, workflow auditing and the docs site.
- mypy errors are ignored for `agentic`, `claims`, `prompts`, `ui`, `cli.claim` and `cli.agentic`.

Details: [packaging-ci](specs/packaging-ci.md).

### 2.8 Partial or broken on main

| Problem | Evidence | Draft fix |
|---|---|---|
| The `agentic` command group is not registered and its calls do not match the `SmartCitationAnalysis` methods | `cli/__init__.py:36-58`, `cli/agentic.py`, `agentic/agents.py` | [#521](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/521) |
| Two `UnpaywallClient` classes with different APIs | `features/enrich/sources/unpaywall.py:19`, `features/enrich/sources/unpaywall_client.py:21` | none ([TASK-25](#task-25); #547 hardens both) |
| `SearchClient` reports HTTP failures as `NET001` whatever the status (from reading the code) | `features/literature/search.py:171-174` | none ([TASK-41](#task-41)) |
| The 300 s search cache lifetime is not applied | `features/literature/search.py:317`, `cache/cache.py:936-940` | none ([TASK-42](#task-42)) |
| Sources registered through the `pyeuropepmc.sources` entry point group are not loaded automatically | `features/search/registry.py:180` has no caller | none ([TASK-43](#task-43)) |
| Nothing in the package writes the full text index that `fulltext_index_query` reads | `features/fulltext/index.py`; no caller of `add` or `add_many` | none ([TASK-44](#task-44)) |
| `__init__.py` says `create_app` is `None` without Flask; it is a function that raises `ImportError` when called | `__init__.py:171-175`, `ui/app.py:86-87` | none, no task |
| The benchmark download asks only for `*.nxml`, so `PLOS_1000` fetches no articles | `benchmark/dataset.py:373` | [#526](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/526) |
| The claims review summary table is not printed when a row has no style | `claims/cli.py` | [#527](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/527) |
| Claim workflow: retry state, bibliography ids and the gate for unverified claims | `claims/`, `agentic/langgraph/` | [#520](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/520) |
| Reference resolver does not match the real search and Crossref contracts | `features/bibliography/reference.py` | [#522](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/522) |
| Deduplication drops some papers it should keep | `features/enrich/merger.py` | [#523](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/523) |
| Parallel download reassigns the client's `session` from worker threads | `features/fulltext/fulltext_client.py:1806-1877` | [#530](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/530) |
| `cached()` default key and `screen_papers` cache key miss arguments | `cache/cache.py`, `agentic/agents.py` | [#524](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/524), [#525](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/525) |
| Semantic Scholar `rate_limit_delay` is stored and never applied | `features/enrich/sources/semanticscholar_pro.py:237` has no caller | [#546](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/546) |
| Failed enrichment, downloads and pipeline steps are reported as success | `pipeline.py`, `benchmark/dataset.py`, `agentic/pipeline.py` | [#533](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/533) |
| Grant numbers, institution URIs and RDF relationship details are lost or unstable | `features/literature/search_parser.py`, `mappers/` | [#528](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/528), [#529](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/529), [#532](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/532) |
| Zotero `get_bibtex` does not return BibTeX and `search` loses `limit` | `features/bibliography/zotero.py` | [#478](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/478) |

Smaller defects without an issue are tasks in [section 5](#5-the-plan).

## 3. Proposed, not merged

Status: proposed in draft PRs, not merged.

The audit overview page `development/audit-remediation-2026-12.md` is added by PR
[#548](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/548) and maps each audit task to its PR.

### 3.1 Draft pull requests

| Group | PR | What it changes | Component |
|---|---|---|---|
| Tests and CI | #477, #480, #481, #483, #484 | tests for env loading, claim graph, benchmark CLI, MCP bearer auth, LinkML models | utils, agentic, cli, mcp, fulltext |
| | #479, #531 | asyncio fixture scope, test marker inference | tests |
| | #500, #517 | optional extra contracts, MCP tool schema snapshot | packaging, mcp |
| | #478, #482, #485, #486, #487 | tests that also fix Zotero, DataCite and iCite fields, `claim verify` JSON output, RDF serialisation and two parser crashes | bibliography, enrich, cli, mappers, fulltext |
| New API | #516 | `GrantsClient` for the Europe PMC Grants API | literature |
| | #518 | bioRxiv and medRxiv sources (recent date window or DOI lookup, no keyword search upstream) | unified search |
| | #519 | `OrcidClient` exported, author lookup and work pages | enrich |
| | #549 | `iter_pages` and `export_stream` to JSONL or CSV | search, export |
| | #550 | `get_annotations_batch` | annotations |
| | #551 | `get_article_details_batch` | article |
| | #552 | provenance and failed sources in diagnostics | unified search |
| | #553 | `CitationWalker.walk_graph`, JSON and GraphML | citations |
| | #555 | `ZoteroClient` as a public export | bibliography |
| | #556 | supplementary file downloads | fulltext |
| | #557 | `IdentifierResolver` for DOI, PMID, PMCID and arXiv id | literature |
| Bug fixes | #520, #527 | claim chain, review summary table | claims, agentic |
| | #521, #525 | agentic commands, screening cache key | cli, agentic |
| | #522, #523, #528 | reference resolver, merger, grant numbers | bibliography, enrich, literature |
| | #524, #526 | `cached()` key, benchmark dataset patterns and archive checks | cache, benchmark |
| | #529, #532 | institution URIs, RDF relationships | mappers |
| | #530, #533 | worker sessions, failure reporting | fulltext, pipeline |
| | #546, #547 | ECitMatch, Semantic Scholar pacing, Unpaywall lookups | sources, enrich |
| Hardening | #536, #537 | escaping of article text in MathML and Markdown output | fulltext |
| | #538, #543 | allowed download hosts, cache ownership and link checks | fulltext |
| | #539 | a project `.env` sets only listed variables | utils, cli, ui |
| | #540 | the MCP index path stays in the data directory | mcp |
| | #541 | request limits and escaped BibTeX in the review page | ui |
| | #542 | escaping of record text in CSV, Excel and Markdown | export, mcp |
| | #544 | disk cache off for directories owned by others | cache |
| | #545 | narrower CI token scope and pinned tools | CI |
| Performance | #535 | MCP server imports the LLM libraries on first use; on the test server import went from 1.61 s to 0.89 s and peak memory from 112.5 MB to 71.1 MB | mcp, agentic |
| Docs | #534 | example scripts | examples |
| | #554 | API pages | docs |
| | #548 | audit overview | docs |

### 3.2 Merge order

Constraints:

- Nearly every PR adds a `CHANGELOG.md` entry under `[Unreleased]`; keep both entries on conflict.
- #526 goes before or with #533. Without it, the `PLOS_1000` download raises.
- #478 before #555.
- #522 before #554; then delete the "Known limitations" paragraph in `docs/api/bibliography.md` (a page added by #554). #522 is also needed for issue #449.
- #539 goes on top of #477 and needs the env loader test fixtures updated on its branch ([TASK-06](#task-06)).
- #520 and #521 turn strict xfails from #480 and #485 into unexpected passes; remove them in the same wave ([TASK-07](#task-07)).
- After #552 and any other change to tools, regenerate the #517 snapshot with `UPDATE_MCP_SNAPSHOT=1`.
- Files changed by several PRs: `cache/cache.py` (#524, #544), `fulltext_client.py` (#530, #543, #556, #557), `ui/app.py` and `cli/claim.py` (#539, #541), `cli/__init__.py` (#521, #539), `mcp/server.py` (#540, #542, #552), `claims/cli.py` (#520, #527), `mappers/rdf_mapper.py` (#486, #532), `benchmark/dataset.py` (#526, #533), `cli/claim.py` also #485, `features/enrich/merger.py` (#518, #523, #552), `features/search/unified_search.py` (#518, #552, #557), `models/literature.py` (#518, #552), `features/literature/article.py` (#551, #557), `features/literature/__init__.py` (#516, #551, #557), `README.md` (#518, #521, #539, #541).
- The feature PRs add adjacent lines to `__init__.py`, `docs/api/README.md` and `docs/SUMMARY.md`; keep both.
- #542 and #549 need a combined CSV export test.
- #518 edits the package table in `docs/development/README.md` that this page replaces; drop that hunk and list the sources in section 2 (TASK-05).
- #548 goes last because its table describes the others.

```mermaid
flowchart LR
    w1["Wave 1<br/>tests and CI<br/>477 479 480 481 483 484 500 517 531 545"]
    w2["Wave 2<br/>bug fixes<br/>478 482 485 486 487<br/>520 to 530, 532 533 546 547"]
    w3["Wave 3<br/>hardening<br/>536 to 544"]
    w4["Wave 4<br/>features<br/>516 518 519 549 to 553<br/>555 to 557"]
    w5["Wave 5<br/>docs and performance<br/>534 554 535 548"]
    w1 --> w2 --> w3 --> w4 --> w5
```

In the diagram, "520 to 530" means every PR number in that range. #535 can merge at any time.

### 3.3 Components after the drafts

Dashed boxes are proposed in draft PRs and do not exist on main or are not yet exposed.

```mermaid
flowchart LR
    cli["cli/"]
    agcli["register agentic commands<br/>PR 521"]
    mcp["mcp/server.py"]
    unified["features/search/"]
    pre["bioRxiv and medRxiv<br/>PR 518"]
    prov["provenance<br/>PR 552"]
    lit["features/literature/"]
    grants["GrantsClient<br/>PR 516"]
    batch["batch details and annotations<br/>PR 550 551"]
    stream["streaming export<br/>PR 549"]
    resolver["IdentifierResolver<br/>PR 557"]
    full["features/fulltext/"]
    supp["supplementary files<br/>PR 556"]
    cit["features/citations/"]
    graphx["citation graph export<br/>PR 553"]
    enrich["features/enrich/"]
    orcid["OrcidClient export<br/>PR 519"]
    bib["features/bibliography/"]
    zot["ZoteroClient export<br/>PR 555"]
    cli --> unified
    cli --> agcli
    mcp --> unified
    unified --> pre
    unified --> prov
    lit --> grants
    lit --> batch
    lit --> stream
    lit --> resolver
    full --> supp
    cit --> graphx
    enrich --> orcid
    bib --> zot
    classDef proposed stroke-dasharray:5 5,stroke-width:2px
    class agcli,pre,prov,grants,batch,stream,resolver,supp,graphx,orcid,zot proposed
```

Legend: solid border means on main, dashed border means proposed.

## 4. What is missing to finish

Status: proposed in draft PRs, not merged, or to build. Each row says which.

The end state is that the three open milestones are done. A "draft" row is complete once the PR is
reviewed and merged, unless a gap is named.

### 4.1 Documentation and Refactoring, due 2027-01-14

| Issue | State | Gap between built and required | Needs |
|---|---|---|---|
| [#117](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/117) epic, docs navigation | no PR | no sidebar or layout configuration in `docs/`; the site is built by the Pages Jekyll action | first slice [TASK-32](#task-32), then a layout decision |
| [#123](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/123) epic, parser refactor | no PR | met on main for split, size and complexity: 1041 lines, no function above complexity 8, 5 of 52 functions over 50 lines (longest 61); the coverage target (over 90 %) and the CodeScene score are not measured | close after owner check; the `C901` ignore for the file in `pyproject.toml` can go |
| [#144](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/144) epic, parser research | no PR | many sub-items exist under `features/fulltext/extensions/`; none is marked done or dropped | [TASK-31](#task-31) |
| [#294](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/294) API docs | draft #554 | pages for clients from other drafts come with those drafts | merge |

### 4.2 Testing and Code Quality, due 2027-02-14

| Issue | State | Gap between built and required | Needs |
|---|---|---|---|
| [#302](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/302) epic, decompose workflows | no PR | `search()` and `download_fulltext_batch_parallel()` still carry `noqa: C901` | [TASK-29](#task-29) |
| [#306](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/306) optional extras | draft #500 | #500 records 10 cases without a clear error as strict xfails | merge; decide whether to fix them |
| [#307](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/307) adversarial fixtures | draft #487 | none known | merge |
| [#375](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/375) RDF mapping tests | draft #486 | strict xfails remain, for example the dropped paper license | merge |
| [#399](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/399) functional failure | no PR | a scheduled full text test timed out; cause not isolated | [TASK-28](#task-28) |
| [#423](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/423) LinkML tests | draft #484 | tests need `linkml-runtime`, which is not locked, and the generated module does not import with 1.12 and later | merge; lock below 1.12 or regenerate the models |
| [#429](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/429) CLI coverage | draft #485 | strict xfails for `--mode` values and unknown `--source` | merge |
| [#430](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/430) DataCite and iCite | draft #482 | none known | merge |
| [#431](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/431) MCP bearer auth | draft #483 | none known | merge |
| [#432](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/432) asyncio fixture scope | draft #479 | none known | merge |
| [#437](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/437) env loader tests | draft #477 | strict xfail: an empty `KEY=` line removes a set variable | merge |
| [#443](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/443) claim graph tests | draft #480 | xfails go with #520 | merge |
| [#451](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/451) benchmark CLI tests | draft #481 | the CLI has no `--version` option, which the issue mentions | merge; decide on `--version` |
| [#452](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/452) MCP contracts | draft #517 | pins schemas and payloads; adds no separate branch coverage threshold | merge |
| [#473](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/473) Zotero tests | draft #478 | checked against the locked `pyzotero` only | merge |

### 4.3 Library API Expansion, due 2027-03-14

| Issue | State | Gap between built and required | Needs |
|---|---|---|---|
| [#8](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/8) epic, async | no PR | no async client | [TASK-36](#task-36) |
| [#14](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/14) epic, MetadataClient | no PR | only `get_available_fields()` exists | [TASK-34](#task-34) |
| [#16](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/16) epic, output formats | no PR | the parser writes plain text and Markdown, no JSON | [TASK-35](#task-35) |
| [#293](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/293) streaming export | draft #549 | CSV escaping from #542 untested in combination | merge |
| [#299](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/299) supplementary files | draft #556 | endpoint behaviour not checked live | merge, [TASK-09](#task-09) |
| [#300](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/300) batch metadata | draft #551 | a 120 identifier query is noted as checked live in `mcp/_batch.py`, the request shape of #551 is not; imports a private MCP module | merge, [TASK-08](#task-08), [TASK-09](#task-09) |
| [#304](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/304) Parquet | no PR | needs a new extra | [TASK-38](#task-38) |
| [#305](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/305) identifier resolution | draft #557 | not checked live | merge, [TASK-09](#task-09) |
| [#374](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/374) citation graph | draft #553 | none known | merge |
| [#395](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/395) provenance | draft #552 | duplicate Semantic Scholar names in `matched_sources` | merge, [TASK-18](#task-18) |
| [#419](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/419) epic, cloud storage | no PR | local paths only | [TASK-37](#task-37) |
| [#422](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/422) batch annotations | draft #550 | 8 identifiers per request not checked live | merge, [TASK-09](#task-09) |
| [#428](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/428) Zotero export | draft #555 | depends on #478; no write to a real library | merge |
| [#436](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/436) grants client | draft #516 | none known | merge |
| [#441](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/441) journal info | no PR | no journal info client; whether the Europe PMC REST API has such an endpoint was not checked live | check, then build, rescope or close, [TASK-40](#task-40) |
| [#442](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/442) bulk JATS XML | no PR | `download_xml_by_pmcid_bulk` fetches single articles from the bulk archives; no resumable collection run with a report | [TASK-39](#task-39) |
| [#449](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/449) Crossref source | no PR | needs the Crossref `search()` from #522 | [TASK-33](#task-33) |
| [#450](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/450) ORCID client | draft #519 | optional token variable to confirm | merge |
| [#472](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/472) bioRxiv and medRxiv | draft #518 | no keyword search upstream, only a recent window | merge or narrow |

The audit issues #488 to #499 and #501 to #515 have no milestone. The drafts cover them; where a part
is left over, a task below names it. #501 is already fixed on `main`, as is the subject of #494, and
#515 was a false positive.

## 5. The plan

Status: to build (phase 1 is the review and merge of code proposed in draft PRs, not merged).

```mermaid
flowchart TB
    p1["Phase 1<br/>merge waves<br/>TASK-01 to 07"]
    p2["Phase 2<br/>follow ups and audit remainder<br/>TASK-08 to 27, 41 to 44"]
    p3["Phase 3<br/>docs and quality milestones<br/>TASK-28, 29, 31, 32"]
    p4["Phase 4<br/>library API milestone<br/>TASK-33 to 40"]
    p1 --> p2
    p1 --> p3
    p1 --> p4
    p2 --> p3
    p3 --> p4
```

Phases 2 to 4 can run in parallel once the listed dependencies are done. The nearest milestone date,
2027-01-14, depends on phase 1.

Size: S is a few files, M one component with tests, L several components or live verification.
In the "Who" column, `agent` means it can be built without the owner; `owner` names what only the owner
can provide. The "Issue" column gives the GitHub issue of a task, or for merge and in-wave tasks the pull requests.
Task ids are stable identifiers and are not ordered by phase. TASK-30 is not used, because the slice it
named is already met on `main` (see #123 in section 4.1).

### 5.1 Phase 1, merge

Section 3.2 is the specification for TASK-01 to TASK-05. TASK-06 and TASK-07 are commits made inside a wave.

| Id | Task | Component and files | Done when | Size | Depends on | Milestone | Issue | Who | Spec |
|---|---|---|---|---|---|---|---|---|---|
| <a id="task-01"></a>TASK-01 | Merge wave 1, tests and CI | `tests/`, `.github/` | listed PRs merged, CI on `main` green | M | none | Testing | #477, #479, #480, #481, #483, #484, #500, #517, #531, #545 | owner: decision | [3.2](#32-merge-order) |
| <a id="task-02"></a>TASK-02 | Merge wave 2, bug fixes | as in 3.1 | listed PRs merged; the strict xfails satisfied by #520 and #521 removed in whichever PR of each pair merges second (TASK-07); #526 not after #533; CI green | L | TASK-01, TASK-07 | Testing | #478, #482, #485, #486, #487, #520, #521, #522, #523, #524, #525, #526, #527, #528, #529, #530, #532, #533, #546, #547 | owner: decision | [3.2](#32-merge-order) |
| <a id="task-03"></a>TASK-03 | Merge wave 3, hardening | fulltext, utils, mcp, ui, export, cache | listed PRs merged; env loader fixtures updated on the #539 branch before it merges (TASK-06); CI green | L | TASK-02, TASK-06 | none | #536, #537, #538, #539, #540, #541, #542, #543, #544 | owner: decision | [3.2](#32-merge-order) |
| <a id="task-04"></a>TASK-04 | Merge wave 4, features | literature, search, enrich, fulltext, citations | listed PRs merged, MCP snapshot regenerated, a CSV export through #549 keeps the #542 escaping | L | TASK-03 | Library API | #516, #518, #519, #549, #550, #551, #552, #553, #555, #556, #557 | owner: decision | [3.2](#32-merge-order) |
| <a id="task-05"></a>TASK-05 | Merge wave 5 and refresh this page | `docs/`, `examples/`, `mcp/` | listed PRs merged; sections 2 to 5 describe the merged state; bibliography limitation paragraph removed | M | TASK-04 | Documentation | #534, #535, #548, #554 | owner: decision | [3.2](#32-merge-order) |
| <a id="task-06"></a>TASK-06 | Part of wave 3: update env loader test fixtures for the allow-list | `tests/utils/test_env_loader.py` (added by #477, affected by #539) | `pytest tests/utils` passes on the #539 branch | S | TASK-02 | none | #477, #539 | agent | [spec](specs/planned/follow-up-fixes.md#task-06-update-the-env-loader-fixtures-after-the-allow-list-merge) |
| <a id="task-07"></a>TASK-07 | Part of wave 2: remove strict xfails that #520 and #521 satisfy | tests added by #480 and #485 | no unexpected pass in the default run | S | TASK-01 | none | #480, #485, #520, #521 | agent | [spec](specs/planned/follow-up-fixes.md#task-07-remove-the-strict-xfails-that-the-fixes-turn-into-passes) |

TASK-06 and TASK-07 have no issue: they are single commits made inside a merge wave on code that is not on
main, so they are tracked on those pull requests.

### 5.2 Phase 2, follow-ups and audit remainder

Paths are relative to `src/pyeuropepmc/` unless they start with `tests/`, `docs/`, `examples/` or `.github/`.

| Id | Task | Component and files | Done when | Size | Depends on | Milestone | Issue | Who | Spec |
|---|---|---|---|---|---|---|---|---|---|
| <a id="task-08"></a>TASK-08 | Move the batch chunking helper out of the MCP package | `mcp/_batch.py`, `features/literature/article.py` as changed by #551 | no import of `pyeuropepmc.mcp` under `features/` | S | TASK-04 | none | #558 | agent | [spec](specs/planned/follow-up-fixes.md#task-08-move-the-batch-chunking-helper-out-of-the-mcp-package) |
| <a id="task-09"></a>TASK-09 | Live tests for behaviour checked only offline (#550, #551, #556, #557, #546) | `tests/features/` | tests exist under the `functional` marker and the owner has run them | M | TASK-04 | none | #559 | owner: live API check | [spec](specs/planned/quality.md#task-09-live-tests-for-behaviour-checked-only-offline) |
| <a id="task-10"></a>TASK-10 | Stop `benchmark/dataset.py` calling `load_dotenv()` | `benchmark/dataset.py:359-361` | no `load_dotenv` call outside `utils/env_loader.py` | S | TASK-03 | none | #560 | agent | [spec](specs/planned/follow-up-fixes.md#task-10-load-the-benchmark-token-through-load_env) |
| <a id="task-11"></a>TASK-11 | Correct two benchmark registry patterns (upstream file extension as reported in #526) | `benchmark/dataset.py:92`, `:116` | `eLife_984` and `biorxiv-10k-test-2000` match the files of the upstream listing | S | TASK-02 | none | #561 | agent | [spec](specs/planned/follow-up-fixes.md#task-11-correct-the-benchmark-registry-file-patterns) |
| <a id="task-12"></a>TASK-12 | Name downloaded assets after `fileName` so `fulltextRepo` URLs do not overwrite each other | `features/fulltext/extensions/image_fetcher.py:463` | two assets of one article give two files | S | TASK-03 | none | #562 | agent | [spec](specs/planned/follow-up-fixes.md#task-12-name-downloaded-assets-after-their-filename-parameter) |
| <a id="task-13"></a>TASK-13 | Keep demo downloads out of the current directory | `examples/04-fulltext-parser/demo.py:21`, `examples/05-ftp-downloader/bulk-xml-demo.py:19` | both write below their own folder | S | TASK-05 | none | #563 | agent | [spec](specs/planned/follow-up-fixes.md#task-13-keep-demo-downloads-out-of-the-current-directory) |
| <a id="task-14"></a>TASK-14 | Write a usable RIS download in the review page | `ui/app.py:354`, `:450-467`, `claims/writer.py:322-324` | the RIS file holds each entry with its title | S | TASK-03 | none | #564 | agent | [spec](specs/planned/follow-up-fixes.md#task-14-write-a-usable-ris-download-in-the-review-ui) |
| <a id="task-15"></a>TASK-15 | Key Semantic Scholar batch results by the input identifiers | `features/enrich/sources/semantic_scholar.py:353-425` | every result key is one of the inputs | S | TASK-02 | none | #565 | agent | [spec](specs/planned/follow-up-fixes.md#task-15-key-semantic-scholar-batch-results-by-the-input-identifiers) |
| <a id="task-16"></a>TASK-16 | Keep contact e-mail addresses out of INFO logs | `features/enrich/sources/unpaywall.py:78`, `features/common/base.py:164` | a test finds no address in records at INFO or above | S | TASK-02 | none | #566 | agent | [spec](specs/planned/follow-up-fixes.md#task-16-keep-contact-e-mail-addresses-out-of-info-logs) |
| <a id="task-17"></a>TASK-17 | Pace later result pages of a Semantic Scholar search | `features/enrich/sources/semanticscholar_pro.py`, `search_paper` (pacing is added by #546) | a two page search waits before the second request | S | TASK-02 | none | #567 | agent | [spec](specs/planned/follow-up-fixes.md#task-17-apply-the-semantic-scholar-delay-to-every-result-page) |
| <a id="task-18"></a>TASK-18 | Report one name per source in `matched_sources` | `features/literature/adapters.py:327`, `features/search/unified_search.py:531-535` | no record lists both `semanticscholar` and `semantic_scholar` | S | TASK-04 | Library API | #568 | agent | [spec](specs/planned/follow-up-fixes.md#task-18-report-one-name-per-source-in-matched_sources) |
| <a id="task-19"></a>TASK-19 | Give parallel PDF steps the worker session and keep the XML source per call | `features/fulltext/fulltext_client.py:2271`, `:2298`, `:2384`, `:2470`, `:1504-1598` | workers make PDF requests on their own session and each XML result has its own source | M | TASK-02 | Testing | #569 | agent | [spec](specs/planned/follow-up-fixes.md#task-19-give-parallel-pdf-steps-the-worker-session-and-keep-the-xml-source-per-call) |
| <a id="task-20"></a>TASK-20 | Give `VALID001` a message that fits its callers | `core/error_codes.py:252` | the message no longer mentions dictionaries | S | TASK-04 | none | #570 | agent | [spec](specs/planned/follow-up-fixes.md#task-20-give-valid001-a-message-that-fits-its-callers) |
| <a id="task-21"></a>TASK-21 | Report a created Zotero item when the collection step fails | `features/bibliography/zotero.py:271-286` | the created item is returned and the failure is logged | S | TASK-02 | none | #571 | agent | [spec](specs/planned/follow-up-fixes.md#task-21-report-a-created-zotero-item-when-collection-assignment-fails) |
| <a id="task-22"></a>TASK-22 | Remove the outdated Unpaywall limitation | `docs/features/fulltext/README.md:263` | the bullet about the doubled base URL is gone | S | TASK-03 | Documentation | #572 | agent | [spec](specs/planned/follow-up-fixes.md#task-22-remove-the-outdated-unpaywall-limitation-from-the-full-text-docs) |
| <a id="task-23"></a>TASK-23 | Finish the CI inference hardening with a dedicated token and approval environment (audit T4) | GitHub settings, `.github/workflows/summary.yml` | both configured and a test issue has run through the workflow | S | TASK-01 | none | #491 | owner: credentials | [packaging-ci](specs/packaging-ci.md) |
| <a id="task-24"></a>TASK-24 | Pin release and analysis tools by hash (audit T29) | `.github/workflows/release.yml`, `analyze_repo.yml`, `cdci.yml` | release tools install with `--require-hashes`; the CodeScene installer is pinned or the exception is written down | S | TASK-01 | none | #573 | owner: decision | [spec](specs/planned/audit-remainder.md#task-24-pin-the-release-and-analysis-tools-by-hash) |
| <a id="task-25"></a>TASK-25 | Consolidate the two `UnpaywallClient` classes (audit T45) | `features/enrich/sources/unpaywall.py`, `unpaywall_client.py` | one implementation, both import paths keep working | M | TASK-02 | none | #574 | owner: decision | [spec](specs/planned/audit-remainder.md#task-25-consolidate-the-two-unpaywallclient-classes) |
| <a id="task-26"></a>TASK-26 | Settle the dropped annotation triples (audit T25, not reproduced on rdflib 7.6.0) | `features/literature/annotations_to_rdf.py` | reproduced on rdflib 6 with a test and fix, or #513 closed with the evidence | S | TASK-02 | none | #513 | agent | [mappers-rdf](specs/mappers-rdf.md) |
| <a id="task-27"></a>TASK-27 | Add an idle timeout to the MCP server (not built in #535) | `mcp/server.py` | an idle server started with the option exits | M | TASK-05 | none | #575 | agent | [spec](specs/planned/audit-remainder.md#task-27-add-an-idle-timeout-to-the-mcp-server) |
| <a id="task-41"></a>TASK-41 | Keep the specific error when a search request fails | `features/literature/search.py:171-174`, `core/base.py:193` | a mocked 404 gives the 404 error code | S | TASK-04 | none | #576 | agent | [spec](specs/planned/follow-up-fixes.md#task-41-keep-the-specific-error-when-a-search-request-fails) |
| <a id="task-42"></a>TASK-42 | Decide and apply the lifetime of cached search results | `features/literature/search.py:317`, `:418`, `cache/cache.py:199`, `mcp/server.py:331-332` | a test shows the chosen lifetime | S | TASK-04 | none | #577 | owner: decision | [spec](specs/planned/follow-up-fixes.md#task-42-decide-and-apply-the-lifetime-of-cached-search-results) |
| <a id="task-43"></a>TASK-43 | Load third-party sources from the entry point group | `features/search/registry.py:180` | a source from an entry point is listed without an explicit call | S | TASK-04 | none | #578 | agent | [spec](specs/planned/follow-up-fixes.md#task-43-load-third-party-sources-from-the-entry-point-group) |
| <a id="task-44"></a>TASK-44 | Give the full-text index a writer | `mcp/server.py:1076-1098`, `features/fulltext/index.py:253`, `:353` | an article added by the chosen path is found by the tool | M | TASK-03 | none | #579 | owner: decision | [spec](specs/planned/follow-up-fixes.md#task-44-give-the-full-text-index-a-writer) |

Not confirmed: the report that one test in `tests/mcp/e2e` reaches the 120 s timeout. PR #517 states
that it happens on `main` too, but does not name the test, and reading the code does not show which one.
It is not a task until the test is named.

### 5.3 Phase 3, documentation and quality milestones

| Id | Task | Component and files | Done when | Size | Depends on | Milestone | Issue | Who | Spec |
|---|---|---|---|---|---|---|---|---|---|
| <a id="task-28"></a>TASK-28 | Find and fix what still fails in the functional suite | `tests/features/fulltext/functional/test_fulltext_functional.py`, `features/fulltext/` | scheduled suite green, or the test quarantined with its cause written in #399 | M | TASK-02 | Testing | #399 | owner: live API check | [spec](specs/planned/quality.md#task-28-find-and-fix-what-still-fails-in-the-functional-suite) |
| <a id="task-29"></a>TASK-29 | First slice of #302, characterization tests then decomposition | `features/literature/search.py`, `features/fulltext/fulltext_client.py` | tests pass before and after; both `noqa: C901` removed | L | TASK-04, TASK-19 | Testing | #302 | agent | [spec](specs/planned/quality.md#task-29-characterize-then-decompose-the-search-and-parallel-download-paths) |
| <a id="task-31"></a>TASK-31 | First slice of #144, mark each of the ten sub-items shipped, open or dropped | `features/fulltext/extensions/` | the issue has a list with a code path or child issue per item | S | TASK-05 | Documentation | #144 | agent | [fulltext](specs/fulltext.md) |
| <a id="task-32"></a>TASK-32 | First slice of #117, check documentation links and fix broken ones | `docs/`, `tests/scripts/` | a test fails on a broken relative link and passes on `main` | M | TASK-05 | Documentation | #117 | agent | [spec](specs/planned/docs-refactoring.md#task-32-check-documentation-links-and-fix-the-broken-ones) |

### 5.4 Phase 4, library API milestone

| Id | Task | Component and files | Done when | Size | Depends on | Milestone | Issue | Who | Spec |
|---|---|---|---|---|---|---|---|---|---|
| <a id="task-33"></a>TASK-33 | Add Crossref as a search source | `features/search/sources/`, `features/search/registry.py` | `UnifiedSearch(sources=["crossref"])` returns normalised records in offline tests | M | TASK-02 | Library API | #449 | agent | [spec](specs/planned/api.md#task-33-add-crossref-as-a-unifiedsearch-source) |
| <a id="task-34"></a>TASK-34 | First slice of #14, `MetadataClient.get_fields()` | `features/literature/` | typed result, offline tests, API page | S | TASK-04 | Library API | #14 | agent | [spec](specs/planned/api.md#task-34-add-metadataclient-with-get_fields) |
| <a id="task-35"></a>TASK-35 | First slice of #16, `to_dict()` and `to_json()` on the parser | `features/fulltext/fulltext_parser.py`, `converters/` | JSON round trip on a fixture article | M | TASK-04 | Library API | #16 | agent | [spec](specs/planned/api.md#task-35-add-to_dict-and-to_json-to-fulltextxmlparser) |
| <a id="task-36"></a>TASK-36 | First slice of #8, `AsyncSearchClient.search()` | `features/literature/` | async search returns the same value as the sync call in a test | M | TASK-29 | Library API | #8 | agent | [spec](specs/planned/api.md#task-36-add-asyncsearchclient-with-search) |
| <a id="task-37"></a>TASK-37 | First slice of #419, write batch XML to an object storage URI | `features/fulltext/fulltext_client.py` | batch XML download writes to a `memory://` target in a test | M | TASK-29 | Library API | #419 | owner: decision | [spec](specs/planned/api.md#task-37-write-batch-xml-downloads-to-object-storage) |
| <a id="task-38"></a>TASK-38 | Parquet export | `utils/export.py`, `pyproject.toml` | nested records survive a round trip; missing extra names the install command | M | TASK-04 | Library API | #304 | owner: decision | [spec](specs/planned/api.md#task-38-export-records-to-parquet) |
| <a id="task-39"></a>TASK-39 | Bulk JATS XML download for open access articles | `features/fulltext/` | resumable run with a success, skip and failure report | L | TASK-04 | Library API | #442 | owner: live API check | [spec](specs/planned/api.md#task-39-download-jats-xml-in-bulk-for-open-access-articles) |
| <a id="task-40"></a>TASK-40 | Settle the scope of #441; check for an endpoint; if none exists, journal lookup from a journal list file | `features/literature/` | issue closed, or rescoped with the data source named and the lookup built | S | none | Library API | #441 | owner: decision | [article](specs/article.md) |

## 6. Open decisions and risks

### 6.1 Decisions for the owner

- #539: an allow-list by default or an explicit opt-in to trust a project `.env`; whether an empty value may unset a variable.
- #540: a configurable extra index directory.
- #541: the request limits are estimates; whether the page needs token authentication.
- #542: an opt-out for the apostrophe prefix in CSV and Excel.
- #543: a per user cache location. #544: an opt-in for a shared cache and another value format for the disk layer.
- #533: the hard coded `validation_passed` and `completeness_score`; failed articles in `process_biorxiv_manifest`; steps without a stage; whether a run with skipped steps is completed.
- #520: whether claims with `insufficient_evidence` are written by default.
- #547: which `UnpaywallClient` stays ([TASK-25](#task-25)).
- #534: whether the RDF example is deleted.
- #545: a dedicated token and approval environment; hashed requirements for release tools; the CodeScene installer.
- #551: where the chunking helper lives. #519: the optional `ORCID_ACCESS_TOKEN`. #484: locking `linkml-runtime`.
- The lifetime of cached search results ([TASK-42](#task-42)) and how the full-text index is filled ([TASK-44](#task-44)).
- #123: close after checking coverage and the CodeScene score.
- #441: rescope or close. #304: a `parquet` extra. Scope of the epics #8, #14, #16, #419, #302, #117, #123 and #144.

### 6.2 Risks

- 54 drafts are open against one `main`; after each merge the others need their `CHANGELOG.md` entry rebased.
- #546, #550, #551, #556 and #557 are checked against mocks or recorded responses only; #543 and #544 on Linux only.
- A test environment with all extras hides missing extra errors; only the core install job in CI shows them.
- Europe PMC behaviour can change, as the functional failures in #399 show.
- The Mermaid diagrams render on GitHub; the Pages site has no Mermaid setup and may show them as code (not checked).
