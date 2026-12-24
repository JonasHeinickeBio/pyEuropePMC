"""Institution URIs built from author affiliations."""

from unittest.mock import patch

from rdflib import Graph, Literal, Namespace, URIRef

from pyeuropepmc.mappers.semantic_enrichment import build_institutional_hierarchies


def test_institution_uri_is_the_same_in_every_process() -> None:
    """The URI depends on the name only, not on Python's per-process hash seed."""
    ex = Namespace("http://example.org/ex/")
    graphs = {"authors": Graph(), "institutions": Graph()}
    graphs["authors"].add(
        (URIRef("http://example.org/author/1"), ex.affiliation, Literal("University A"))
    )

    class Dataset:
        def graph(self, name: str) -> Graph:
            return graphs[name]

    config = {"_@prefix": {"ex": str(ex)}}
    with patch("pyeuropepmc.mappers.semantic_enrichment.load_rdf_config", return_value=config):
        build_institutional_hierarchies(Dataset(), {name: name for name in graphs})

    # first 16 hex digits of sha256("University A")
    subjects = list(graphs["institutions"].subjects(ex["name"], Literal("University A")))
    assert subjects == [ex["institution/f9fd8d5578514330"]]
