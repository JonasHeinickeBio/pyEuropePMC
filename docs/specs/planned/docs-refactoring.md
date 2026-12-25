# Documentation and refactoring

Target specification, to build. The task table is in
[ARCHITECTURE.md, section 5](../../ARCHITECTURE.md#5-the-plan).

### TASK-32: Check documentation links and fix the broken ones

#### Status

To build, after merge wave 5.

Issue: #117

#### Purpose

First slice of #117, which asks among other things to remove broken links. #554 reports two in `docs/development/documentation.md`.

#### Interface

A test in `tests/scripts/` that runs with the default suite.

#### Inputs and outputs

All `*.md` files under `docs/` and `README.md`; the failure message lists file, line and target.

#### Invariants and error behaviour

Offline; relative targets must exist; anchors are checked against headings and explicit `id` attributes; external URLs are not fetched; links inside code blocks are ignored.

#### Limits

Standard library only.

#### Tests to add

`tests/scripts/test_docs_links.py`, with a temporary broken link as a negative case.

#### Acceptance criteria

1. The test fails when a link target is removed.
2. It passes on `main` after the broken links are fixed.
3. Every page in `docs/SUMMARY.md` exists.

#### Non-goals

Theme, sidebar or a change of site generator.

#### Open questions

The site is built by the Pages Jekyll action without a configuration file; adding a layout or moving to another generator is an owner decision.
