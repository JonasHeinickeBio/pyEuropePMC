"""RDF converters with missing or wrong-typed payload keys."""

from __future__ import annotations

from typing import Any

import pytest

from pyeuropepmc.mappers.converters import (
    RDFConversionError,
    convert_search_to_rdf,
    convert_xml_to_rdf,
)


@pytest.mark.parametrize(
    "payload",
    [{"paper": None}, {"paper": "a title"}, {"paper": {}, "authors": 5}],
    ids=["null paper", "string paper", "number as authors"],
)
def test_wrong_typed_xml_payload(payload: dict[str, Any]) -> None:
    with pytest.raises(RDFConversionError):
        convert_xml_to_rdf(payload)


@pytest.mark.parametrize(
    "bad",
    [{"authorList": None}, {"keywords": None}, {"title": None}, {"pubYear": "unknown"}],
    ids=lambda bad: next(iter(bad)),
)
def test_incomplete_search_record_keeps_the_others(bad: dict[str, Any]) -> None:
    graph = convert_search_to_rdf([bad, {"doi": "10.1234/good", "title": "Good"}])

    assert any(str(obj) == "Good" for _, _, obj, _ in graph.quads())
