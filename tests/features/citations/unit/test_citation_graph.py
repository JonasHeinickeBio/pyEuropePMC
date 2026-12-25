"""Tests for CitationWalker.walk_graph() and the CitationGraph exports."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock, patch
from xml.etree import ElementTree as ET

import pytest
import requests

pytest.importorskip("semanticscholar")

from pyeuropepmc.features.citations import CitationGraph, CitationWalker

NS = {"g": "http://graphml.graphdrawing.org/xmlns"}


def _paper(paper_id: str, title: str | None = None, citations: int = 5, **ids: str) -> dict:
    return {
        "paperId": paper_id,
        "externalIds": ids,
        "title": title or f"Paper {paper_id}",
        "year": 2021,
        "citationCount": citations,
    }


def _api(citations: dict[str, list] | None = None, references: dict[str, list] | None = None):
    """Fake ``requests.get``; a value of None for a paper makes its request fail."""
    pages = {"citations": citations or {}, "references": references or {}}

    def get(url: str, **_: Any) -> MagicMock:
        paper_id, direction = url.split("/")[-2:]
        papers = pages[direction].get(paper_id, [])
        if papers is None:
            raise requests.ConnectionError("boom")
        key = {"citations": "citingPaper", "references": "citedPaper"}[direction]
        response = MagicMock()
        response.json.return_value = {"data": [{key: paper} for paper in papers]}
        return response

    return get


def _walker(**kwargs: Any) -> CitationWalker:
    walker = CitationWalker(rate_limit_delay=0, **kwargs)
    walker._s2_client = MagicMock()
    walker._s2_client.enrich.return_value = {
        "s2_paper_id": "seed",
        "title": "Seed paper",
        "external_ids": {"DOI": "10.1000/SEED"},
        "year": 2020,
        "citation_count": 9,
    }
    return walker


def _walk(get: Any, walker: CitationWalker | None = None, **kwargs: Any) -> CitationGraph:
    with patch("requests.get", side_effect=get):
        return (walker or _walker()).walk_graph("10.1000/seed", **kwargs)


def _edges(graph: CitationGraph) -> list[tuple[str, str, str, int]]:
    return [(e.source, e.target, e.direction, e.depth) for e in graph.edges]


def test_edges_point_from_citing_to_cited_paper():
    graph = _walk(
        _api(citations={"seed": [_paper("c1")]}, references={"seed": [_paper("r1")]}),
        strategy="both",
        max_depth=0,
    )

    assert _edges(graph) == [("c1", "seed", "forward", 1), ("seed", "r1", "backward", 1)]
    assert {n.id: n.depth for n in graph.nodes} == {"seed": 0, "c1": 1, "r1": 1}
    seed = graph.nodes[0]
    assert (seed.doi, seed.year, seed.citation_count) == ("10.1000/seed", 2020, 9)
    assert graph.failures == []
    assert not graph.truncated


def test_cycle_is_kept_as_edges_and_ends_the_walk():
    get = MagicMock(
        side_effect=_api(
            citations={"seed": [_paper("a")], "a": [_paper("b")], "b": [_paper("seed")]}
        )
    )

    graph = _walk(get, max_depth=10)

    assert _edges(graph) == [
        ("a", "seed", "forward", 1),
        ("b", "a", "forward", 2),
        ("seed", "b", "forward", 3),
    ]
    assert {n.id: n.depth for n in graph.nodes} == {"seed": 0, "a": 1, "b": 2}
    assert get.call_count == 3


def test_depth_is_the_shortest_distance():
    graph = _walk(
        _api(citations={"seed": [_paper("a"), _paper("b")], "a": [_paper("b")]}), max_depth=1
    )

    assert {n.id: n.depth for n in graph.nodes} == {"seed": 0, "a": 1, "b": 1}
    assert ("b", "a", "forward", 2) in _edges(graph)


def test_duplicate_identifiers_become_one_node():
    records = [
        _paper("a", DOI="10.1000/x"),
        _paper("a2", DOI="10.1000/X"),
        _paper("a", DOI="10.1000/x"),
        _paper("self", DOI="10.1000/seed"),
        _paper("p1", DOI="10.1000/chapter", PubMed="1"),
        _paper("p2", DOI="10.1000/chapter", PubMed="2"),
    ]

    graph = _walk(_api(citations={"seed": records}), max_depth=0)

    assert {n.id: n.merged_ids for n in graph.nodes} == {
        "seed": ["self"],
        "a": ["a2"],
        "p1": [],
        "p2": [],
    }
    assert [(e.source, e.target) for e in graph.edges] == [
        ("a", "seed"),
        ("p1", "seed"),
        ("p2", "seed"),
    ]


def test_skip_dedup_keeps_every_paper_id():
    records = [_paper("a", DOI="10.1000/x"), _paper("a2", DOI="10.1000/x")]

    graph = _walk(_api(citations={"seed": records}), _walker(skip_dedup=True), max_depth=0)

    assert [n.id for n in graph.nodes] == ["seed", "a", "a2"]


def test_failed_request_is_reported_and_the_rest_is_kept():
    get = _api(
        citations={"seed": [_paper("a"), _paper("b")], "a": None, "b": [_paper("c")]},
        references={"seed": None},
    )

    graph = _walk(get, strategy="both", max_depth=1)

    assert [n.id for n in graph.nodes] == ["seed", "a", "b", "c"]
    assert [(f.paper_id, f.direction, f.depth) for f in graph.failures] == [
        ("a", "forward", 2),
        ("seed", "backward", 1),
    ]
    assert "boom" in graph.failures[0].error


def test_response_without_a_paper_list_is_a_failure():
    response = MagicMock()
    response.json.return_value = {"data": None}

    with patch("requests.get", return_value=response):
        graph = _walker().walk_graph("10.1000/seed", max_depth=0)

    assert [n.id for n in graph.nodes] == ["seed"]
    assert [f.direction for f in graph.failures] == ["forward"]


def test_unresolved_seed():
    walker = _walker()
    walker._s2_client.enrich.return_value = {"title": "no ID"}

    graph = walker.walk_graph("10.1000/seed")

    assert (graph.seed_id, graph.nodes, graph.edges) == (None, [], [])
    assert [(f.paper_id, f.direction) for f in graph.failures] == [("10.1000/seed", "seed")]


def test_max_papers_and_min_citations():
    records = [_paper("low", citations=1), _paper("a"), _paper("b"), _paper("c")]

    graph = _walk(_api(citations={"seed": records}), max_papers=2, min_citations=3)

    assert [n.id for n in graph.nodes] == ["seed", "a", "b"]
    assert graph.truncated


def test_unknown_strategy():
    with pytest.raises(ValueError, match="sideways"):
        _walker().walk_graph("10.1000/seed", strategy="sideways")


def test_json_export():
    graph = _walk(_api(citations={"seed": [_paper("a")], "a": None}))

    data = json.loads(graph.to_json())

    assert data == graph.to_dict()
    assert data["seed_id"] == "seed"
    assert data["edges"] == [{"source": "a", "target": "seed", "direction": "forward", "depth": 1}]
    assert data["failures"][0]["paper_id"] == "a"


def test_graphml_export():
    records = [_paper("a", title="A < B &\x0b C", DOI="10.1000/x"), _paper("a2", DOI="10.1000/x")]
    graph = _walk(_api(citations={"seed": records}), max_depth=0)

    root = ET.fromstring(graph.to_graphml())  # noqa: S314

    keys = {k.get("id"): k.get("for") for k in root.findall("g:key", NS)}
    element = root.find("g:graph", NS)
    assert element is not None
    assert element.get("edgedefault") == "directed"
    nodes = {
        n.get("id"): {d.get("key"): d.text for d in n.findall("g:data", NS)}
        for n in element.findall("g:node", NS)
    }
    assert nodes["a"]["node_title"] == "A < B & C"
    assert nodes["a"]["node_merged_ids"] == "a2"
    assert "node_pmid" not in nodes["a"]
    edges = element.findall("g:edge", NS)
    assert [(e.get("source"), e.get("target")) for e in edges] == [("a", "seed")]
    used = {d.get("key") for d in root.iter(f"{{{NS['g']}}}data")}
    assert used <= keys.keys()
