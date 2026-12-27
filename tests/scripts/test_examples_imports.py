"""Every example script compiles and imports only names that pyeuropepmc has.

The scripts are parsed, not run: several of them call live services when executed.
"""

import ast
import importlib
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def _pyeuropepmc_imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0:
            yield from ((node.module, alias.name) for alias in node.names)
        elif isinstance(node, ast.Import):
            yield from ((alias.name, None) for alias in node.names)


@pytest.mark.parametrize(
    "script",
    sorted(EXAMPLES.rglob("*.py")),
    ids=lambda path: path.relative_to(EXAMPLES).as_posix(),
)
def test_example_imports_resolve(script):
    source = script.read_text(encoding="utf-8")
    compile(source, str(script), "exec")

    for module_name, name in _pyeuropepmc_imports(ast.parse(source)):
        if module_name.split(".")[0] != "pyeuropepmc":
            continue
        try:
            module = importlib.import_module(module_name)
            if name and name != "*" and not hasattr(module, name):
                importlib.import_module(f"{module_name}.{name}")
        except ModuleNotFoundError as error:
            if error.name and error.name.split(".")[0] != "pyeuropepmc":
                pytest.skip(f"optional dependency {error.name} is not installed")
            raise
