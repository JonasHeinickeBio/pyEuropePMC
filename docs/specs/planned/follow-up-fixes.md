# Follow-up fixes

Target specifications, all to build. The task table is in
[ARCHITECTURE.md, section 5](../../ARCHITECTURE.md#5-the-plan). Paths are relative to `src/pyeuropepmc/`
unless they start with `tests/`, `docs/` or `examples/`. Where a task names a draft PR, its code is not
on `main` yet.

### TASK-06: Update the env loader fixtures after the allow-list merge

#### Status

To build, part of merge wave 3: a commit made when #539 is merged after #477.

#### Purpose

#539 limits what a project `.env` sets, so tests from #477 that use made-up names fail.

#### Interface

The test fixture adds its variable names to the allow-list in `utils/env_loader.py` (`_DIRECTORY_ENV_KEYS` in #539); `test_export_prefix_becomes_part_of_the_name` is updated to the new behaviour.

#### Inputs and outputs

Test fixture names in; no change to the loader.

#### Invariants and error behaviour

No production key is added to the allow-list for the sake of a test.

#### Limits

None.

#### Tests to add

The existing `tests/utils` files.

#### Acceptance criteria

1. `pytest tests/utils` passes.
2. `git diff` changes no file under `src/`.

#### Non-goals

Changing the allow-list policy.

#### Open questions

The owner may still change the default in #539.

### TASK-07: Remove the strict xfails that the fixes turn into passes

#### Status

To build, part of merge wave 2: a commit made when #520 and #521 are merged after #480 and #485.

#### Purpose

#520 and #521 fix behaviour that #480 and #485 mark as strict xfail, which turns into failures.

#### Interface

Delete the `xfail` markers the fixes satisfy.

#### Inputs and outputs

Test files only.

#### Invariants and error behaviour

An xfail for behaviour that is still unfixed stays, for example the `--mode` values in #485.

#### Limits

None.

#### Tests to add

None; existing tests change.

#### Acceptance criteria

1. `pytest tests/unit/agentic tests/cli` reports no unexpected pass and no failure.

#### Non-goals

Fixing the remaining xfails.

#### Open questions

None.

### TASK-08: Move the batch chunking helper out of the MCP package

#### Status

To build, after #551.

Issue: #558

#### Purpose

`ArticleClient.get_article_details_batch` (#551) imports `pyeuropepmc.mcp._batch`, so the library depends on a module of a front end.

#### Interface

Move `classify`, `clause`, `build_query`, `chunks`, `index_records` and `lookup` to a private module under `features/literature/`, and move `clean_doi` out of `mcp/_openaccess.py` as well, which `_batch.py` uses; the MCP modules import from there.

#### Inputs and outputs

Unchanged.

#### Invariants and error behaviour

The MCP tools keep their schemas (the #517 snapshot).

#### Limits

None.

#### Tests to add

Existing batch tests; a test that imports `features.literature.article` and checks `pyeuropepmc.mcp` is not in `sys.modules`.

#### Acceptance criteria

1. `grep -rn "pyeuropepmc.mcp" src/pyeuropepmc/features` prints nothing.
2. The batch and MCP contract tests pass.

#### Non-goals

Changing the chunk size or the public method.

#### Open questions

Module name (owner decision listed in #551).

### TASK-10: Load the benchmark token through load_env

#### Status

To build, after #539.

Issue: #560

#### Purpose

`benchmark/dataset.py:361` calls `load_dotenv()` directly, which skips the project rules for `.env` files.

#### Interface

Replace the call with `utils.env_loader.load_env()`. The variables stay `HUGGINGFACE_API_KEY` and `HF_TOKEN`.

#### Inputs and outputs

A `.env` file or the environment in; the token passed to `snapshot_download`.

#### Invariants and error behaviour

A variable already set in the environment is not overwritten.

#### Limits

None.

#### Tests to add

A download test with a `.env` in a temporary directory and `snapshot_download` mocked.

#### Acceptance criteria

1. `grep -rn "load_dotenv()" src/pyeuropepmc` shows no call outside `utils/env_loader.py`.
2. Both variables still reach `snapshot_download` from a `.env` file.

#### Non-goals

Changing where `.env` files are searched.

#### Open questions

None.

### TASK-11: Correct the benchmark registry file patterns

#### Status

To build, after #526.

Issue: #561

#### Purpose

`eLife_984` and `biorxiv-10k-test-2000` declare `*.nxml` (`benchmark/dataset.py:92`, `:116`). #526 reports that the upstream repository holds `.xml` files for both, so their downloads match nothing.

#### Interface

Set `filename_glob="*.xml"` for the two datasets; update `tests/benchmark/test_benchmark_cli_and_runner_fixes.py`, which asserts `*.nxml`, and `docs/guides/benchmarking.md`.

#### Inputs and outputs

The registry entry in; the files matched by download and iteration out.

#### Invariants and error behaviour

A directory downloaded earlier stays usable if it matches the new pattern.

#### Limits

The two datasets are 4.5 GB and 5.4 GB, so the check uses a file listing, not a download.

#### Tests to add

The pattern of each registry entry and a download with `snapshot_download` mocked.

#### Acceptance criteria

1. The registry patterns match the file names in a listing of `sciencialab/grobid-evaluation` for all four standard datasets.
2. `pytest tests/benchmark` passes.

#### Non-goals

None.

#### Open questions

The upstream file names were not checked for this specification.

### TASK-12: Name downloaded assets after their fileName parameter

#### Status

To build, after #538.

Issue: #562

#### Purpose

`ImageFetcher._download_single_asset` takes the name from the URL path (`features/fulltext/extensions/image_fetcher.py:463`). For `.../fulltextRepo?...&fileName=x` every asset is saved as `fulltextRepo`.

#### Interface

Use the `fileName` query parameter when present, else the path base name, else `<asset.id>.bin`.

#### Inputs and outputs

An asset URL in; a path inside `download_dir` out.

#### Invariants and error behaviour

The result stays a single file name inside `download_dir` (the #538 rules apply to the decoded parameter).

#### Limits

None.

#### Tests to add

Two assets of one article; a name with encoded path separators; a URL without the parameter.

#### Acceptance criteria

1. Two `fulltextRepo` assets with different `fileName` produce two files.
2. No test case writes outside `download_dir`.

#### Non-goals

Changing which hosts are allowed.

#### Open questions

None.

### TASK-13: Keep demo downloads out of the current directory

#### Status

To build, after merge wave 5 (#534 changes the examples).

Issue: #563

#### Purpose

`examples/04-fulltext-parser/demo.py:21` and `examples/05-ftp-downloader/bulk-xml-demo.py:19` use `Path("downloads")`, so files land wherever the script is started.

#### Interface

Build the path from `Path(__file__).resolve().parent`, as #534 does for other examples.

#### Inputs and outputs

None.

#### Invariants and error behaviour

Running a demo from any directory writes to the same place.

#### Limits

None.

#### Tests to add

Extend the examples path test added by #534.

#### Acceptance criteria

1. Neither script contains `Path("downloads")`.
2. The path test covers both files and passes.

#### Non-goals

Other examples.

#### Open questions

None.

### TASK-14: Write a usable RIS download in the review UI

#### Status

To build, after #541.

Issue: #564

#### Purpose

For RIS output `ClaimWriter` returns `[{"format": "ris", "content": ...}]` (`claims/writer.py:322-324`), and `_bib_to_ris` (`ui/app.py:450-467`) reads entry fields from it, so the download has no records. It also writes one `TY` line for all entries and keeps line breaks in values. Found by reading the code.

#### Interface

`api_download_bibliography` returns the `content` string when the stored list is already converted; `_bib_to_ris` writes `TY` and `ER` per entry and replaces line breaks in values with spaces.

#### Inputs and outputs

UTF-8 RIS text.

#### Invariants and error behaviour

None.

#### Limits

None.

#### Tests to add

Flask test client with a two entry bibliography in both stored forms.

#### Acceptance criteria

1. The download holds two `TY  - ` and two `ER  - ` lines and both titles.
2. No value spans two lines.

#### Non-goals

New fields or a new export format.

#### Open questions

None.

### TASK-15: Key Semantic Scholar batch results by the input identifiers

#### Status

To build.

Issue: #565

#### Purpose

`SemanticScholarClient.enrich_batch` keys results by `s2_paper_id` or DOI (`features/enrich/sources/semantic_scholar.py:353-425`), so a caller cannot match them to DOIs or other ids it passed.

#### Interface

Signature unchanged; `dict[input_identifier, record]`.

#### Inputs and outputs

A list of identifiers in; a dictionary keyed by them out.

#### Invariants and error behaviour

Identifiers without a record are left out; a failed chunk logs a warning as today.

#### Limits

500 identifiers per request (existing).

#### Tests to add

Mixed DOI and Semantic Scholar ids, one unknown id in the middle.

#### Acceptance criteria

1. `set(result) <= set(identifiers)`.
2. Each record belongs to the identifier it is keyed by.

#### Non-goals

None.

#### Open questions

Whether the library returns papers in input order with gaps marked (`return_not_found`); check its documented behaviour before relying on order.

### TASK-16: Keep contact e-mail addresses out of INFO logs

#### Status

To build.

Issue: #566

#### Purpose

`features/enrich/sources/unpaywall.py:78` and `features/common/base.py:164` log the contact address at INFO.

#### Interface

Log that a contact address is set, without its value.

#### Inputs and outputs

A contact address in; log records out.

#### Invariants and error behaviour

Debug records may stay as they are.

#### Limits

None.

#### Tests to add

`caplog` at INFO for the enrichment `UnpaywallClient` and a polite pool client.

#### Acceptance criteria

1. No record at INFO or above contains the address passed to the constructor.

#### Non-goals

Changing what is sent to the services.

#### Open questions

None.

### TASK-17: Apply the Semantic Scholar delay to every result page

#### Status

To build, after #546.

Issue: #567

#### Purpose

`search_paper` fetches pages after the first while the results are iterated, outside the retry wrapper where #546 adds the pacing.

#### Interface

Call `_enforce_rate_limit()` before each further page in `_process_search_results` (`features/enrich/sources/semanticscholar_pro.py`).

#### Inputs and outputs

A query and `limit` in; the same list of papers out.

#### Invariants and error behaviour

At most one request per `rate_limit_delay` (1.1 s default) per client; at most 100 results per page; relevance search stops after 1000 results.

#### Limits

None.

#### Tests to add

A two page fake result with a patched clock.

#### Acceptance criteria

1. The second page request starts at least `rate_limit_delay` after the first.
2. A result that fits one page waits no longer than today.

#### Non-goals

None.

#### Open questions

How the installed `semanticscholar` library exposes the page boundary without using private attributes.

### TASK-18: Report one name per source in matched_sources

#### Status

To build, after #552.

Issue: #568

#### Purpose

The adapter sets `source="semanticscholar"` (`features/literature/adapters.py:327`) while the registry name is `semantic_scholar`; `_annotate_matches` (`features/search/unified_search.py:531-535`) collects both.

#### Interface

`matched_sources` uses registry names. `LiteratureResult.source` keeps its value.

#### Inputs and outputs

Per source results in; `matched_sources` on merged records out.

#### Invariants and error behaviour

Merge priority (`SOURCE_PRIORITY` uses `semanticscholar`) and `semantic_scholar_id` in `models/literature.py` keep working.

#### Limits

None.

#### Tests to add

A record returned by Semantic Scholar only, and by it plus Europe PMC.

#### Acceptance criteria

1. `matched_sources` contains `semantic_scholar` once and never `semanticscholar`.

#### Non-goals

None.

#### Open questions

Whether `source` should also change; that is a visible change to stored data and needs the owner. The e2e test that expects `source` in `matched_sources` must be checked.

### TASK-19: Give parallel PDF steps the worker session and keep the XML source per call

#### Status

To build, after #530.

Issue: #569

#### Purpose

The PDF steps use `requests.get` or a new `requests.Session()` (`features/fulltext/fulltext_client.py:2271`, `:2298`, `:2384`, `:2470`), so the worker session and its User-Agent are not used. `last_xml_source` is one attribute written by all workers (`:1504-1598`).

#### Interface

The PDF helpers request through `self.session` (per thread after #530). `last_xml_source` becomes per thread; `download_stats["xml_sources"]: dict[str, str | None]` maps each PMCID of a parallel XML batch to its source.

#### Inputs and outputs

`download_fulltext_batch_parallel` keeps its parameters and `dict[str, Path | None]` result.

#### Invariants and error behaviour

One request per second per worker (existing `RateLimiter`); timeouts of each step unchanged; a failed step still moves to the next one; `FullTextError` behaviour unchanged.

#### Limits

1 to 8 workers.

#### Tests to add

Two workers with mocked sessions for PDF; two XML downloads that succeed from different sources.

#### Acceptance criteria

1. In a two worker PDF test every request goes through the calling worker's session.
2. Each PMCID in `xml_sources` has the source that produced its file.
3. A single threaded `download_xml_by_pmcid` still sets `last_xml_source`.

#### Non-goals

Making one client safe for any concurrent use.

#### Open questions

Whether the Unpaywall step in `oa_pdf.py` should take the session as a parameter.

### TASK-20: Give VALID001 a message that fits its callers

#### Status

To build, after merge wave 4 (#556 edits the error code reference).

Issue: #570

#### Purpose

The message for `VALID001` says both arguments must be dictionaries (`core/error_codes.py:252`), while the article and annotation clients raise it for any invalid argument.

#### Interface

Replace the text with a general invalid argument message; the field name and value stay in the error context.

#### Inputs and outputs

The error code in; the message text out.

#### Invariants and error behaviour

The code and exception types do not change.

#### Limits

None.

#### Tests to add

The message for an invalid `ArticleClient` argument.

#### Acceptance criteria

1. An invalid argument to `ArticleClient` raises with a message that does not mention dictionaries.
2. `docs/reference/error-codes.md` matches the new text.

#### Non-goals

New error codes.

#### Open questions

None.

### TASK-21: Report a created Zotero item when collection assignment fails

#### Status

To build, after #478.

Issue: #571

#### Purpose

In `ZoteroClient.add_paper` an exception from `addto_collection` reaches the outer handler and the method returns `None` although the item exists (`features/bibliography/zotero.py:271-286`); a retry then creates a duplicate.

#### Interface

Return type unchanged. A collection failure is logged as a warning and the create response is returned.

#### Inputs and outputs

Paper identifier and collection key in; create response or `None` out.

#### Invariants and error behaviour

`None` means no item was created.

#### Limits

None.

#### Tests to add

`create_items` succeeds and `addto_collection` raises.

#### Acceptance criteria

1. The test gets the create response, not `None`.
2. The log names the collection key.

#### Non-goals

None.

#### Open questions

Whether to add a field to the response that marks the failed assignment.

### TASK-22: Remove the outdated Unpaywall limitation from the full-text docs

#### Status

To build, after merge wave 3 (#543 changes the Unpaywall checks).

Issue: #572

#### Purpose

`docs/features/fulltext/README.md:263` says `UnpaywallClient` requests the base URL twice. `unpaywall_client.py` passes only the quoted DOI to `_get`.

#### Interface

Delete that bullet; keep the other known limitations.

#### Inputs and outputs

None.

#### Invariants and error behaviour

The other listed limitations stay until they are checked.

#### Limits

None.

#### Tests to add

None.

#### Acceptance criteria

1. The page no longer says that Unpaywall steps find nothing.

#### Non-goals

None.

#### Open questions

None about the code; a live lookup was not run.

### TASK-41: Keep the specific error when a search request fails

#### Status

To build, after merge wave 4 (#549 changes `search.py`).

Issue: #576

#### Purpose

`BaseAPIClient._get` raises `APIClientError` with a status specific code (`core/base.py:193`). `SearchClient._make_request` does not catch that type, so its last `except` turns it into `SearchError(NET001)` (`features/literature/search.py:171-174`) and `_handle_http_error` is not reached. Found by reading the code.

#### Interface

`_make_request` catches `APIClientError` and raises `SearchError` with the same error code.

#### Inputs and outputs

The exception context carries the endpoint, method and `status_code` when there is one.

#### Invariants and error behaviour

The exception type stays `SearchError`; the original stays as `__cause__`; network failures without a status keep `NET001`; retries are unchanged.

#### Limits

None.

#### Tests to add

Mocked 404, 403, 429, 500 and a connection error.

#### Acceptance criteria

1. A mocked HTTP 404 gives a `SearchError` whose code equals `error_code_for_status(404)`.
2. A connection error still gives `NET001`.
3. The context contains the status code.

#### Non-goals

New error codes; changing the other clients.

#### Open questions

Whether any caller depends on `NET001` for HTTP errors.

### TASK-42: Decide and apply the lifetime of cached search results

#### Status

To build, after merge wave 4 and an owner decision.

Issue: #577

#### Purpose

`CacheConfig.DEFAULT_TTLS` sets 300 s for `CacheDataType.SEARCH` (`cache/cache.py:199`). `SearchClient` calls `set` with a tag and no `data_type` (`features/literature/search.py:317` for `search`, `:418` for `search_post`), so `CacheConfig.ttl`, 86400 s by default, applies, and a caller's `ttl_by_type` entry for search is ignored. The MCP server builds its client with `CacheConfig(enabled=True)` (`mcp/server.py:331-332`), so its search results live 24 hours.

#### Interface

Depends on the decision.

#### Inputs and outputs

Unchanged.

#### Invariants and error behaviour

Cache errors are logged and ignored as today.

#### Limits

A shorter lifetime means more requests to Europe PMC.

#### Tests to add

The lifetime passed to the cache for `search` and `search_post`.

#### Acceptance criteria

1. A test shows the chosen lifetime for both methods.
2. `ttl_by_type` either takes effect for search or is documented as not applying.
3. The MCP server lifetime matches the decision and is stated in its documentation.

#### Non-goals

Changing the lifetimes of other clients.

#### Open questions

(a) pass `data_type=CacheDataType.SEARCH`, giving 300 s; (b) keep 24 h and remove or document the search constant; (c) pass the type but let the MCP server set a longer value.

### TASK-43: Load third-party sources from the entry point group

#### Status

To build, after merge wave 4 (#518 changes the registry).

Issue: #578

#### Purpose

`load_entry_point_sources` (`features/search/registry.py:180`) reads the `pyeuropepmc.sources` group, which the module docstring offers (`registry.py:11`), but nothing calls it.

#### Interface

Call it once, on the first use of `available_sources`, `get_source_spec` or `load_source`.

#### Inputs and outputs

Installed entry points in; registered sources out.

#### Invariants and error behaviour

A failing plugin logs a warning and does not stop the call, as today; importing `pyeuropepmc` loads no plugin; a built-in name is not replaced unless the plugin asks for it.

#### Limits

None.

#### Tests to add

A fake entry point that registers a source; a failing one; a second call.

#### Acceptance criteria

1. A source from a fake entry point appears in `available_sources()` without an explicit load call.
2. Each entry point is loaded once.
3. A failing entry point leaves the built-in sources usable.

#### Non-goals

A plugin configuration switch.

#### Open questions

Whether any user relies on plugins not being loaded.

### TASK-44: Give the full-text index a writer

#### Status

To build, after merge wave 3 (#540 changes the tool) and an owner decision.

Issue: #579

#### Purpose

`fulltext_index_query` searches the index (`mcp/server.py:1076-1098`), but nothing in the package calls `FullTextIndex.add` or `add_many` (`features/fulltext/index.py:253`, `:353`). Without Python code by the user the index is empty.

#### Interface

Depends on the decision.

#### Inputs and outputs

PMCIDs or local JATS files in; `IndexEntry` rows in `~/.pyeuropepmc/fts_index.db` out.

#### Invariants and error behaviour

Adding an article twice does not duplicate it; a failed article is reported and the others are added; an MCP writer keeps the path rule of #540 and is not marked read-only.

#### Limits

The MCP query returns at most 1000 results.

#### Tests to add

Index two fixture articles, then query them through the tool.

#### Acceptance criteria

1. An article added by the chosen path is found by `fulltext_index_query`.
2. `docs/features/fulltext-index.md` and the MCP tool description say how the index is filled.

#### Non-goals

Semantic search.

#### Open questions

(a) an MCP tool that indexes PMCIDs; (b) a CLI command; (c) an option on `FullTextClient` downloads; (d) keep it library only and say so in the tool description.
