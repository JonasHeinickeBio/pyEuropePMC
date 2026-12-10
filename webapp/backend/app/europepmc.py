"""All Europe PMC access goes through this module, using the pyeuropepmc library."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from pyeuropepmc import FullTextClient, FullTextXMLParser, SearchClient
from pyeuropepmc.core.exceptions import PyEuropePMCError

from . import db

PDF_DIR = db.DATA_DIR / "pdf"
XML_DIR = db.DATA_DIR / "xml"
# Contact address for Unpaywall and Crossref; the library needs one for its Unpaywall fallback.
CONTACT_EMAIL = os.environ.get("UNPAYWALL_EMAIL") or os.environ.get("CROSSREF_EMAIL") or None

__all__ = ["PyEuropePMCError", "search", "download", "markdown_for"]


def _text(value: Any) -> str | None:
    """Normalise a search field to a plain string (lists are joined)."""
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value) or None
    return str(value)


def summarise(hit: dict[str, Any]) -> dict[str, Any]:
    """Reduce one Europe PMC search hit to the fields the UI shows."""
    return {
        "pmcid": _text(hit.get("pmcid")),
        "pmid": _text(hit.get("pmid")),
        "doi": _text(hit.get("doi")),
        "title": _text(hit.get("title")),
        "authors": _text(hit.get("authorString") or hit.get("authors")),
        "journal": _text(hit.get("journalTitle") or hit.get("journal")),
        "year": _text(hit.get("pubYear") or hit.get("year")),
        "open_access": hit.get("isOpenAccess"),
    }


def search(query: str, page_size: int = 20) -> list[dict[str, Any]]:
    """Search Europe PMC and return summarised hits."""
    with SearchClient() as client:
        hits = client.search_and_parse(query, pageSize=page_size)
    return [summarise(hit) for hit in hits]


def download(pmcid: str) -> dict[str, Any]:
    """Fetch the PDF and the JATS XML of one PMC paper.

    Returns what was saved plus a list of human-readable errors. A paper with no
    open-access PDF is not an exception: it comes back with an error message.
    """
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    XML_DIR.mkdir(parents=True, exist_ok=True)
    result: dict[str, Any] = {"pmcid": pmcid, "pdf": None, "xml": None, "errors": []}

    with FullTextClient(email=CONTACT_EMAIL, enable_cache=False) as client:
        try:
            pdf = client.download_pdf_with_provenance(pmcid, str(PDF_DIR / f"{pmcid}.pdf"))
        except (PyEuropePMCError, OSError) as exc:
            pdf = None
            result["errors"].append(f"PDF: {exc}")
        else:
            if pdf is None:
                result["errors"].append("No open-access PDF found for this paper")
            else:
                result["pdf"] = {"path": str(pdf.path), "source": pdf.source, "license": pdf.license}

        try:
            xml_path = client.download_xml_by_pmcid(pmcid, output_path=str(XML_DIR / f"{pmcid}.xml"))
            result["xml"] = str(xml_path)
        except (PyEuropePMCError, OSError) as exc:
            result["errors"].append(f"XML: {exc}")

    return result


def markdown_for(xml_path: str) -> str:
    """Render a saved JATS XML file as Markdown."""
    parser = FullTextXMLParser(Path(xml_path).read_text(encoding="utf-8"))
    return parser.to_markdown()
