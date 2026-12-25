# Audit remainder and MCP idle timeout

Target specifications, all to build. The task table is in
[ARCHITECTURE.md, section 5](../../ARCHITECTURE.md#5-the-plan). Paths are relative to `src/pyeuropepmc/`
unless they start with `.github/`.

### TASK-24: Pin the release and analysis tools by hash

#### Status

To build, after #545 and an owner decision.

Issue: #573

#### Purpose

#545 pins `twine` and `readme_renderer` by version only, and the CodeScene CLI installer is not pinned.

#### Interface

A hashed requirements file for the release tools, installed with `--require-hashes` in `.github/workflows/release.yml`.

#### Inputs and outputs

A requirements file with hashes in; installed tools out.

#### Invariants and error behaviour

A hash mismatch fails the job before anything is built or published.

#### Limits

None.

#### Tests to add

The `testpypi` dispatch of `release.yml`; `zizmor`.

#### Acceptance criteria

1. The release tool install step uses `--require-hashes` and passes.
2. The CodeScene installer in `analyze_repo.yml` and `cdci.yml` is verified against a checksum, or a comment states why it cannot be.

#### Non-goals

Hashing development dependencies, which the lock file covers.

#### Open questions

#545 reports that the vendor publishes no checksum.

### TASK-25: Consolidate the two UnpaywallClient classes

#### Status

To build, after #547 and an owner decision.

Issue: #574

#### Purpose

`features/enrich/sources/unpaywall.py` (`enrich()`, `ValueError`, 1.0 s delay) and `unpaywall_client.py` (`lookup_by_doi()`, `UnpaywallError`, 0.6 s delay) query the same API.

#### Interface

Options from #547: the enrichment client delegates lookups to the other; one class with both methods and an alias; or one is renamed with a deprecation period. Undecided.

#### Inputs and outputs

A DOI and contact e-mail in; the Unpaywall record or `None` out. Both current method results keep their shape.

#### Invariants and error behaviour

404 gives `None`; other failures keep the exception type each entry point raises today unless the owner accepts a change; DOIs stay quoted.

#### Limits

One delay value, to be chosen between 0.6 s and 1.0 s.

#### Tests to add

Both import paths, 404, network error, non-JSON body, closed client.

#### Acceptance criteria

1. Only one place in `src/` builds the Unpaywall request.
2. `from pyeuropepmc.features.enrich import UnpaywallClient` and the path used by `FullTextClient` still work.
3. Existing Unpaywall tests pass unchanged, or each change is named in the changelog.

#### Non-goals

New Unpaywall endpoints.

#### Open questions

Which class survives.

### TASK-27: Add an idle timeout to the MCP server

#### Status

To build, after #535.

Issue: #575

#### Purpose

A server whose client has gone away or stays idle keeps its memory.

#### Interface

`--idle-timeout SECONDS` and `PYEUROPEPMC_MCP_IDLE_TIMEOUT`, default `0` (off), read like the other `PYEUROPEPMC_MCP_*` settings.

#### Inputs and outputs

A timeout value in; process exit out.

#### Invariants and error behaviour

The timer restarts on each request and does not run while a tool call is in progress; exit status 0; a negative or non-numeric value is rejected by the argument parser.

#### Limits

None.

#### Tests to add

A stdio server with a short timeout; a call longer than the timeout.

#### Acceptance criteria

1. An idle server with timeout 1 exits with status 0.
2. A running call is completed first.
3. Without the option the server does not exit on its own.

#### Non-goals

Restarting; freeing memory without exiting.

#### Open questions

#535 reports that the stdio reader blocks in a thread, so a clean exit on idle is not a small change; how to stop that thread is open. Also whether clients start a stdio server again after it exits, and whether the option should apply to HTTP transports.
