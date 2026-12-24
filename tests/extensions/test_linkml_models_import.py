"""Import check for the generated LinkML models, kept apart from their tests."""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version

import pytest

pytest.importorskip("linkml_runtime")


@pytest.mark.xfail(
    tuple(int(n) for n in version("linkml-runtime").split(".")[:2]) >= (1, 12),
    strict=True,
    raises=AttributeError,
    reason="linkml-runtime 1.12 turns enum values into class attributes, so the "
    "ContentBlockType value 'code' hides EnumDefinitionImpl.code",
)
def test_models_module_imports():
    import_module("pyeuropepmc.features.fulltext.extensions.linkml_models")
