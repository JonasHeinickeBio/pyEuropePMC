"""Record text is data in the CSV and Markdown the MCP server returns."""

import csv
import io

import pytest

pytest.importorskip("mcp")

from pyeuropepmc.mcp import _export as ex, _fulltext as ft


@pytest.mark.parametrize("value", ["=1+1", "+x", "-x", "@x", "\t=1", "\r=1"])
def test_csv_cell_that_reads_as_a_formula_is_marked_as_text(value):
    cells = next(csv.reader(io.StringIO(ex.csv_row([value]), newline="")))

    assert cells == [f"'{value}"]


def test_csv_leaves_numbers_and_plain_text_alone():
    row = ex.csv_row(["-5", "+1.5", -3, "Smith J", ["=a", "b"]])

    assert next(csv.reader(io.StringIO(row))) == ["-5", "+1.5", "-3", "Smith J", "'=a; b"]


def test_markdown_row_escapes_record_text():
    row = ex.markdown_row(["<img src=x> [a](b) c|d", "10.1000/a_b_c", 2020])

    assert row == "| \\<img src=x\\> \\[a\\](b) c\\|d | 10.1000/a_b_c | 2020 |"


def test_markdown_header_keeps_the_field_names():
    assert ex.markdown_header(("cited_by_count",)) == "| cited_by_count |\n| --- |"


@pytest.mark.parametrize(
    ("block", "expected"),
    [
        ({"type": "paragraph", "text": "<b> [a](b)"}, "\\<b\\> \\[a\\](b)"),
        ({"type": "quote", "text": "a\n# b"}, "a\n\\# b"),
        ({"type": "heading", "text": "<b>"}, "### \\<b\\>"),
        ({"type": "figure", "label": "Fig 1", "caption": "a*\nb"}, "*Fig 1: a\\* b*"),
        ({"type": "list", "items": ["<a>", {"text": "[b]"}]}, "- \\<a\\>\n- \\[b\\]"),
        (
            {"type": "table", "caption": "<c>", "rows": [["<h>"], ["a|b"]]},
            "**\\<c\\>**\n| \\<h\\> |\n| --- |\n| a\\|b |",
        ),
        ({"type": "code", "text": "```\n<a>"}, "````\n```\n<a>\n````"),
    ],
)
def test_fulltext_markdown_escapes_article_text(block, expected):
    assert ft.block_to_markdown(block) == expected


def test_fulltext_section_title_is_escaped():
    units = ft.render_units([{"title": "<b>\n# x", "content": []}], "markdown")

    assert ft.units_to_markdown(units) == "## \\<b\\> # x"
