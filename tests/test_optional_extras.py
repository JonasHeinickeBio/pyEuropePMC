"""Contract tests for the optional-feature boundaries, one set per extra.

For each extra: the feature's modules import without the extra's packages, using
the feature without them raises an error that names the extra, and one cheap
offline call works when they are installed.

Every snippet runs in a fresh interpreter. A package is made absent by putting
``None`` into ``sys.modules`` before pyeuropepmc is imported, so nothing leaks into
other tests and the absence cases also run where the extra is installed.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import textwrap
from typing import NamedTuple

import pytest

from pyeuropepmc._optional_imports import DEPENDENCY_GROUPS

PAPERS = '[{"id": "1", "title": "A", "pubYear": "2020"}]'
IMPORT_ERROR = "builtins.ImportError"
OPTIONAL_ERROR = "pyeuropepmc._optional_imports.OptionalDependencyError"


class Extra(NamedTuple):
    packages: tuple[str, ...]
    modules: tuple[str, ...]
    success: str


# ``packages`` are the import names behind each extra in pyproject.toml. The ``all``
# extra is the union of the others and has no feature of its own.
EXTRAS = {
    "analytics": Extra(
        ("pandas", "numpy"),
        ("pyeuropepmc.features.analytics.analytics", "pyeuropepmc.utils.export"),
        f"""
        import pyeuropepmc
        assert list(pyeuropepmc.to_dataframe({PAPERS})["id"]) == ["1"]
        """,
    ),
    "visualization": Extra(
        ("matplotlib", "seaborn", "pandas", "numpy"),
        ("pyeuropepmc.features.analytics.visualization",),
        f"""
        import matplotlib
        matplotlib.use("Agg")
        import pyeuropepmc
        assert pyeuropepmc.plot_publication_years({PAPERS}).axes
        """,
    ),
    "export": Extra(
        ("xlsxwriter", "tabulate", "pandas"),
        ("pyeuropepmc.utils.export",),
        f"""
        from pyeuropepmc.utils import to_excel, to_markdown_table
        assert to_excel({PAPERS}).startswith(b"PK")
        assert "title" in to_markdown_table({PAPERS})
        """,
    ),
    "rdf": Extra(
        # The extra is empty since rdflib writes JSON-LD itself.
        ("rdflib_jsonld",),
        ("pyeuropepmc.mappers.rdf_mapper",),
        """
        import json
        from rdflib import Graph, Literal, URIRef
        from pyeuropepmc.mappers.rdf_mapper import RDFMapper

        graph = Graph()
        graph.add((URIRef("urn:a"), URIRef("urn:title"), Literal("A")))
        assert json.loads(RDFMapper().serialize_graph(graph, format="json-ld"))
        """,
    ),
    "ui": Extra(
        ("flask", "tornado"),
        ("pyeuropepmc.ui",),
        """
        import pyeuropepmc
        app = pyeuropepmc.create_app(testing=True)
        assert app.test_client().get("/").status_code == 200
        """,
    ),
    "signing": Extra(
        ("cryptography",),
        ("pyeuropepmc.utils.search_logging",),
        """
        from pathlib import Path
        from pyeuropepmc.utils import generate_private_key, sign_file

        generate_private_key("key.pem")
        Path("results.txt").write_text("results")
        assert Path(sign_file("results.txt", "key.pem")).stat().st_size > 0
        """,
    ),
    "bibliography": Extra(
        ("bibtexparser",),
        ("pyeuropepmc.features.bibliography",),
        """
        from pyeuropepmc.features.bibliography import BibtexManager

        assert len(BibtexManager().parse_string("@article{key, title = {Hello}}")) == 1
        """,
    ),
    "zotero": Extra(
        ("pyzotero",),
        ("pyeuropepmc.features.bibliography",),
        """
        from pyeuropepmc.features.bibliography import ZOTERO_AVAILABLE, ZoteroClient

        assert ZOTERO_AVAILABLE
        ZoteroClient(library_id="1", api_key="test-key")
        """,
    ),
    "agentic": Extra(
        ("jinja2", "langchain", "langchain_core", "langchain_openai", "openai", "langgraph"),
        ("pyeuropepmc.agentic", "pyeuropepmc.agentic.llm_client"),
        """
        from pathlib import Path
        from pyeuropepmc.agentic import LLMClient

        client = LLMClient(api_key="test-key", cache_dir=Path("cache"))
        assert client.enabled and client.llm is not None
        """,
    ),
    "semanticscholar": Extra(
        ("semanticscholar",),
        ("pyeuropepmc.features.enrich.sources.semantic_scholar",),
        """
        from pyeuropepmc.features.search.registry import load_source

        assert load_source("semantic_scholar") is not None
        """,
    ),
    "enrichment": Extra(
        ("semanticscholar",),
        ("pyeuropepmc.features.enrich.enricher",),
        """
        from pyeuropepmc import EnrichmentConfig, PaperEnricher

        with PaperEnricher(EnrichmentConfig()) as enricher:
            assert "semantic_scholar" in enricher.clients
        """,
    ),
    "benchmark": Extra(
        ("huggingface_hub",),
        ("pyeuropepmc.benchmark",),
        """
        from pathlib import Path
        import huggingface_hub
        from pyeuropepmc.benchmark import BenchmarkDataset

        def snapshot_download(local_dir, **kwargs):
            (Path(local_dir) / "article.nxml").write_text("<article/>")
            return local_dir

        huggingface_hub.snapshot_download = snapshot_download
        dataset = BenchmarkDataset("PMC_sample_1943", data_dir="data")
        dataset.download()
        assert dataset.article_count == 1
        """,
    ),
    "standard": Extra(
        tuple(DEPENDENCY_GROUPS["standard"]),
        ("pyeuropepmc.features.analytics", "pyeuropepmc.utils"),
        """
        from pyeuropepmc._optional_imports import FEATURE_TO_GROUP, import_optional

        module = import_optional("IPython", "jupyter", FEATURE_TO_GROUP["jupyter"])
        assert module.__name__ == "IPython"
        """,
    ),
}


def _run(code: str, cwd: Path, absent: tuple[str, ...] = ()) -> str:
    """Run ``code`` in a fresh interpreter with ``absent`` unimportable, return its stdout."""
    prelude = f"import sys\nsys.modules.update(dict.fromkeys({list(absent)!r}))\n"
    result = subprocess.run(
        [sys.executable, "-c", prelude + textwrap.dedent(code)],
        capture_output=True,
        text=True,
        check=False,
        cwd=cwd,
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def test_every_extra_has_a_case() -> None:
    assert set(EXTRAS) == set(DEPENDENCY_GROUPS)


@pytest.mark.parametrize("extra", EXTRAS)
def test_feature_imports_without_the_extra(extra: str, tmp_path: Path) -> None:
    case = EXTRAS[extra]
    imports = "".join(f"import {module}\n" for module in ("pyeuropepmc", *case.modules))
    _run(imports, tmp_path, case.packages)


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="pyeuropepmc.prompts imports jinja2 at module level: bare ModuleNotFoundError",
)
def test_prompts_package_imports_without_the_agentic_extra(tmp_path: Path) -> None:
    _run("import pyeuropepmc.prompts", tmp_path, EXTRAS["agentic"].packages)


def _missing(
    extra: str,
    name: str,
    use: str,
    *,
    error: str = IMPORT_ERROR,
    absent: tuple[str, ...] | None = None,
    not_graceful: str | None = None,
):
    """One use of a feature without its packages, and the error it should raise."""
    marks = []
    if not_graceful:
        marks.append(pytest.mark.xfail(strict=True, raises=AssertionError, reason=not_graceful))
    if absent is None:
        absent = EXTRAS[extra].packages
    return pytest.param(extra, use, error, absent, id=f"{extra}-{name}", marks=marks)


# There is no rdf case: the extra installs nothing.
MISSING = [
    _missing(
        "analytics",
        "export-to_dataframe",
        f"from pyeuropepmc.utils import to_dataframe\nto_dataframe({PAPERS})",
    ),
    _missing(
        "analytics",
        "to_dataframe",
        f"import pyeuropepmc\npyeuropepmc.to_dataframe({PAPERS})",
        not_graceful="analytics.to_dataframe imports pandas directly: no install hint",
    ),
    _missing(
        "visualization",
        "plot",
        f"import pyeuropepmc\npyeuropepmc.plot_publication_years({PAPERS})",
        not_graceful="plot_* imports seaborn and matplotlib directly: no install hint",
    ),
    _missing(
        "export",
        "to_markdown_table",
        f"from pyeuropepmc.utils import to_markdown_table\nto_markdown_table({PAPERS})",
        # pandas stays installed where it is, only the writer is missing.
        absent=("tabulate",),
    ),
    _missing(
        "export",
        "to_excel",
        f"from pyeuropepmc.utils import to_excel\nto_excel({PAPERS})",
        absent=("xlsxwriter",),
        not_graceful="to_excel lets pandas report the missing xlsxwriter: no install hint",
    ),
    _missing(
        "ui",
        "create_app",
        "import pyeuropepmc\npyeuropepmc.create_app()",
        not_graceful="create_app says 'pip install flask', not the ui extra",
    ),
    _missing(
        "signing",
        "generate_private_key",
        "from pyeuropepmc.utils import generate_private_key\ngenerate_private_key('key.pem')",
        not_graceful="generate_private_key names cryptography but not the signing extra",
    ),
    _missing(
        "signing",
        "sign_file",
        "from pyeuropepmc.utils import sign_file\nsign_file('results.txt', 'key.pem')",
        not_graceful="sign_file imports cryptography directly: no install hint",
    ),
    _missing(
        "bibliography",
        "parse_string",
        """
        from pyeuropepmc.features.bibliography import BibtexManager

        BibtexManager().parse_string("@article{key, title = {Hello}}")
        """,
    ),
    _missing(
        "zotero",
        "client",
        "from pyeuropepmc.features.bibliography import ZoteroClient\nZoteroClient()",
    ),
    _missing(
        "agentic",
        "llm_client",
        "from pyeuropepmc.agentic import LLMClient\nLLMClient().generate('hello')",
        not_graceful="LLMClient only logs a warning and generate() returns None",
    ),
    _missing(
        "agentic",
        "supervisor_workflow",
        """
        from pyeuropepmc.agentic.langgraph.graph import SupervisorClaimWorkflow

        SupervisorClaimWorkflow(None, None, None, None)
        """,
        not_graceful="SupervisorClaimWorkflow says 'pip install langgraph', not the agentic extra",
    ),
    _missing(
        "semanticscholar",
        "load_source",
        """
        from pyeuropepmc.features.search.registry import load_source

        load_source("semantic_scholar")
        """,
        error=OPTIONAL_ERROR,
    ),
    _missing(
        "semanticscholar",
        "client",
        "import pyeuropepmc\npyeuropepmc.SemanticScholarClient()",
        not_graceful="SemanticScholarClient() imports semanticscholar directly: no install hint",
    ),
    _missing(
        "benchmark",
        "download",
        """
        from pyeuropepmc.benchmark import BenchmarkDataset, dataset

        dataset._try_http_download = lambda *args: False
        BenchmarkDataset("PMC_sample_1943", data_dir="data").download()
        """,
        error="builtins.ConnectionError",
        # datasets is the downloader's fallback when huggingface_hub is missing.
        absent=("huggingface_hub", "datasets"),
    ),
    _missing(
        "standard",
        "import_optional",
        """
        from pyeuropepmc._optional_imports import FEATURE_TO_GROUP, import_optional

        import_optional("IPython", "jupyter", FEATURE_TO_GROUP["jupyter"])
        """,
        error=OPTIONAL_ERROR,
    ),
]


@pytest.mark.parametrize(("extra", "use", "error", "absent"), MISSING)
def test_missing_dependency_error_names_the_extra(
    extra: str, use: str, error: str, absent: tuple[str, ...], tmp_path: Path
) -> None:
    code = "\n".join(
        [
            "import json",
            "try:",
            textwrap.indent(textwrap.dedent(use), "    "),
            "except Exception as exc:",
            "    kind = type(exc)",
            "    print(json.dumps([f'{kind.__module__}.{kind.__qualname__}', str(exc)]))",
            "else:",
            "    print(json.dumps([None, 'no error raised']))",
        ]
    )

    raised, message = json.loads(_run(code, tmp_path, absent).splitlines()[-1])

    assert raised == error, message
    # The benchmark hint quotes the requirement.
    assert f"pip install pyeuropepmc[{extra}]" in message.replace('"', "")


def test_enricher_skips_semantic_scholar_without_the_extra(tmp_path: Path) -> None:
    _run(
        """
        from pyeuropepmc import EnrichmentConfig, PaperEnricher

        with PaperEnricher(EnrichmentConfig()) as enricher:
            assert "semantic_scholar" not in enricher.clients
            assert "crossref" in enricher.clients
        """,
        tmp_path,
        EXTRAS["enrichment"].packages,
    )


@pytest.mark.parametrize("extra", EXTRAS)
def test_feature_works_with_the_extra(extra: str, tmp_path: Path) -> None:
    case = EXTRAS[extra]
    # rdf installs nothing, so its case always runs.
    needed = () if extra == "rdf" else case.packages
    missing = [package for package in needed if importlib.util.find_spec(package) is None]
    if missing:
        pytest.skip(f"the {extra} extra is not installed: {', '.join(missing)}")
    _run(case.success, tmp_path)
