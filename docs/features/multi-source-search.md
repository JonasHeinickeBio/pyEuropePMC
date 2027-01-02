# Multi-source search

`UnifiedSearch` sends one query to several literature sources in parallel, rewrites it for each source, and merges the answers into one deduplicated list of `LiteratureResult` records. Each source client can also be used on its own. This page covers both, the source registry, and the normalization helpers the clients share.

## Quick start

```python
from pyeuropepmc.features.search import UnifiedSearch

with UnifiedSearch() as searcher:  # Europe PMC, PubMed and arXiv
    results, report = searcher.search("chronic fatigue syndrome", limit=25)

print(f"{len(results)} records, {report.duplicates_removed} duplicates removed")
print(report.metadata["source_counts"])  # records returned by each source
print(report.metadata["source_errors"])  # {source: message} for sources that failed
for paper in results[:5]:
    print(paper.source, paper.publication_year, paper.title)
```

`UnifiedSearch` is also exported as `pyeuropepmc.UnifiedSearch`. The [API reference page](../api/unified-search.md) lists its members and errors.

## UnifiedSearch

`UnifiedSearch(sources=None, dedup_mode=DedupMode.BALANCED, timeout=30, rate_limit_delay=None, api_key=None, max_workers=None, translate=True, credentials=None, primary=..., primary_limit_factor=2.0, rate_limits=None, source_concurrency=1)`

| Parameter | Type | Default | Description |
|---|---|---|---|
| `sources` | `list[str]` or `None` | `None` | Source keys from the [registry](#sources); `None` means `["europepmc", "pubmed", "arxiv"]`. An unknown key raises `ValueError` |
| `dedup_mode` | `DedupMode` | `DedupMode.BALANCED` | Duplicate matching mode, from `pyeuropepmc.features.enrich.merger`; see [Deduplication](dedup.md) |
| `timeout` | `int` | `30` | Request timeout in seconds, passed to each client that accepts it |
| `rate_limit_delay` | `float` or `None` | `None` | Delay passed to every client, replacing the client's own default. `None` means 1.2 seconds, or 3 for arXiv, DBLP and Zenodo; see [Rate limits](#rate-limits) |
| `api_key` | `str` or `None` | `None` | Shortcut for `credentials={"api_key": ...}` |
| `max_workers` | `int` or `None` | `None` | Thread-pool size: how many sources one `search()` queries at once; `None` uses one thread per source |
| `translate` | `bool` | `True` | Rewrite the query for each source; see [Query translation](#query-translation) |
| `credentials` | `dict` or `None` | `None` | Credentials for sources that accept them; see [Credentials](#credentials) |
| `primary` | `str` or `None` | `"europepmc"` if selected, otherwise `None` | Source whose records anchor the merge and win ties; `None` treats all sources equally |
| `primary_limit_factor` | `float` | `2.0` | The primary source is asked for `limit` times this many records |
| `rate_limits` | `dict[str, float]` or `None` | `None` | Delay in seconds per source; wins over `rate_limit_delay` for the sources it names. A name that is not in `sources` raises `ValueError` |
| `source_concurrency` | `int` or `dict[str, int]` | `1` | How many calls one source may get at the same time from all threads sharing the object; see [Rate limits](#rate-limits) |

Clients are created at the first search. Use `UnifiedSearch` as a context manager or call `close()` to close them.

### search

`search(query, limit=25, sort=None, sources=None, diagnostics=False, **kwargs) -> tuple[list[LiteratureResult], MergeReport]`

| Parameter | Type | Default | Description |
|---|---|---|---|
| `query` | `str` | required | Query string |
| `limit` | `int` | `25` | Records requested from each source; the primary source is asked for `limit × primary_limit_factor` |
| `sort` | `str` or `None` | `None` | `"relevance"`, `"date"` or `"citations"`, translated into each source's own sort vocabulary; see below |
| `sources` | `list[str]` or `None` | `None` | Query only these configured sources |
| `diagnostics` | `bool` | `False` | Add a status record per source to `report.metadata["source_status"]`, the successful and failed sources, and `provenance` and `matched_sources` on every record; see [Source status and provenance](#source-status-and-provenance) |
| `**kwargs` | | | Passed to the sources whose `search()` accepts them |

`sort` takes one of three canonical values, which `UnifiedSearch` rewrites into what each source expects:

| `sort` | Europe PMC | PubMed | arXiv | OpenAlex | Semantic Scholar |
|---|---|---|---|---|---|
| `"relevance"` | default order | `relevance` | default order | `relevance` | default order |
| `"date"` | `P_PDATE_D desc` | `pub_date` | `date` | `date` | `publicationDate:desc` |
| `"citations"` (alias `"citation_count"`) | `CITED desc` | not supported | not supported | `citation_count` | `citationCount:desc` |

Crossref supports all three, newest or most cited first.

A source that cannot sort the way you asked keeps its own default order instead of receiving a value it would reject. Any other `sort` value is passed through unchanged, so a source-native value such as `sort="P_PDATE_D desc"` still works when Europe PMC is the only source you query.

A failing source does not stop the others. `report` is a [`MergeReport`](dedup.md#mergereport), and `report.metadata` holds:

| Key | Content |
|---|---|
| `source_counts` | Records each source returned, before deduplication |
| `source_errors` | `{source: message}` for sources that failed, including `"client not initialised"` |
| `effective_limits` | `{source: {"rate_limit_delay", "max_concurrency"}}` for the queried sources: the limits that applied to this search |
| `source_status` | With `diagnostics=True`: the status record of each source; see [Source status and provenance](#source-status-and-provenance) |
| `successful_sources`, `failed_sources` | With `diagnostics=True`: the queried sources whose status is `ok` or `empty`, and the rest |
| `source_times` | Seconds from the start of the parallel requests until each source finished |
| `sources_used` | The sources queried |
| `primary_source`, `primary_records`, `added_by_source` | With a primary source: its name, how many merged records match one of its records, and how many new records each other source added |

### Sources named in a call

`search(query, sources=[...])` may name any registered source, not only the ones the object was built with. A source that is not yet in use gets its client on first use, with the same credentials, timeout and delay as the others and one slot of concurrency, and a source that cannot be created (a missing optional package) is reported as `unavailable` with the reason instead of silently contributing nothing. An unknown name raises `ValueError` before any request.

### Source status and provenance

`report.metadata` always says how many records each source returned (`source_counts`) and which sources raised (`source_errors`). It does not say why a source returned nothing, or whether it was asked at all. With `diagnostics=True` the result keeps its shape and gains:

- `report.metadata["source_status"]`: one record per source you queried.
- `report.metadata["successful_sources"]` and `report.metadata["failed_sources"]`: the queried sources by outcome. A source that answered with nothing is successful; `error`, `rate_limited` and `unavailable` are failed. The queried sources themselves are in `sources_used`.
- `provenance` on every merged record: one `{"source", "source_id"}` for each input record that was merged into it, in the order the sources were asked. `source` is the registry key used in `source_status`, and `source_id` the identifier that source gave the record. `record.source` and `record.source_id` still describe only the record that won the merge.
- `matched_sources` on every merged record: the sources that returned that paper, in the order the sources were asked, found by the DOI, PMID or title they share. The names are the registry keys. `record.source` is the source whose version of the record won the merge, and that source is always in the list; for Semantic Scholar `record.source` reads `semanticscholar` and the list has `semantic_scholar`. It is an extra field of the record, so `record.model_dump()` has it too.

```python
results, report = searcher.search("chronic fatigue syndrome", limit=10, diagnostics=True)
for name, row in report.metadata["source_status"].items():
    print(name, row["status"], row["records"], row["error"])
print(results[0].source, results[0].matched_sources)  # europepmc ['europepmc', 'pubmed']
print(results[0].provenance)
# [{'source': 'europepmc', 'source_id': '...'}, {'source': 'pubmed', 'source_id': '...'}]
if report.metadata["failed_sources"]:
    print("incomplete search:", report.metadata["failed_sources"])
```

```mermaid
flowchart LR
    Q[search] --> S[each queried source]
    S -- ok or empty --> OK[successful_sources]
    S -- error, rate_limited or unavailable --> F[failed_sources]
    OK --> M[merge and deduplicate]
    M --> R[records with provenance]
```

| Field | Content |
|---|---|
| `status` | `ok`: records came back. `empty`: the source answered with none; a client that caught its own failure and returned nothing (an HTTP 403, a page that is not JSON) is `error` instead, not `empty`. `error`: the request raised. `rate_limited`: it raised HTTP 429 or a rate-limit message. `unavailable`: the client could not be created (a missing optional package, for instance), so no request was made |
| `records` | Records returned, before deduplication |
| `seconds` | Seconds from the start of the parallel requests until the source finished; `null` for `unavailable` |
| `limit` | Records asked for (the primary source is asked for `limit × primary_limit_factor`) |
| `query`, `sort` | The query after [translation](#query-translation) and the sort value actually sent (`null` when the source cannot sort that way); `null` for `unavailable` |
| `error` | `null`, or `{"type", "message", "http_status"}`; for `unavailable` the message is why the client could not be created |
| `retry_after` | Seconds from the server's `Retry-After` header for a `rate_limited` source, when it sent a number |
| `rate_limit_delay`, `max_concurrency` | The [limits](#rate-limits) that applied to the source |
| `waited_seconds` | How long the call waited for a free slot under `max_concurrency` before it ran |

The rows are plain JSON. A failing or unavailable source never stops the others, with or without `diagnostics`; `search_all` does not take the option.

### search_all

`search_all(query, limit=25, **kwargs) -> tuple[dict[str, list[LiteratureResult]], dict[str, str]]`

Queries every configured source without deduplication and returns `(results_by_source, errors_by_source)`:

```python
from pyeuropepmc.features.search import UnifiedSearch

with UnifiedSearch(sources=["pubmed", "arxiv", "clinicaltrials"], rate_limit_delay=3.0) as searcher:
    per_source, errors = searcher.search_all("biomarkers", limit=10)

for source, papers in per_source.items():
    print(f"{source}: {len(papers)} records")
print(errors)
```

### Query translation

With `translate=True` the query is rewritten for each source by `pyeuropepmc.features.search.translate_query(query, source)`. For `TITLE:"gene editing" AND CRISPR`:

| Sources | Query sent |
|---|---|
| `europepmc`, `pubmed`, `clinicaltrials` | `TITLE:"gene editing" AND CRISPR`, passed through |
| `arxiv` | `all:"gene editing CRISPR"`; a query that already uses arXiv prefixes such as `ti:` or `cat:` is sent as written |
| `openalex`, `semantic_scholar`, `crossref`, `core`, `zenodo`, `doaj`, `dblp`, `hal`, `biorxiv`, `medrxiv` | `gene editing CRISPR`, with field tags, Boolean operators, quotes and parentheses removed |

Field syntax is not converted between Europe PMC and PubMed, so a fielded query written for one of them reaches the other as written. `translate_query()` never raises and returns the query unchanged for an unknown source.

## Sources

```python
from pyeuropepmc.features.search import registry

print(registry.available_sources())
print(registry.available_sources(installed_only=True))  # skip sources whose optional package is missing
print(sorted(registry.source_capabilities("europepmc")))  # ['date_filter', 'fulltext', 'get_paper', 'search']
```

| Key | Client | Covers | Credentials |
|---|---|---|---|
| `europepmc` | `EuropePMCLiteratureAdapter`, wrapping [`SearchClient`](search/README.md) | Europe PMC | |
| `pubmed` | `PubMedClient` | PubMed through NCBI E-utilities | `email` |
| `arxiv` | `ArxivClient` | arXiv preprints; see [arXiv client](arxiv.md) | |
| `biorxiv` | `BioRxivClient` | bioRxiv preprints across a requested date range (default last 30 days, historical back to 2013-11-07); see [bioRxiv and medRxiv](#biorxiv-and-medrxiv) | |
| `medrxiv` | `MedRxivClient` | medRxiv preprints across a requested date range (historical back to 2019-06-06), the same way | |
| `clinicaltrials` | `ClinicalTrialsClient` | ClinicalTrials.gov; see [ClinicalTrials.gov client](clinical-trials.md) | |
| `semantic_scholar` | `SemanticScholarLiteratureAdapter` | Semantic Scholar; needs `pip install "pyeuropepmc[semanticscholar]"` | `api_key` |
| `openalex` | `OpenAlexLiteratureAdapter` | OpenAlex | `email` |
| `crossref` | `CrossrefSearchClient` | Works registered with Crossref; see [Crossref](#crossref) | `email` |
| `zenodo` | `ZenodoClient` | Zenodo datasets, software and publications | |
| `doaj` | `DOAJClient` | Directory of Open Access Journals articles | |
| `dblp` | `DBLPClient` | DBLP computer-science bibliography | |
| `hal` | `HALClient` | HAL open archive | |
| `core` | `COREClient` | CORE open-access aggregator; needs a free CORE API key | `api_key` |

ORCID and NIH iCite are enrichment clients that look up known identifiers, not search sources; see [ORCID and iCite clients](orcid.md).

### Credentials

```python
from pyeuropepmc.features.search import UnifiedSearch

with UnifiedSearch(
    sources=["europepmc", "pubmed", "semantic_scholar", "core"],
    credentials={"api_key": "YOUR_KEY", "email": "you@example.org"},
) as searcher:
    results, report = searcher.search("CRISPR", limit=10)
```

- `api_key` is passed to both Semantic Scholar and CORE; to use different keys, create those clients directly. `COREClient` reads the `CORE_API_KEY` environment variable when it gets no key.
- `email` is added to the User-Agent header of PubMed and Crossref requests (Crossref's polite pool; without it `CrossrefSearchClient` reads `CROSSREF_EMAIL`) and puts OpenAlex requests in its polite pool (the address is sent as the `mailto` parameter).
- Constructor arguments a client does not accept are discarded. A credential the registry lists for that source is logged as a warning when it is dropped, so a mismatch does not pass unnoticed; other arguments are dropped at debug level.

### Rate limits

| Client | Own default `rate_limit_delay` (seconds) |
|---|---|
| `PubMedClient` | 0.35 |
| `ClinicalTrialsClient` | 0.5 |
| `EuropePMCLiteratureAdapter`, `OpenAlexLiteratureAdapter`, `CrossrefSearchClient`, `DOAJClient`, `HALClient`, `COREClient`, `BioRxivClient`, `MedRxivClient` | 1.0 |
| `SemanticScholarLiteratureAdapter` | 1.2 |
| `ArxivClient`, `ZenodoClient`, `DBLPClient` | 3.0 |

`UnifiedSearch` sets each client's delay itself, in this order:

1. `rate_limits[source]`, when you name the source there.
2. `rate_limit_delay`, when you pass it: the same delay for every source, as before.
3. Otherwise 1.2 seconds (Semantic Scholar's limit without a key), but never less than the provider asks for: arXiv, DBLP and Zenodo get 3 seconds. Up to 4.4.0 these three were paced at 1.2 seconds too, which is faster than arXiv's published limit of one request every three seconds.

```python
searcher = UnifiedSearch(
    sources=["europepmc", "pubmed", "arxiv", "openalex"],
    rate_limits={"pubmed": 0.4, "openalex": 0.2, "arxiv": 5.0},  # seconds between requests
    source_concurrency={"pubmed": 2},                          # calls to PubMed at the same time
)
print(searcher.limits)
# {'europepmc': {'rate_limit_delay': 1.2, 'max_concurrency': 1}, 'pubmed': {...}, ...}
```

**Concurrency has two levels.** `max_workers` is how many sources one `search()` queries at once (default: all of them). `source_concurrency` is how many calls one source gets at the same time from every thread that shares the `UnifiedSearch` object (default 1 for each source). A single `search()` makes one call per source, so the second level only matters when searches overlap, as they do in a server where several agents share one object; the later calls wait for the earlier ones instead of hitting the provider together. `waited_seconds` in the [diagnostics](#source-status-and-provenance) shows how long a call waited. The delay is enforced by the source's client: each HTTP request starts at least that long after the previous one of the same client, whichever thread made it (measured against arXiv with three overlapping searches: requests exactly 3.0 s apart). So the delay holds even with `source_concurrency` above 1; the cap only decides how many calls may be in flight and queue.

**The effective limits are in every result.** `report.metadata["effective_limits"]` maps each queried source to its `rate_limit_delay` and `max_concurrency`, so the limits that applied are recorded with the data; the diagnostics rows repeat them next to the error and `Retry-After` of a source that was rate limited.

**Safe defaults for repeated and large searches.** Keep `source_concurrency` at 1, keep the default delays or raise them (`rate_limits={"arxiv": 5.0}`), pass `credentials` for the sources that raise their limit with a key or an e-mail address (Semantic Scholar, NCBI, OpenAlex, Unpaywall), request fewer records per source rather than more, and look for `rate_limited` in the diagnostics before retrying. A server that is rate limited keeps its `Retry-After` in `source_status`; waiting that long is the polite response. `UnifiedSearch` does not re-ask a failed source on its own (see [When a source fails](#when-a-source-fails)); the clients retry only what a retry can fix: transport failures and HTTP 408/425/429/5xx, up to five tries with exponential backoff (1, 2, 4, 8 s) or, when the response carries a `Retry-After`, the wait the server asked for. A server that asks for more than 30 seconds is not asked again: the error carries the advice in `context["retry_after"]`. The Semantic Scholar adapter asks again up to four times on HTTP 429 the same way.

### When a source fails

A source that fails never stops the others, but its records are missing from the merged result. With `diagnostics=True` the `status` of each source says what happened and what helps:

| `status` | Meaning | What to do |
|---|---|---|
| `ok` | Records came back | |
| `empty` | The source answered with no records | The query matched nothing there; try another source or a looser query |
| `rate_limited` | HTTP 429 or a rate-limit message | Wait `retry_after` seconds if it is given, then ask that source again, with a longer `rate_limits[source]` for repeated searches |
| `error` | The request failed: a rejected key, a block page, an outage | Read `error["message"]` and `error["http_status"]`; another source is the fallback |
| `unavailable` | The client could not be created | Install the optional package the message names |

Three failures seen in live tests on 26 October 2026, and the same pattern for other providers:

- **Semantic Scholar** answered HTTP 403 without a key, and also with a key that was wrong (a stale `SEMANTIC_SCHOLAR_API_KEY` in the shell overrode the right one). With a valid key it answered HTTP 429 to most requests; since 4.5.0 the adapter asks again up to four times, which succeeded in 6 of 6 searches. Pass `credentials={"api_key": ...}`.
- **DBLP** answered with a "making sure you're not a bot" page (HTTP 202, HTML) instead of JSON. That is reported as `error`, not `empty`. It is the provider's decision; retry later, or use another source for computer-science papers.
- **OpenAlex** is polite-pool only with an `email` in `credentials`.

**A fallback order.** Nothing in the library chooses a replacement for you, so decide the order for your question and add the next source when one failed (the sources that worked are asked again):

```python
FALLBACK = {                       # who to ask when the first choice failed
    "semantic_scholar": "openalex",
    "dblp": "openalex",
}

results, report = searcher.search(query, sources=["europepmc", "pubmed", "semantic_scholar"],
                                  diagnostics=True)
status = report.metadata["source_status"]
failed = [n for n, row in status.items() if row["status"] in {"error", "rate_limited"}]
fallbacks = [FALLBACK[n] for n in failed if n in FALLBACK and FALLBACK[n] not in status]
if fallbacks:                     # one merged result again, with the fallbacks added
    kept = [n for n in status if n not in failed]
    results, report = searcher.search(query, sources=kept + fallbacks, diagnostics=True)
```

Suggested starting points, not measured rankings: for biomedical questions Europe PMC and PubMed first, then OpenAlex for the citation counts and works they miss, then Semantic Scholar when you have a key; for computer science arXiv and OpenAlex first, with DBLP and Semantic Scholar as additions that may be blocked. Over MCP the same applies to `unified_search(diagnostics=True)`: its `sources` field has the status of each source.

### Missing optional packages

If a selected source cannot be created, for example `semantic_scholar` without the `semanticscholar` package, `UnifiedSearch` logs a warning, skips the source and reports `"client not initialised"` in `source_errors`. `registry.load_source(name, **kwargs)` instead raises `OptionalDependencyError` (from `pyeuropepmc._optional_imports`, a subclass of `ImportError`) with the `pip install` command.

### Register a source

```python
from pyeuropepmc.features.search import registry

registry.register_source(
    registry.SourceSpec(
        name="my_repo",
        target="my_package.clients:MyRepoClient",  # imported on first use
        extras=("my_sdk",),                        # modules the client needs
        capabilities=frozenset({"search", "get_paper"}),
        credential_kwargs=("api_key",),
    )
)
```

`SourceSpec(name, target, extras=(), pip_extra=None, capabilities=frozenset({"search"}), credential_kwargs=())`. Registering an existing name raises `ValueError` unless you pass `replace=True`.
An installed package can register its sources without the caller doing anything. It publishes a zero-argument function, which calls `register_source`, under the `pyeuropepmc.sources` entry-point group:

```toml
[project.entry-points."pyeuropepmc.sources"]
my_repo = "my_package.plugin:register"
```

The registry runs these functions once per process, on the first listing or lookup (`available_sources`, `get_source_spec`, `source_capabilities` or `load_source`), so `UnifiedSearch` sees the sources too. `import pyeuropepmc` loads no plugin. A function that raises is logged as a warning with its entry-point name, and the other sources stay available. `registry.load_entry_point_sources(group=...)` is only needed for a different group.

The client class must accept `rate_limit_delay`, `timeout` or the credential names as keyword arguments (others are dropped) and return `LiteratureResult` objects from `search(query, limit=...)`. Its records can carry the source's own name, for example `LiteratureResult(source="my_repo", ...)`; the deduplicator ranks a name it does not know below the built-in sources.

## Using a source client directly

The clients in `pyeuropepmc.features.search` share `search(query, limit=25, sort=None, **kwargs) -> list[LiteratureResult]` and `get_paper(identifier) -> LiteratureResult | None`, and can be used as context managers. The Semantic Scholar and OpenAlex adapters have the same two methods but no context-manager support.

### PubMed

```python
from pyeuropepmc.features.search import PubMedClient

with PubMedClient(email="you@example.org") as client:
    papers = client.search("ME/CFS", limit=10, sort="date")
    paper = client.get_paper("32791984")
    batch = client.get_papers_batch(["32791984", "32882182"])

print(paper.title, paper.doi, len(batch))
```

`PubMedClient(rate_limit_delay=0.35, timeout=15, cache_config=None, email=None, tool_name="pyeuropepmc")`:

- `search()` runs ESearch and then ESummary; `sort` is the E-utilities sort value, such as `"relevance"` or `"date"`.
- `get_paper(pmid, use_efetch=False)` and `get_papers_batch(pmids, use_efetch=False)` use ESummary. With `use_efetch=True` they read the full EFetch record, with one request per PMID. It adds MeSH terms, publication types, keywords and grants under `pubmed_data`, the PMCID, and each author's ORCID and affiliations (several joined with `"; "`). The DOI and PMCID are the record's own, from its `<PubmedData><ArticleIdList>`, with the DOI falling back to `<ELocationID>`; a record without a PMCID gets `pmcid=None`.
- `pmid_for_citation(author=None, year=None, journal=None, volume=None, first_page=None, title=None)` resolves a citation with ECitMatch and returns the PMID or `None`. ECitMatch matches on journal, year, volume, first page and author; `title` is not sent.

### bioRxiv and medRxiv

```python
from pyeuropepmc.features.search import BioRxivClient, UnifiedSearch

with BioRxivClient() as client:
    recent = client.search("single cell", limit=10, date_from="2026-12-01", date_to="2026-12-02")
    history = client.search(
        "CRISPR",
        limit=25,
        date_from="2014-01-01",
        date_to="2014-01-31",
        max_pages=None,  # paginate through the entire window (default cap: 20 pages)
        category="cell_biology",
    )
    print(client.last_search_info)
    paper = client.get_paper("10.1101/339747")

# europepmc does not filter by date_from/date_to, so it is left out here.
with UnifiedSearch(sources=["biorxiv", "medrxiv"]) as searcher:
    results, report = searcher.search(
        "long covid",
        limit=10,
        date_from="2020-01-01",
        date_to="2020-06-30",
        max_pages=20,
        diagnostics=True,
    )
```

The [bioRxiv API](https://api.biorxiv.org/), which serves both servers, has no keyword search. It lists the preprints posted or revised in a date interval, 30 per request and oldest first, and looks one up by DOI. These two sources therefore **filter preprints client-side across the requested date window** (default: last 30 days, or any historical window back to each server's earliest date). No match means none among the records that were read. For indexed Boolean/full-text search over preprints, use `europepmc`.

- Every word of the query must start a word in the title or abstract, ignoring case. Boolean operators, phrases and field tags are not supported.
- Pass `date_from` and `date_to` as `YYYY-MM-DD` strings or `datetime.date` objects (inclusive). When omitted, `date_to` defaults to today (UTC) and `date_from` to 30 days before `date_to`. `UnifiedSearch.search` forwards both to the sources that accept them; `europepmc` accepts them but does not filter by them.
- **Provider history bounds (`MIN_DATE`):** bioRxiv starts on `2013-11-07` and medRxiv on `2019-06-06`. A `date_from` before `MIN_DATE` is clamped to `MIN_DATE` (`date_clamped: true`); a window ending before `MIN_DATE` returns `[]` without making any HTTP request (`before_min_date: true`).
- **Pagination (`max_pages`):** By default a search makes at most 20 requests (about 600 records, newest first) so wide modern windows do not stall. Pass `max_pages=<int>` (`>= 2`, one discovery request at cursor `0` plus at least one newest page; single-page intervals still make only one request) on `BioRxivClient(...)` / `MedRxivClient(...)` or per call in `search(...)` to adjust the cap, or `max_pages=None` to scan every page in the interval. When the cap leaves older records unread, a warning is logged and `truncated: true` with `unread_records` is recorded.
- **Optional `category` filter:** Passed directly to the API's `category` query parameter (spaces converted to underscores, e.g. `"cell biology"` -> `"cell_biology"`). The API ignores a name it does not know, so the client raises `ValueError` then. Use the names the records report in `extra_metadata["category"]`.
- **Coverage metadata:** After each search, `client.last_search_info` records the effective/requested dates, `date_clamped`, `before_min_date`, `pages_fetched`, `total_records`, `records_scanned`, `unread_records`, `truncated` (page-cap truncation), and `stop_reason` (`"complete"`, `"limit_reached"`, `"page_cap"`, or `"before_min_date"`). `unread_records` reports all unexamined records whether the scan stopped at `limit` or `max_pages`. With `UnifiedSearch.search(..., diagnostics=True)`, this dict is copied into `report.metadata["source_status"][source]["search_info"]`. A DOI lookup reads no window: it sets `mode` to `"doi"` and leaves the dates and record counts `None`.
- A query that is a single DOI is looked up directly, whatever its date. The DOI of the published journal article is not found.
- Results are newest first whatever `sort` says, and each DOI appears once, with its newest version in the window.
- `extra_metadata` holds `preprint_server`, `date` (when that version was posted, ISO), `version`, `category`, `license` and `published_doi` (the journal article, or `None`). `publication_year` is the year of that version, `journal` is the server's name, and there is no citation count.
- The API states no rate limit. The clients wait 1 second between requests (1.2 under `UnifiedSearch`), so a 20-request search takes half a minute or more (and unbounded scans over busy intervals can take much longer). The request timeout is 60 seconds; `UnifiedSearch` passes its own `timeout` (30 by default).

### Semantic Scholar and OpenAlex

```python
from pyeuropepmc.features.literature.adapters import (
    OpenAlexLiteratureAdapter,
    SemanticScholarLiteratureAdapter,
)

semantic_scholar = SemanticScholarLiteratureAdapter(api_key=None)
papers = semantic_scholar.search("machine learning", limit=10)

openalex = OpenAlexLiteratureAdapter()
works = openalex.search("CRISPR", limit=10, sort="citation_count")

print(len(papers), len(works))
```

`SemanticScholarLiteratureAdapter(enrichment_client=None, api_key=None, rate_limit_delay=1.2, timeout=15)` passes `sort` to Semantic Scholar as given. `OpenAlexLiteratureAdapter(enrichment_client=None, rate_limit_delay=1.0, timeout=15, cache_config=None)` accepts `sort` values `"citation_count"`, `"date"` and `"relevance"`. Both classes are also exported by `pyeuropepmc.features.literature`. Semantic Scholar answers HTTP 429 to most requests, with a key as well as without one, so a search is made in up to four attempts (the first plus three retries, each paced by the client's delay, waiting as `Retry-After` says as seconds or as a date, else 1.5 s, 3 s, 6 s, never more than 10 s) before it is reported as `rate_limited`; the key is read from `SEMANTIC_SCHOLAR_API_KEY` when `api_key` is not passed, and a key the service does not accept is an HTTP 403 `error`, not an empty source.

### Crossref

```python
from pyeuropepmc.features.search import CrossrefSearchClient, UnifiedSearch

with CrossrefSearchClient(email="you@example.org") as client:
    papers = client.search("long covid", limit=150, sort="date", author="Smith")
    paper = client.get_paper("10.1038/s41586-020-2649-2")

with UnifiedSearch(sources=["europepmc", "crossref"]) as searcher:
    results, report = searcher.search("long covid", limit=10, author="Smith")
```

`CrossrefSearchClient(rate_limit_delay=1.0, timeout=30, email=None)` requests pages of up to 100 records until `limit` is reached; `offset` skips records (at most 10,000). Its `search()` also takes these filters:

| Argument | Sent to Crossref as |
|---|---|
| `doi` | `filter=doi:...` |
| `title` | `query.bibliographic`, which also matches author names, journal and year |
| `author` | `query.author` |

Through `UnifiedSearch.search()` the filters narrow the Crossref records only; the other sources ignore them. Abstracts are returned without their JATS tags, and only when the publisher deposited one. To look up metadata for a DOI you already have, the [enrichment client](../guides/enrichment.md) returns more fields.

### Zenodo, DOAJ, DBLP, HAL and CORE

```python
from pyeuropepmc.features.search import COREClient, DBLPClient, DOAJClient, HALClient, ZenodoClient

with ZenodoClient() as client:
    datasets = client.search_datasets("metabolomics", limit=10)

with DOAJClient() as client:
    articles = client.search("open access publishing", limit=10)

with DBLPClient() as client:
    cs_papers = client.search("knowledge graph", limit=10)

with HALClient() as client:
    hal_papers = client.search("neuroscience", limit=10)

with COREClient(api_key="YOUR_CORE_KEY") as client:
    core_papers = client.search("machine learning", limit=10)

for paper in datasets + articles + cs_papers + hal_papers + core_papers:
    print(paper.source, paper.title)
```

- `ZenodoClient(rate_limit_delay=3.0, timeout=30)` also offers `search_publications(query, limit=25)` and `search_software(query, limit=25)`.
- `COREClient(api_key=None, rate_limit_delay=1.0, timeout=30)` returns at most 100 records per call; `search(..., fulltext_only=True)` limits results to records with full text.
- `DOAJClient` and `HALClient` default to a 1.0-second delay, `DBLPClient` to 3.0 seconds.

## Resolving an identifier

`IdentifierResolver` finds the record behind a DOI, PMID, PMCID or arXiv id, so you do not
have to pick the client and method yourself:

```python
from pyeuropepmc import IdentifierResolver

with IdentifierResolver() as resolver:
    result = resolver.resolve("https://doi.org/10.1093/nar/gkr1124")

if result.match:
    print(result.match.source, result.match.pmid, result.match.pmcid, result.match.doi)
else:
    print(result.status, result.error, [m.source_id for m in result.matches])
```

The kind of identifier is decided in this order, and each kind has one source:

| Kind | Accepted forms | Asked |
|------|----------------|-------|
| PMCID | `PMC3258128`, any case | Europe PMC |
| arXiv | `1706.03762`, `arXiv:1706.03762v5`, `hep-th/9901001`, `arxiv.org/abs/` and `/pdf/` URLs, `10.48550/arXiv.` DOIs | arXiv |
| PMID | bare digits, `PMID:` prefix, PubMed URL | Europe PMC, `SRC:MED` |
| DOI | bare, `doi:` prefix, `doi.org` URL | Europe PMC |

Bare digits are always read as a PMID; write `PMC` in front of a PMC ID. There is no fallback
from one source to the other: a DOI that Europe PMC does not hold stays unresolved even if it
exists elsewhere. Publisher identifiers such as PIIs are not supported.

```mermaid
flowchart TD
    A[identifier] --> B{kind?}
    B -- unknown --> U[unresolved, nothing sent]
    B -- arXiv --> X[arXiv]
    B -- DOI, PMID, PMCID --> E[Europe PMC]
    X --> R{records carrying the identifier}
    E --> R
    X -- request fails --> F[failed]
    E -- request fails --> F
    R -- one --> OK[resolved]
    R -- several --> M[ambiguous]
    R -- none --> N[unresolved]
```

`result.status` is one of:

- `resolved`: one record, in `result.match`.
- `ambiguous`: several records carry the identifier. They are all in `result.matches` and
  `result.match` is `None`.
- `unresolved`: the source has no such record, or the text is not a supported identifier.
- `failed`: the request failed, so it is unknown whether the record exists; `result.error`
  says why. `resolve()` does not raise for this.

A match holds `source` (`europepmc` or `arxiv`), `source_id`, `epmc_source`, `title` and the
identifiers the record reports (`doi`, `pmid`, `pmcid`, `arxiv_id`). One arXiv limitation: an
answer that cannot be parsed is logged by `ArxivClient` and shows up as `unresolved`.

The same call is on the clients. Use one resolver or client for a series of lookups, so that
the rate limit applies across them.

```python
from pyeuropepmc import ArticleClient, FullTextClient, UnifiedSearch

with ArticleClient() as articles:
    match = articles.resolve_identifier("22140100").match
    if match and match.epmc_source:
        details = articles.get_article_details(match.epmc_source, match.source_id)

with FullTextClient() as fulltext:
    match = fulltext.resolve_identifier("10.1093/nar/gkr1124").match
    if match and match.pmcid:
        xml = fulltext.get_fulltext_content(match.pmcid)

# Only asks sources the object is configured with, under its rate and concurrency limits.
with UnifiedSearch(sources=["europepmc", "arxiv"]) as search:
    result = search.resolve_identifier("arXiv:1706.03762")
```

## LiteratureResult

All clients return `pyeuropepmc.models.LiteratureResult`, a Pydantic model:

| Field | Type | Description |
|---|---|---|
| `doi` | `str` or `None` | Lower-cased, without a `https://doi.org/` prefix |
| `pmid`, `pmcid` | `str` or `None` | |
| `title` | `str` or `None` | |
| `authors` | `list[Author]` or `None` | `Author(name, orcid=None, affiliation=None, institution=None, position=None)` |
| `publication_year` | `int` or `None` | |
| `journal` | `str` or `None` | |
| `abstract` | `str` or `None` | |
| `citation_count` | `int` or `None` | |
| `source` | `str` | The source's name, stripped and lower-cased. The built-in sources use `europepmc`, `pubmed`, `semanticscholar`, `openalex`, `crossref`, `unpaywall`, `arxiv`, `clinicaltrials`, `zenodo`, `doaj`, `dblp`, `hal`, `core` and `icite`; a [registered source](#register-a-source) uses its own name. A value that is not a plain identifier (lower-case letters and digits joined by `_`, `.` or `-`) raises `ValidationError` |
| `source_id` | `str` | Identifier within the source |
| `extra_metadata` | `dict` or `None` | Source-specific values |
| `semantic_scholar_data`, `openalex_data`, `pubmed_data` | `dict` or `None` | Raw source records |

Semantic Scholar records have `source="semanticscholar"`, while the registry key is `semantic_scholar`. The model accepts additional fields. `to_paper_entity()` converts a result to a `PaperEntity`, and `merge(other)` returns a new result that fills this result's empty fields from `other`.

## Normalization utilities

The clients clean identifiers and text with functions from `pyeuropepmc.features.literature`:

```python
from pyeuropepmc.features.literature import (
    is_valid_doi,
    normalize_abstract,
    normalize_author_name,
    normalize_doi,
    normalize_mesh_terms,
    normalize_paper_title,
    normalize_pmid,
)

print(normalize_doi("https://doi.org/10.1000/ABC.123"))              # 10.1000/abc.123
print(is_valid_doi("10.1000/xyz"), is_valid_doi("abc"))              # True False
print(normalize_author_name("John Smith"))                           # Smith, John
print(normalize_author_name("Smith JA"))                             # Smith, JA
print(normalize_paper_title("  CRISPR   screens.  "))                # CRISPR screens
print(normalize_abstract("BACKGROUND: Some   text."))                # Some text.
print(normalize_mesh_terms(["neoplasms", "Neoplasms", " Humans "]))  # ['neoplasms', 'Humans']
print(normalize_pmid("PMID:12345678"))                               # 12345678
```

| Function | Returns |
|---|---|
| `normalize_doi(doi)` | Lower-cased DOI without resolver or `doi:` prefix; `None` if it is not a DOI |
| `is_valid_doi(doi)`, `is_valid_pmid(pmid)` | `bool` |
| `normalize_pmid(pmid)` | The digits as a `str`, or `None` |
| `normalize_author_name(name)` | `"First Last"` becomes `"Last, First"`; `"Last, First"` is kept; `"Last Initials"`, the form PubMed and Europe PMC use, becomes `"Last, Initials"` (`"Smith JA"` → `"Smith, JA"`). An all-capitals name such as `"WANG LI"` is read as `"First Last"`, because nothing marks the surname |
| `normalize_author_list(authors)` | The list of author dicts with normalized names |
| `normalize_paper_title(title)` | Unicode NFKC, collapsed whitespace, trailing punctuation removed |
| `normalize_abstract(abstract, strip_headers=True)` | Section labels such as `BACKGROUND:` removed, whitespace collapsed |
| `normalize_mesh_terms(terms)` | Trimmed terms with case-insensitive duplicates removed |
| `normalize_journal_title(journal)`, `normalize_affiliation(affiliation)`, `normalize_to_nfkc(text)` | Unicode and whitespace cleanup |

## See also

- [Deduplication](dedup.md)
- [Searching Europe PMC](search/README.md)
- [ORCID and iCite clients](orcid.md)
