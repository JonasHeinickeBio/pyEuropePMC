# Library API

Target specifications, all to build. The task table is in
[ARCHITECTURE.md, section 5](../../ARCHITECTURE.md#5-the-plan). Paths are relative to `src/pyeuropepmc/`.
Names of new classes and methods are proposals.

### TASK-33: Add Crossref as a UnifiedSearch source

#### Status

To build, after #522 (issue #449).

Issue: #449

#### Purpose

Crossref is used for enrichment only; `query_translation.py` already treats `crossref` as a free-text target.

#### Interface

`CrossRefLiteratureClient(BaseLiteratureClient)` in `features/search/sources/crossref.py` with `search(query, limit=25, sort=None, **kwargs)` and `get_paper(identifier)`; a `SourceSpec("crossref", ...)` with `credential_kwargs=("email",)`.

#### Inputs and outputs

Free text in; `list[LiteratureResult]` out with `source="crossref"`, lower-case DOI, title, authors, year, journal, abstract when present, citation count when present.

#### Invariants and error behaviour

Requests go through `BaseLiteratureClient` (1.0 s delay, 15 s timeout, 3 attempts, 429 backoff, 404 gives `None`); inside `UnifiedSearch` a failure is reported per source and does not fail the call; merge priority 90 already exists.

#### Limits

The page size limit of the Crossref API (open question).

#### Tests to add

Normalisation, pagination, empty result, HTTP error, malformed payload, registration, deduplication against a Europe PMC record.

#### Acceptance criteria

1. `UnifiedSearch(sources=["crossref"]).search("x")` returns normalised records in a mocked test.
2. An e-mail given by the caller or `CROSSREF_EMAIL` reaches the request.
3. The same DOI from two sources merges into one record.
4. `docs/features/multi-source-search.md` lists the source.

#### Non-goals

Adding Crossref to the default sources.

#### Open questions

Parameter names for author, title and date filters, pagination style and limits, to be checked against the Crossref documentation; whether to reuse `CrossRefClient.search()` from #522 or only its parsing.

### TASK-34: Add MetadataClient with get_fields

#### Status

To build (first slice of #14).

Issue: #14

#### Purpose

Typed access to the Europe PMC field list; today `get_available_fields()` returns names only.

#### Interface

`MetadataClient(BaseAPIClient).get_fields() -> list[FieldInfo]` in `features/literature/metadata.py`, exported lazily.

#### Inputs and outputs

`GET fields?format=json`; one `FieldInfo` per entry of `searchTermList.searchTerms`.

#### Invariants and error behaviour

Client defaults (15 s timeout, 1.0 s delay, up to 5 tries); `APIClientError` on HTTP failure; `ParsingError` on an unexpected body.

#### Limits

None.

#### Tests to add

Recorded response, empty list, malformed body.

#### Acceptance criteria

1. The field names equal those of `get_available_fields()` for the same response.
2. An API page exists and is linked from `docs/SUMMARY.md`.

#### Non-goals

`get_profile` and `get_metrics`.

#### Open questions

Which keys each entry has; whether the profile and metrics endpoints named in #14 exist.

### TASK-35: Add to_dict and to_json to FullTextXMLParser

#### Status

To build (first slice of #16).

Issue: #16

#### Purpose

The parser writes plain text and Markdown; a structured export needs several calls.

#### Interface

`to_dict() -> dict[str, Any]` and `to_json(indent: int | None = None) -> str`.

#### Inputs and outputs

Keys `metadata`, `authors`, `sections`, `tables`, `figures`, `references`, holding what `extract_metadata`, `extract_authors_detailed`, `get_full_text_sections_structured`, `extract_tables`, `extract_figures` and `extract_references` return.

#### Invariants and error behaviour

Values are JSON types; a missing part is an empty list or dict; calling before a document is parsed raises what the extract methods raise; existing methods do not change.

#### Limits

None.

#### Tests to add

Round trip on a fixture article; an article without tables and references.

#### Acceptance criteria

1. `json.loads(parser.to_json()) == parser.to_dict()`.
2. All six keys are present for both fixtures.

#### Non-goals

XML and CSV output, BioC (already in the normalizer).

#### Open questions

Whether the key set should be versioned; whether #16 is done after this.

### TASK-36: Add AsyncSearchClient with search

#### Status

To build, after TASK-29 (first slice of #8).

Issue: #8

#### Purpose

Let asyncio programs search without blocking the event loop.

#### Interface

`AsyncSearchClient(rate_limit_delay=1.0, cache_config=None)` with `async search(query, **kwargs)`, `async close()` and `async with`, in `features/literature/`.

#### Inputs and outputs

The same parameters and `dict | str` result as `SearchClient.search`.

#### Invariants and error behaviour

Same `SearchError` codes; the Europe PMC pacing and retry rules apply to all calls of one client, including concurrent ones; cancellation does not leave the client unusable.

#### Limits

A configurable concurrency limit, default 1.

#### Tests to add

Result equality with the sync client on a mocked response; concurrent calls respect the limit; event loop stays responsive.

#### Acceptance criteria

1. `await client.search(q)` returns what `SearchClient.search(q)` returns for the same mocked response.
2. Ten gathered calls never exceed the concurrency limit.

#### Non-goals

Async parsing, pagination and full text.

#### Open questions

#8 names `aiohttp`, which is a new dependency and an owner decision; running the sync client in worker threads needs none.

### TASK-37: Write batch XML downloads to object storage

#### Status

To build, after TASK-29 and an owner decision (first slice of #419).

Issue: #419

#### Purpose

Avoid downloading to local disk and copying to a bucket afterwards.

#### Interface

`output_dir` of `download_fulltext_batch` and `download_fulltext_batch_parallel` also accepts a URI such as `s3://bucket/prefix/` when `format_type="xml"`; a new optional extra provides `fsspec`.

#### Inputs and outputs

PMCIDs in; a mapping of PMCID to the written location or `None`. Local paths keep returning `Path`.

#### Invariants and error behaviour

A missing extra raises `OptionalDependencyError` with the install command before any request; an object appears only when complete; storage credentials come from the backend's own configuration and are not logged.

#### Limits

XML only.

#### Tests to add

`memory://` target, partial failure, missing extra.

#### Acceptance criteria

1. A batch writes all files to `memory://` in a test.
2. Without the extra the call fails with the install command and makes no request.
3. Local path behaviour is unchanged.

#### Non-goals

PDF and HTML, reading from a bucket, `parse_xml_directory`.

#### Open questions

The return type for URIs; which backends the extra pulls in.

### TASK-38: Export records to Parquet

#### Status

To build, after an owner decision on the extra (issue #304).

Issue: #304

#### Purpose

A columnar format for large result sets.

#### Interface

`to_parquet(records: list[dict[str, Any]], path: str | Path) -> int` in `utils/export.py`; extra `parquet = ["pyarrow"]`.

#### Inputs and outputs

Search result dictionaries in; one file, returning the number of rows.

#### Invariants and error behaviour

Nested values are kept as nested columns; keys missing in some records become nulls; a missing extra raises `OptionalDependencyError` with the install command; no partial file on failure.

#### Limits

Records are held in memory.

#### Tests to add

Nested round trip, mixed keys, conflicting types in one column, empty input, missing extra.

#### Acceptance criteria

1. Reading the file back gives the same records.
2. The missing-extra message names `pip install "pyeuropepmc[parquet]"`.
3. `requirements.txt` and the lock file are regenerated.

#### Non-goals

Streaming writes; combining with `export_stream` from #549.

#### Open questions

How to store a column with conflicting types; empty input behaviour.

### TASK-39: Download JATS XML in bulk for open access articles

#### Status

To build, after a live check (issue #442).

Issue: #442

#### Purpose

`download_xml_by_pmcid_bulk` fetches one article from the archives under `ftp.ebi.ac.uk/pub/databases/pmc/oa/` (`PMC{first}_PMC{last}.xml.gz`); there is no collection run that downloads each archive once, resumes and reports.

#### Interface

`FullTextClient.download_xml_collection(pmcids, output_dir, resume=True) -> BulkXMLReport`.

#### Inputs and outputs

PMCIDs in; one XML file per article; the report lists succeeded, skipped and failed ids with a reason.

#### Invariants and error behaviour

Each archive is downloaded once per run; files are written atomically; a second run with `resume=True` skips finished files; a corrupt archive fails only its articles; requests follow the FTP client pacing.

#### Limits

Archive sizes are unknown here; extraction must stream.

#### Tests to add

Two articles in one small archive, missing id, truncated archive, rerun.

#### Acceptance criteria

1. A rerun after interruption downloads only unfinished archives.
2. Every input id appears exactly once in the report.

#### Non-goals

Non open access articles, supplementary files, selecting a collection by query.

#### Open questions

The current archive naming and sizes; whether byte range resume is supported.
