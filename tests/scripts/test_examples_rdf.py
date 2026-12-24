"""The search-results-to-RDF example runs offline."""

import importlib.util
from pathlib import Path

from rdflib import Graph

SCRIPT = Path(__file__).resolve().parents[2] / "examples" / "scripts" / "enhanced_rdf_example.py"


def test_enhanced_rdf_example_writes_both_papers(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("enhanced_rdf_example", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.chdir(tmp_path)

    module.main()

    graph = Graph().parse(tmp_path / "enhanced_rdf_output.ttl", format="turtle")
    titles = {str(value) for value in graph.objects()}
    assert {"Advances in Cancer Immunotherapy", "Novel Therapeutic Approaches"} <= titles
