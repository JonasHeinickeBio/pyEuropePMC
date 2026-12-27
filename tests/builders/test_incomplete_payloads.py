"""``build_paper_entities`` with missing or wrong-typed values."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from pyeuropepmc.builders import build_paper_entities
from pyeuropepmc.features.fulltext.fulltext_parser import FullTextXMLParser

FIXTURE = Path(__file__).parents[1] / "fixtures" / "adversarial" / "incomplete_article.xml"


def parser() -> FullTextXMLParser:
    return FullTextXMLParser(FIXTURE.read_text(encoding="utf-8"))


def test_incomplete_article_keeps_what_it_has() -> None:
    paper, authors, _, _, _, references = build_paper_entities(parser())

    assert paper.title == "Incomplete article"
    assert paper.doi is None
    assert paper.pmcid is None
    assert authors == []
    assert [(r.title, r.publication_year) for r in references[:2]] == [
        ("Suffixed year", 2020),
        ("No year yet", None),
    ]


@pytest.mark.parametrize(
    ("pub_year", "expected"),
    [("2021", 2021), (2021, 2021), (None, None), ("", None), ("unknown", None), ([], None)],
)
def test_search_record_pub_year(pub_year: Any, expected: int | None) -> None:
    paper = build_paper_entities(parser(), {"pubYear": pub_year, "pmid": "1"})[0]

    assert paper.publication_year == expected
    assert paper.pmid == "1"
    assert paper.title == "Incomplete article"
