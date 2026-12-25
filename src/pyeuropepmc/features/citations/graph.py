"""Citation graph model and its JSON and GraphML exports."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import re
from typing import Any
from xml.etree import ElementTree as ET  # nosec B405

__all__ = ["CitationEdge", "CitationGraph", "CitationNode", "TraversalFailure"]

_GRAPHML_NS = "http://graphml.graphdrawing.org/xmlns"
# Characters XML 1.0 cannot carry; titles from the API occasionally contain some.
_XML_ILLEGAL = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
# (element, attribute, GraphML type)
_GRAPHML_KEYS = (
    ("graph", "seed_id", "string"),
    ("graph", "strategy", "string"),
    ("graph", "truncated", "boolean"),
    ("graph", "failures", "string"),
    ("node", "source", "string"),
    ("node", "doi", "string"),
    ("node", "pmid", "string"),
    ("node", "pmcid", "string"),
    ("node", "title", "string"),
    ("node", "year", "int"),
    ("node", "citation_count", "int"),
    ("node", "depth", "int"),
    ("node", "merged_ids", "string"),
    ("edge", "direction", "string"),
    ("edge", "depth", "int"),
)


@dataclass
class CitationNode:
    """
    One paper in a citation graph.

    ``id`` is the Semantic Scholar paper ID. ``depth`` is the smallest number of
    citation steps from the seed found during the walk (the seed is 0).
    ``merged_ids`` lists other paper IDs that were folded into this node because
    they share a DOI, PMID or PMCID with it.
    """

    id: str
    depth: int
    title: str | None = None
    doi: str | None = None
    pmid: str | None = None
    pmcid: str | None = None
    year: int | None = None
    citation_count: int | None = None
    source: str = "semanticscholar"
    merged_ids: list[str] = field(default_factory=list)


@dataclass
class CitationEdge:
    """
    A citation: the paper ``source`` cites the paper ``target``.

    ``direction`` is the walk that found the edge first (``"forward"`` or
    ``"backward"``) and ``depth`` the step of that walk, starting at 1.
    """

    source: str
    target: str
    direction: str
    depth: int


@dataclass
class TraversalFailure:
    """
    A request that failed, leaving the graph incomplete.

    ``direction`` is ``"forward"``, ``"backward"`` or ``"seed"`` (the seed paper
    could not be resolved, and ``paper_id`` is the identifier passed in).
    """

    paper_id: str
    direction: str
    depth: int
    error: str


@dataclass
class CitationGraph:
    """
    Result of :meth:`CitationWalker.walk_graph`.

    ``truncated`` is True when ``max_papers`` stopped the walk.
    """

    strategy: str
    seed_id: str | None = None
    nodes: list[CitationNode] = field(default_factory=list)
    edges: list[CitationEdge] = field(default_factory=list)
    failures: list[TraversalFailure] = field(default_factory=list)
    truncated: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Return the graph as plain dicts and lists."""
        return asdict(self)

    def to_json(self) -> str:
        """Return :meth:`to_dict` as a JSON document."""
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)

    def to_graphml(self) -> str:
        """
        Return the graph as a directed GraphML document.

        Attributes without a value are left out. ``merged_ids`` is joined with
        ``;`` and ``failures`` is a JSON array, because GraphML has no list type.
        """
        root = ET.Element("graphml", xmlns=_GRAPHML_NS)
        for element, name, kind in _GRAPHML_KEYS:
            ET.SubElement(
                root,
                "key",
                {"id": f"{element}_{name}", "for": element, "attr.name": name, "attr.type": kind},
            )
        body = ET.SubElement(root, "graph", edgedefault="directed")
        _add_data(
            body,
            "graph",
            {
                "seed_id": self.seed_id,
                "strategy": self.strategy,
                "truncated": self.truncated,
                "failures": json.dumps([asdict(f) for f in self.failures]),
            },
        )
        for node in self.nodes:
            values = asdict(node)
            item = ET.SubElement(body, "node", id=values.pop("id"))
            values["merged_ids"] = ";".join(node.merged_ids) or None
            _add_data(item, "node", values)
        for edge in self.edges:
            item = ET.SubElement(body, "edge", source=edge.source, target=edge.target)
            _add_data(item, "edge", {"direction": edge.direction, "depth": edge.depth})
        return ET.tostring(root, encoding="unicode", xml_declaration=True)


def _add_data(parent: ET.Element, element: str, values: dict[str, Any]) -> None:
    for name, value in values.items():
        if value is None:
            continue
        text = str(value).lower() if isinstance(value, bool) else str(value)
        data = ET.SubElement(parent, "data", key=f"{element}_{name}")
        data.text = _XML_ILLEGAL.sub("", text)
