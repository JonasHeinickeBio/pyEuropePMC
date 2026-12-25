# Audit remediation, December 2026

The December 2026 code audit reviewed the repository for bugs, security weaknesses and performance problems and listed 57 tasks, T1 to T57.
Every task ended as a pull request or a documented "no change".
The pull requests were drafts when this page was written on 25 December 2026, so the table shows where each fix is proposed and does not mean it has been released.

## Tasks

| Task | Severity | Description | Issue | Pull request or outcome |
| --- | --- | --- | --- | --- |
| T1 | high, security | Harden archive extraction for benchmark datasets and limit what a `.env` file can set | [#488](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/488) | [#526](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/526) (archive part), [#539](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/539) (`.env` part) |
| T2 | high, security | Escape article text in MathML HTML output | [#489](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/489) | [#536](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/536) |
| T3 | high, security | Escape annotation text before LaTeX compilation | [#490](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/490) | [#536](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/536) |
| T4 | high, security | Reduce the token scope of the CI inference workflow and limit its output | [#491](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/491) | [#545](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/545) (part; a dedicated token and an approval environment remain for the repository owner to set up) |
| T5 | high, bug | Cache clearing in an example removes only its own cache directory | [#492](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/492) | [#534](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/534) |
| T6 | high, bug | Include the screened papers in the `screen_papers` cache key | [#493](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/493) | [#525](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/525) |
| T7 | high, bug | Keep papers without DOI, PMID or PMCID when removing duplicates | [#494](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/494) | no change: already fixed on main by [#456](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/456) (`c7be1ad9`), released in 4.8.2 |
| T8 | high, bug | Give `@cached` a stable key that covers all arguments | [#495](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/495) | [#524](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/524) |
| T9 | high, bug | Print the claims summary table when a row has no style | [#496](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/496) | [#527](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/527) |
| T10 | high, bug | Apply the dataset's file pattern to Hugging Face downloads | [#497](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/497) | [#526](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/526) |
| T11 | high, bug | Give each parallel download worker its own session | [#498](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/498) | [#530](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/530) |
| T12 | high, bug | Do not mark a successful retry as failed | [#499](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/499) | [#520](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/520) |
| T13 | high, bug | Let LangGraph interrupts pass through the decisions node | [#501](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/501) | no change: already fixed on main (`7083d234`), released in 4.8.2 |
| T14 | high, bug | Keep untitled papers in fuzzy deduplication | [#502](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/502) | [#523](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/523) |
| T15 | high, bug | Match whole words in the non-paper filter | [#503](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/503) | [#523](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/523) |
| T16 | high, bug | Map RDF relationships once and keep extraction info | [#504](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/504) | [#532](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/532) |
| T17 | high, bug | Read the Europe PMC response under its real key in the reference resolver | [#505](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/505) | [#522](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/522) |
| T18 | high, bug | Make title search use an existing CrossRef method | [#506](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/506) | [#522](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/522) |
| T19 | high, bug | Keep the grant number in parsed grants | [#507](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/507) | [#528](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/528) |
| T20 | high, bug | Give institutions the same URI in every run | [#508](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/508) | [#529](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/529) |
| T21 | high, bug | Align bibliography ids and citation positions in the claims writer | [#509](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/509) | [#520](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/520) |
| T22 | high, bug | Call the real agent signatures from the agentic CLI and register its command group | [#510](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/510) | [#521](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/521) |
| T23 | high, bug | Make the bibliography resolver use the real search and CrossRef client contracts | [#511](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/511) | [#522](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/522) |
| T24 | high, bug | Repair the claims path from review to writing | [#512](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/512) | [#520](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/520) |
| T25 | high, bug | Report failures in the pipeline and related steps instead of success | [#513](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/513) | [#533](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/533) (part; the merger parts are covered by [#523](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/523); dropped annotation triples were not reproduced on rdflib 7.6.0) |
| T26 | high, bug | Use `item.path` for test marker inference | [#514](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/514) | [#531](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/531) |
| T27 | high, bug | A test changes the shared `MagicMock` class | [#515](https://github.com/JonasHeinickeBio/pyEuropePMC/issues/515) | no change: false positive (each `MagicMock` instance has its own subclass) |
| T28 | medium, security | Pin and verify tools downloaded in CI | none | [#545](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/545) (the CodeScene CLI is not pinned: the vendor publishes no checksum) |
| T29 | medium, security | Pin the release tools in the publishing jobs | none | [#545](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/545) (`twine` is pinned by version, not by hash) |
| T30 | medium, security | Limit which variables a project `.env` file can set | none | [#539](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/539) |
| T31 | medium, security | Keep the disk cache off in directories owned by other users | none | [#544](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/544) |
| T32 | medium, security | Write only plain language names after Markdown code fences | none | [#537](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/537) |
| T33 | medium, security | Restrict image downloads to Europe PMC hosts | none | [#538](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/538) |
| T34 | medium, security | Sanitize image download filenames | none | [#538](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/538) |
| T35 | medium, security | Check ownership of the full-text file cache | none | [#543](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/543) |
| T36 | medium, security | Check cached PDFs before returning them | none | [#543](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/543) |
| T37 | medium, security | Check Unpaywall link targets in the XML fallback | none | [#543](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/543) |
| T38 | medium, security | Keep the MCP full-text index path inside its data directory | none | [#540](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/540) |
| T39 | medium, security | Limit requests to the review UI | none | [#541](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/541) |
| T40 | medium, security | Enforce lock file hashes in CI installs | none | [#545](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/545) |
| T41 | medium, security | Neutralize formula-like values in CSV and Excel exports | none | [#542](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/542) |
| T42 | medium, security | Escape record text in MCP Markdown and table output | none | [#542](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/542) |
| T43 | medium, security | Escape the BibTeX download of the review UI | none | [#541](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/541) |
| T44 | medium, security | Sanitize backslashes in RDF output filenames | none | [#533](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/533) |
| T45 | medium, bug | Unify the Unpaywall clients, honour `use_cache`, remove unused authorization setup | none | [#547](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/547) (safe part; merging the two `UnpaywallClient` classes is left to the maintainer) |
| T46 | medium, bug | Correct the ECitMatch request format | none | [#546](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/546) |
| T47 | medium, bug | Enforce the Semantic Scholar rate limit | none | [#546](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/546) |
| T48 | medium, bug | Do not mark failed or skipped agent results as completed | none | [#533](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/533) |
| T49 | medium, bug | Fix repository root paths in example scripts | none | [#534](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/534) |
| T50 | medium, bug | Repair examples that import removed APIs and add an import test | none | [#534](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/534) |
| T51 | medium, bug | Remove test references to parser functions that do not exist | none | [#546](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/546) |
| T52 | medium, bug | Fix the project root in `local_test.py` | none | [#534](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/534) |
| T53 | medium, bug | Replace a missing import in the RDF example | none | [#534](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/534) |
| T54 | medium, bug | Fix signature mismatches in the agentic CLI | none | [#521](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/521) |
| T55 | medium, bug | Remove an unsupported keyword argument in the agentic CLI | none | [#521](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/521) |
| T56 | medium, bug | Use separate classes per mock in the RDF mapper test | none | no change: false positive, same as T27 |
| T57 | low, bug | Use `item.path` in `_infer_markers` | none | [#531](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/531) |

## Package areas touched

Each box names an area and the pull requests that change it.
The areas come from `src/pyeuropepmc/`, plus tests, examples and CI workflows.
An arrow from A to B means that code in A imports from B; only a selection of these imports is drawn.

```mermaid
flowchart LR
    cli["cli: 521, 539, 541"]
    mcp["mcp: 540, 542"]
    ui["ui: 539, 541"]
    pipeline["pipeline: 533"]
    agentic["agentic: 520, 525, 533, 535"]
    claims["claims: 520, 527"]
    benchmark["benchmark: 526, 533"]
    fulltext["features/fulltext: 530, 536, 537, 538, 543"]
    enrich["features/enrich: 522, 523, 546, 547"]
    search["features/search: 546"]
    literature["features/literature: 528"]
    bibliography["features/bibliography: 522"]
    mappers["mappers: 529, 532"]
    cache["cache: 524, 544"]
    utils["utils: 539, 542"]
    tests["tests: 520-544, 546, 547"]
    examples["examples: 534"]
    ci["CI workflows: 545"]

    cli --> agentic
    cli --> mcp
    cli --> utils
    cli --> benchmark
    mcp --> agentic
    mcp --> fulltext
    ui --> agentic
    ui --> claims
    agentic --> claims
    claims --> agentic
    claims --> bibliography
    agentic --> cache
    fulltext --> cache
    fulltext --> enrich
    bibliography --> enrich
    search --> literature
    pipeline --> fulltext
    pipeline --> mappers
    benchmark --> fulltext
    mappers --> literature
```

## MCP server startup cost

[#535](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/535) loads LangChain and the OpenAI SDK on first use instead of at server start.
The figures below are for `import pyeuropepmc.mcp.server` on a Linux server with Python 3.10 and all extras installed, as medians of 11 fresh processes.

| Measure | Before | After |
| --- | --- | --- |
| Import time | 1.61 s | 0.89 s |
| Loaded modules | 2014 | 972 |
| Peak resident memory | 112.5 MB | 71.1 MB |

For comparison, peak resident memory is 7.1 MB for bare `python`, 25.8 MB for `import pyeuropepmc` and 53.8 MB for `import mcp.server`.

```mermaid
xychart-beta
    title "Peak resident memory (MB)"
    x-axis ["python", "pyeuropepmc", "mcp.server", "MCP before", "MCP after"]
    y-axis "MB" 0 --> 120
    bar [7.1, 25.8, 53.8, 112.5, 71.1]
```

![Bar chart of peak resident memory for the five measurements](audit-remediation-2026-12-memory.svg)

## Merge notes

- Most of these pull requests add entries under `## [Unreleased]` in `CHANGELOG.md` and will conflict there with each other.
- [#526](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/526) should merge before or together with [#533](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/533).
- [#539](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/539) changes behaviour that the tests of [#477](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/477) pin down.
- [#524](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/524) and [#544](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/544) both change `cache/cache.py`.
- [#530](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/530) and [#543](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/543) both change `fulltext_client.py`.
- [#539](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/539) and [#541](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/541) both change `ui/app.py`.
- [#540](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/540) and [#542](https://github.com/JonasHeinickeBio/pyEuropePMC/pull/542) both change `mcp/server.py`.
