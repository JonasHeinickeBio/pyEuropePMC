# Testing and code quality

Target specifications, all to build. The task table is in
[ARCHITECTURE.md, section 5](../../ARCHITECTURE.md#5-the-plan). Paths are relative to the repository root.

### TASK-09: Live tests for behaviour checked only offline

#### Status

To build, after merge wave 4.

Issue: #559

#### Purpose

Several drafts were verified against mocks or recorded responses.

#### Interface

Tests marked `functional` next to each feature.

#### Inputs and outputs

- #550 `get_annotations_batch`: 8 identifiers in one request, and record shapes for `PMC` and `PPR` ids.
- #551 `get_article_details_batch`: its request shape with a chunk of 50 identifiers (`mcp/_batch.py` notes that a 120 identifier query was checked live).
- #556 supplementary files: the ZIP response, 403, 404 and redirects.
- #557 `IdentifierResolver`: one DOI, PMID, PMCID and arXiv id.
- #546 ECitMatch: one citation with a known PMID.

#### Invariants and error behaviour

Europe PMC calls use the client defaults (15 s timeout, 1.0 s delay, up to 5 tries). Tests assert response shape, not counts.

#### Limits

Few requests per run; each test within the 120 s test timeout.

#### Tests to add

None.

#### Acceptance criteria

1. `pytest -m functional --run-integration` collects the new tests.
2. The default run does not collect or execute them.
3. The owner's run is recorded with pass or fail per item; a failed assumption becomes an issue.

#### Non-goals

Load testing.

#### Open questions

Each item above is an unverified API fact.

### TASK-28: Find and fix what still fails in the functional suite

#### Status

To build, after merge wave 2.

Issue: #399

#### Purpose

#399 reports `test_e2e_search_and_download_10_xml` in `tests/features/fulltext/functional/test_fulltext_functional.py` exceeding the 120 s timeout while reading a chunked XML response.

#### Interface

None decided. Candidates are a read deadline for XML downloads, a longer timeout for this test, or quarantine with a note.

#### Inputs and outputs

The latest scheduled runs and one local run of the test.

#### Invariants and error behaviour

A download that gives up raises `FullTextError`; per-read timeouts do not bound total time, so a deadline must be stated if added.

#### Limits

None.

#### Tests to add

An offline test with a slow chunked response if the client changes.

#### Acceptance criteria

1. #399 states whether the cause is upstream or in the client, with the run it is based on.
2. The scheduled functional run is green, or the test is excluded with a reference to #399.

#### Non-goals

Other functional tests that pass.

#### Open questions

The current failure mode; it needs live access.

### TASK-29: Characterize then decompose the search and parallel download paths

#### Status

To build, after merge wave 4 and TASK-19.

Issue: #302

#### Purpose

`SearchClient.search()` and `FullTextClient.download_fulltext_batch_parallel()` carry `noqa: C901`.

#### Interface

Public signatures unchanged. Private helpers with type annotations for request construction, response handling, error classification, worker lifecycle and result aggregation.

#### Inputs and outputs

Unchanged, including `download_stats` keys.

#### Invariants and error behaviour

`SearchError` codes, cache behaviour, `skip_errors`, one request per second per worker, and the order and content of results stay as recorded by the tests.

#### Limits

1 to 8 workers.

#### Tests to add

Malformed responses, partial batch failures, interruption, result ordering, cache read and write errors.

#### Acceptance criteria

1. The characterization tests are committed before the refactor and pass on both sides.
2. `ruff check` passes with both `noqa: C901` comments removed.
3. `mypy src/` passes.

#### Non-goals

Behaviour changes, including the `NET001` error mapping, which is TASK-41; whichever lands second updates the characterization tests.

#### Open questions

Whether to lower the limit below the configured 15.
