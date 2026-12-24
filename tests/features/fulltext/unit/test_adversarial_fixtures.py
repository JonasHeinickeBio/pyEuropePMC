"""Adversarial documents through ``FullTextXMLParser``.

The committed inputs are in ``tests/fixtures/adversarial/``; large and deeply
nested inputs are built here. ``tests/security/test_hostile_xml.py`` covers the
refusal across all XML entry points; this module pins the exception types and
what is still extracted from unusual documents.
"""

from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree as ET  # nosec B405

from defusedxml import EntitiesForbidden
import pytest

from pyeuropepmc.core.error_codes import ErrorCodes
from pyeuropepmc.core.exceptions import ParsingError
from pyeuropepmc.features.fulltext.fulltext_parser import FullTextXMLParser

FIXTURES = Path(__file__).parents[3] / "fixtures" / "adversarial"

PARSED = {
    "mixed_content_table.xml": "Adversarial fixture",
    "wrong_xlink_namespace.xml": "Adversarial fixture",
    "incomplete_article.xml": "Incomplete article",
}

REJECTED = {
    "undeclared_prefix.xml": (ErrorCodes.PARSE002, ET.ParseError),
    "duplicate_attribute_namespace.xml": (ErrorCodes.PARSE002, ET.ParseError),
    "billion_laughs_small.xml": (ErrorCodes.PARSE005, EntitiesForbidden),
    "external_entity_public.xml": (ErrorCodes.PARSE005, EntitiesForbidden),
}


def read(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_every_fixture_has_an_expectation() -> None:
    assert {path.name for path in FIXTURES.glob("*.xml")} == set(PARSED) | set(REJECTED)


@pytest.mark.parametrize("name", PARSED)
def test_parsed_fixture_keeps_its_title(name: str) -> None:
    assert FullTextXMLParser(read(name)).extract_metadata()["title"] == PARSED[name]


@pytest.mark.parametrize("name", REJECTED)
def test_rejected_fixture(name: str) -> None:
    code, cause = REJECTED[name]
    with pytest.raises(ParsingError) as excinfo:
        FullTextXMLParser(read(name))
    assert excinfo.value.error_code is code
    assert type(excinfo.value.__cause__) is cause


def test_external_entity_is_refused_at_its_declaration() -> None:
    with pytest.raises(ParsingError) as excinfo:
        FullTextXMLParser(read("external_entity_public.xml"))
    assert isinstance(excinfo.value.__cause__, EntitiesForbidden)
    assert excinfo.value.__cause__.sysid == "http://127.0.0.1:9/never"


def test_external_dtd_is_not_loaded(tmp_path: Path) -> None:
    # Had the DTD been read, &secret; would be defined and the document would parse.
    dtd = tmp_path / "entities.dtd"
    dtd.write_text('<!ENTITY secret "expanded">', encoding="utf-8")
    document = (
        f'<!DOCTYPE article SYSTEM "{dtd.as_uri()}">'
        "<article><body><p>&secret;</p></body></article>"
    )
    with pytest.raises(ParsingError, match="undefined entity") as excinfo:
        FullTextXMLParser(document)
    assert excinfo.value.error_code is ErrorCodes.PARSE002


def test_mixed_content_table_stays_bounded() -> None:
    (table,) = FullTextXMLParser(read("mixed_content_table.xml")).extract_tables()

    assert table["label"] == "Table 1"
    # colspan="100000" is clipped, rowspan="999999" ends with its row group.
    assert {len(row) for row in table["header_rows"] + table["rows"]} == {256}
    assert len(table["rows"]) == 5
    assert max(span["rowspan"] for span in table["spans"]) == 5
    assert table["headers"][0] == "Drug and dose"
    assert [graphic["uri"] for graphic in table["cell_graphics"]] == ["cell.gif"]
    cells = " ".join(cell for row in table["rows"] for cell in row)
    for text in ("Alpha", "first", "second", "mg", "inner"):
        assert text in cells


def test_graphic_in_a_wrong_xlink_namespace_is_not_taken_as_a_link() -> None:
    (figure,) = FullTextXMLParser(read("wrong_xlink_namespace.xml")).extract_figures()
    assert figure["label"] == "Figure 1"
    assert figure["graphic_uri"] is None


def test_oversized_text_node_is_kept_whole() -> None:
    text = "word " * 300_000
    parser = FullTextXMLParser(f"<article><body><sec><p>{text}</p></sec></body></article>")

    (section,) = parser.get_full_text_sections()
    assert section["content"] == text.strip()
    assert text.strip() in parser.to_plaintext()


def test_deeply_nested_sections_are_all_returned() -> None:
    depth = 1500
    body = "<sec><title>T</title><p>deep</p>" * depth + "</sec>" * depth
    parser = FullTextXMLParser(f"<article><body>{body}</body></article>")

    sections = parser.get_full_text_sections()
    assert sections == [{"title": "T", "content": "deep"}] * depth


@pytest.mark.parametrize("method", ["to_markdown", "get_full_text_sections_structured"])
def test_sections_nested_past_the_recursion_limit(method: str) -> None:
    depth = 5000
    body = "<sec><title>T</title><p>deep</p>" * depth + "</sec>" * depth
    parser = FullTextXMLParser(f"<article><body>{body}</body></article>")

    with pytest.raises(ParsingError, match="recursion") as excinfo:
        getattr(parser, method)()
    assert excinfo.value.error_code is ErrorCodes.PARSE003
    assert isinstance(excinfo.value.__cause__, RecursionError)


@pytest.mark.parametrize(
    "method",
    [
        "get_full_text_sections",
        "get_full_text_sections_structured",
        "to_plaintext",
        "to_markdown",
    ],
)
def test_inline_markup_nested_past_the_recursion_limit(method: str) -> None:
    depth = 3000
    markup = "<bold>" * depth + "x" + "</bold>" * depth
    parser = FullTextXMLParser(
        "<article><front><article-meta><title-group><article-title>Kept</article-title>"
        "</title-group></article-meta></front>"
        f"<body><sec><p>{markup}</p></sec></body></article>"
    )

    with pytest.raises(ParsingError, match="recursion") as excinfo:
        getattr(parser, method)()
    assert excinfo.value.error_code is ErrorCodes.PARSE003
    assert isinstance(excinfo.value.__cause__, RecursionError)
    assert parser.extract_metadata()["title"] == "Kept"
