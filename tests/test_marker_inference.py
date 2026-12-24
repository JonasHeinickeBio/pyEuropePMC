"""Path-based marker inference in tests/conftest.py."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

_spec = importlib.util.spec_from_file_location(
    "_suite_conftest", Path(__file__).parent / "conftest.py"
)
assert _spec is not None and _spec.loader is not None
_suite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_suite)


@pytest.mark.parametrize(
    ("relative_path", "expected"),
    [
        ("search/functional/test_search.py", {"functional"}),
        ("integration/test_sources.py", {"integration"}),
        ("cache/interactive_cache_test.py", {"functional"}),
        ("ui/gui/test_app.py", {"gui"}),
        ("benchmark_parser.py", {"benchmark", "slow"}),
        ("search/unit/test_search.py", set()),
    ],
)
def test_markers_are_inferred_from_item_path(relative_path, expected):
    # No ``fspath``: pytest only provides it through its legacypath plugin.
    item = SimpleNamespace(path=Path("/repo/tests") / relative_path, fixturenames=())

    assert _suite._infer_markers(item) == expected
