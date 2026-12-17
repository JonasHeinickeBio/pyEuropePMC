"""
XML helper utilities for fulltext parser.

This module provides generic XML extraction and manipulation helper functions.
"""

import logging
from typing import Any
from xml.etree import ElementTree as ET  # nosec B405

logger = logging.getLogger(__name__)


# Elements that carry their own block of text. Concatenating two of these
# without a gap runs the last word of one into the first of the next, and the
# markup is not obliged to supply whitespace between them. Everything absent
# from this set - <sub>, <sup>, <italic>, <bold>, <xref>, <ext-link> and the
# rest - is inline, and its spacing is taken from the document as written.
BLOCK_LEVEL_TAGS = frozenset(
    {
        "abstract",
        "ack",
        "app",
        "boxed-text",
        "caption",
        "def",
        "def-item",
        "disp-formula",
        "disp-quote",
        "fig",
        "fn",
        "glossary",
        "label",
        "list",
        "list-item",
        "p",
        "sec",
        "table",
        "table-wrap",
        "td",
        "term",
        "th",
        "title",
        "tr",
    }
)


class XMLHelper:
    """Helper class for generic XML extraction operations."""

    @staticmethod
    def get_text_content(
        element: ET.Element | None, exclude_tags: frozenset[str] | set[str] = frozenset()
    ) -> str:
        """
        Get all text content from an element and its descendants.

        Parameters
        ----------
        element : ET.Element or None
            XML element to extract text from
        exclude_tags : frozenset of str, optional
            Tags whose whole subtree is left out. The text after one (its tail) is
            kept, and a block-level one still separates what surrounds it.

        Returns
        -------
        str
            Combined text content
        """
        if element is None:
            return ""

        # Keep the document's own spacing for inline elements, and guarantee a
        # separator around block-level ones.
        #
        # This used to strip every text fragment and join the results with a
        # space, which inserts separation the source does not have wherever an
        # inline element sits mid-word or against punctuation:
        #
        #   PM<sub>2.5</sub>                ->  "PM 2.5"
        #   (<xref>Kumar, 2021</xref>; ...) ->  "( Kumar, 2021 ; ...)"
        #
        # Both are wrong for a reader and for anything tokenising the text
        # downstream. Taking the fragments bare fixes those, but goes too far
        # the other way: "<title>G</title>text" is two blocks that genuinely
        # need a gap, and the markup need not supply one. So inline runs keep
        # the source's spacing exactly, and a block-level child is padded.
        parts: list[str] = []

        def walk(node: ET.Element) -> None:
            if node.text:
                parts.append(node.text)
            for child in node:
                # A comment or processing instruction is a child whose `tag` is
                # a callable rather than a string. The parser drops them, but a
                # tree built another way can hold them, and walking into one
                # would put an editorial marker like <!--CREATIVE COMMONS-->
                # inside the licence text. Their tail is real content and is
                # kept.
                if not isinstance(child.tag, str):
                    if child.tail:
                        parts.append(child.tail)
                    continue

                block = child.tag in BLOCK_LEVEL_TAGS
                if block:
                    parts.append(" ")
                if child.tag not in exclude_tags:
                    walk(child)
                if block:
                    parts.append(" ")
                if child.tail:
                    parts.append(child.tail)

        walk(element)
        return " ".join("".join(parts).split())

    @staticmethod
    def extract_flat_texts(
        parent: ET.Element,
        pattern: str,
        filter_empty: bool = True,
        use_full_text: bool = False,
    ) -> list[str]:
        """
        Extract flat text fields from XML.

        For each element matching pattern, extract its text.

        Parameters
        ----------
        parent : ET.Element
            Parent element to search within
        pattern : str
            XPath pattern to find elements
        filter_empty : bool
            If True, filter out empty strings
        use_full_text : bool
            If True, use get_text_content() for deep text extraction

        Returns
        -------
        list[str]
            List of extracted text values
        """
        results = []
        for elem in parent.findall(pattern):
            if use_full_text:
                text = XMLHelper.get_text_content(elem)
            else:
                text = elem.text.strip() if elem.text else ""
            if not filter_empty or text:
                results.append(text)
        return results

    @staticmethod
    def extract_nested_texts(
        parent: ET.Element,
        outer_pattern: str,
        inner_patterns: list[str],
        join: str = " ",
        filter_empty: bool = True,
    ) -> list[str]:
        """
        Extract nested text fields from XML.

        For each element matching outer_pattern, extract/join text from inner_patterns.

        Parameters
        ----------
        parent : ET.Element
            Parent element to search within
        outer_pattern : str
            XPath pattern for outer elements
        inner_patterns : list[str]
            XPath patterns for inner elements to extract
        join : str
            String to join inner texts with
        filter_empty : bool
            If True, filter out empty strings

        Returns
        -------
        list[str]
            List of joined text values
        """
        results = []
        for outer in parent.findall(outer_pattern):
            parts = []
            for ipat in inner_patterns:
                found = outer.find(ipat)
                if found is not None and found.text:
                    parts.append(found.text.strip())
            if filter_empty:
                parts = [p for p in parts if p]
            if parts:
                results.append(join.join(parts))
        return results

    @staticmethod
    def extract_inline_elements(
        element: ET.Element,
        inline_patterns: list[str] | None = None,
        filter_empty: bool = True,
    ) -> list[str]:
        """
        Extract text from inline elements (e.g., superscripts, subscripts).

        Parameters
        ----------
        element : ET.Element
            Parent element to search within
        inline_patterns : list[str], optional
            List of element patterns to extract. Defaults to [".//sup"].
        filter_empty : bool
            Whether to filter out empty strings (default: True)

        Returns
        -------
        list[str]
            List of extracted text values from matching inline elements
        """
        if inline_patterns is None:
            inline_patterns = [".//sup"]

        results = []
        for pattern in inline_patterns:
            texts = XMLHelper.extract_flat_texts(
                element, pattern, filter_empty=filter_empty, use_full_text=False
            )
            results.extend(texts)

        return results

    @staticmethod
    def get_text_without_inline_elements(
        element: ET.Element,
        inline_patterns: list[str] | None = None,
    ) -> str:
        """
        Get text content with specified inline elements removed.

        Parameters
        ----------
        element : ET.Element
            Element to extract text from
        inline_patterns : list[str], optional
            Patterns for inline elements to remove. Defaults to [".//sup"].

        Returns
        -------
        str
            Text content with inline elements removed
        """
        if inline_patterns is None:
            inline_patterns = [".//sup"]

        # Drop the matched elements themselves. Deleting their text from the joined
        # string would also delete it wherever else it occurs ("1" inside "1.5").
        skipped = {id(found) for pattern in inline_patterns for found in element.findall(pattern)}

        def collect(node: ET.Element) -> str:
            parts = [node.text or ""]
            for child in node:
                if id(child) not in skipped:
                    parts.append(collect(child))
                parts.append(child.tail or "")
            return "".join(parts)

        return collect(element).strip()

    @staticmethod
    def extract_with_fallbacks(
        element: ET.Element, patterns: list[str], use_full_text: bool = False
    ) -> str | None:
        """
        Try multiple element patterns in order until one succeeds.

        Parameters
        ----------
        element : ET.Element
            Parent element to search within
        patterns : list[str]
            Ordered list of element names/patterns to try
        use_full_text : bool
            Whether to extract all nested text (default: False)

        Returns
        -------
        str or None
            First match found, or None if no patterns match
        """
        for pattern in patterns:
            results = XMLHelper.extract_flat_texts(
                element, pattern, filter_empty=True, use_full_text=use_full_text
            )
            if results:
                logger.debug(f"Fallback successful: pattern '{pattern}' matched")
                return results[0]
        logger.debug(f"No fallback patterns matched: {patterns}")
        return None

    @staticmethod
    def extract_structured_fields(
        parent: ET.Element,
        field_patterns: dict[str, str],
        first_only: bool = True,
    ) -> dict[str, Any]:
        """
        Extract multiple fields from a parent element as a structured dict.

        Parameters
        ----------
        parent : ET.Element
            Parent element to search within
        field_patterns : dict[str, str]
            Mapping of field names to XPath patterns
        first_only : bool
            If True, return single value; if False, return lists

        Returns
        -------
        dict[str, Any]
            Dictionary with extracted values (or None if not found)
        """
        result: dict[str, Any] = {}
        for key, pattern in field_patterns.items():
            matches = parent.findall(pattern)
            if not first_only:
                result[key] = [XMLHelper.get_text_content(m) for m in matches] if matches else []
            else:
                if matches:
                    text = XMLHelper.get_text_content(matches[0])
                    result[key] = text if text else None
                else:
                    result[key] = None
        return result

    @staticmethod
    def combine_page_range(fpage: str | None, lpage: str | None) -> str | None:
        """
        Combine first and last page into a page range.

        Parameters
        ----------
        fpage : str or None
            First page
        lpage : str or None
            Last page

        Returns
        -------
        str or None
            Page range string (e.g., "100-110") or single page
        """
        if fpage and lpage:
            return f"{fpage}-{lpage}"
        elif fpage:
            return fpage
        return None
