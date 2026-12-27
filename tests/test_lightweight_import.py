"""Guard rails for a lightweight ``import pyeuropepmc``.

The top-level package must not pull in heavy / optional third-party
dependencies at import time.  Everything beyond the light core (requests,
cache, exceptions) is loaded lazily via :mod:`pyeuropepmc._lazy` on first
attribute access.
"""

from __future__ import annotations

import subprocess
import sys
import textwrap

# Optional dependencies that must NOT be imported just by ``import pyeuropepmc``.
_FORBIDDEN_ON_BARE_IMPORT = [
    "pandas",
    "numpy",
    "matplotlib",
    "seaborn",
    "langchain",
    "langchain_core",
    "langchain_openai",
    "openai",
    "langgraph",
    "flask",
    "semanticscholar",
    "sentence_transformers",
    "pyzotero",
    "bibtexparser",
]


def test_bare_import_does_not_load_heavy_dependencies() -> None:
    """A fresh interpreter importing only pyeuropepmc keeps sys.modules clean."""
    code = textwrap.dedent(
        f"""
        import sys
        import pyeuropepmc  # noqa: F401
        forbidden = {_FORBIDDEN_ON_BARE_IMPORT!r}
        leaked = sorted(m for m in forbidden if m in sys.modules)
        if leaked:
            raise SystemExit("import pyeuropepmc leaked: " + ", ".join(leaked))
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_public_attributes_still_resolve() -> None:
    """Lazy attribute access returns the same objects as a direct import."""
    import pyeuropepmc
    from pyeuropepmc.features.enrich.sources.orcid import OrcidClient
    from pyeuropepmc.features.literature.search import SearchClient
    from pyeuropepmc.features.literature.search_parser import EuropePMCParser

    assert pyeuropepmc.SearchClient is SearchClient
    assert pyeuropepmc.Client is SearchClient
    assert pyeuropepmc.Parser is EuropePMCParser
    assert pyeuropepmc.OrcidClient is OrcidClient
    assert "OrcidClient" in pyeuropepmc.__all__
    # names present in dir() for tab-completion / introspection
    assert "UnifiedSearch" in dir(pyeuropepmc)
    assert "SmartCitationAnalysis" in dir(pyeuropepmc)


def test_zotero_client_is_exported_lazily() -> None:
    import pyeuropepmc
    from pyeuropepmc.features.bibliography.zotero import ZoteroClient

    assert pyeuropepmc.ZoteroClient is ZoteroClient
    assert "ZoteroClient" in pyeuropepmc.__all__


def test_zotero_client_imports_without_pyzotero() -> None:
    """Without the extra the name imports and construction says what to install."""
    code = textwrap.dedent(
        """
        import sys
        sys.modules["pyzotero"] = None  # makes "import pyzotero" raise ImportError
        from pyeuropepmc import ZoteroClient
        try:
            ZoteroClient(library_id="1", api_key="k")
        except ImportError as exc:
            assert "pyeuropepmc[zotero]" in str(exc), exc
        else:
            raise SystemExit("expected ImportError")
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_unknown_attribute_raises_attribute_error() -> None:
    import pyeuropepmc

    try:
        pyeuropepmc.DefinitelyNotAThing  # noqa: B018
    except AttributeError:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected AttributeError for unknown attribute")
