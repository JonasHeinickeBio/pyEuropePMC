"""Relationships are mapped once, with the caller's extraction_info."""

from unittest.mock import patch

import pytest
from rdflib import Graph, Literal, Namespace

from pyeuropepmc.mappers import RDFMapper
from pyeuropepmc.models import AuthorEntity, PaperEntity

PROV = Namespace("http://www.w3.org/ns/prov#")


@pytest.fixture
def paper():
    return PaperEntity(title="Paper", authors=[AuthorEntity(full_name="Ada Lovelace")])


def test_related_entity_gets_the_callers_extraction_info(paper):
    g = Graph()
    paper.to_rdf(g, mapper=RDFMapper(enable_named_graphs=False), extraction_info={"method": "m1"})

    methods = list(g.objects(None, PROV.wasGeneratedBy))
    assert methods == [Literal("m1"), Literal("m1")]


def test_related_entity_is_serialized_once(paper):
    with patch.object(AuthorEntity, "to_rdf", autospec=True) as to_rdf:
        paper.to_rdf(Graph(), mapper=RDFMapper())

    assert to_rdf.call_count == 1


def test_subclass_keeps_the_parent_relationships():
    class Preprint(PaperEntity):
        pass

    g = Graph()
    mapper = RDFMapper(enable_named_graphs=False)
    Preprint(title="P", authors=[AuthorEntity(full_name="Ada Lovelace")]).to_rdf(g, mapper=mapper)

    assert list(g.subjects(PROV.wasGeneratedBy, None))
    assert len(set(g.subjects(PROV.wasGeneratedBy, None))) == 2
