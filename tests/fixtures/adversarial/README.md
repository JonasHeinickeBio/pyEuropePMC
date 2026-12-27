# Adversarial fixtures

Small hand-written inputs for security-sensitive and structurally unusual cases.
Tests in `tests/features/fulltext/unit/test_adversarial_fixtures.py` and
`tests/builders/test_incomplete_payloads.py` read them.

To add a fixture:

1. Put one `.xml` file here that shows one problem. Keep it to a few KB. Build
   large or deeply nested input in the test instead of committing it.
2. Add it to the expectation table in `test_adversarial_fixtures.py` (`PARSED`
   or `REJECTED`). A test fails while a file in this directory is not listed.
3. State the exact outcome: the values that must survive, or the `ErrorCodes`
   member and the type of the cause.
4. Never point an entity or DTD at a real host or file. Use `127.0.0.1:9` or a
   file the test writes.
5. Check that the file is not stored through Git LFS:
   `git check-attr filter tests/fixtures/adversarial/<file>` prints `unspecified`.
