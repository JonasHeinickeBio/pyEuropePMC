"""Batch identifier lookup: classify identifiers, build one combined Europe PMC query per
chunk and match the unordered records back to the inputs.

No I/O. Europe PMC answers an ``OR`` of identifier clauses with one record per match, in no
particular order, and silently omits identifiers it does not know. Everything a caller needs
to tell "not found" from "malformed" from "answered" therefore has to be reconstructed here.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

# DOIs are "10." + a registrant code + "/" + a suffix with almost no restrictions.
_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
_PMCID_RE = re.compile(r"^PMC(\d{1,10})$", re.IGNORECASE)
_PMID_RE = re.compile(r"^\d{1,9}$")

#: Records per request. A 120-identifier query still answers in one call (checked live);
#: 50 keeps the URL short.
CHUNK_SIZE = 50

# Preference when one DOI names several records (a preprint and its published version).
_SOURCE_RANK = {"MED": 0, "PMC": 1}


def clean_doi(value: str) -> str:
    """A DOI without a ``doi:`` prefix or ``https://doi.org/`` URL, or ``""`` if malformed."""
    doi = value.strip()
    doi = re.sub(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", "", doi, flags=re.IGNORECASE)
    return doi if _DOI_RE.match(doi) else ""


@dataclass(frozen=True)
class Entry:
    """One input identifier: what it was, what kind it is, and its normal form."""

    raw: str
    kind: str  # "pmid" | "pmcid" | "doi" | "invalid"
    value: str  # normalised; "" when invalid
    problem: str = ""


def classify(raw: str) -> Entry:
    """Decide what an identifier is. PMCIDs and DOIs are unambiguous; bare digits are a PMID."""
    text = str(raw).strip()
    if not text:
        return Entry(raw, "invalid", "", "empty identifier")
    match = _PMCID_RE.match(text)
    if match:
        return Entry(raw, "pmcid", f"PMC{match.group(1)}")
    doi = clean_doi(text)
    if doi:
        if '"' in doi or "\\" in doi:
            return Entry(raw, "invalid", "", "DOI contains a quote or backslash")
        return Entry(raw, "doi", doi)
    if _PMID_RE.match(text):
        return Entry(raw, "pmid", text)
    return Entry(raw, "invalid", "", "not a PMID, PMCID or DOI")


def clause(entry: Entry) -> str:
    """The query clause that finds the record behind a valid entry."""
    if entry.kind == "pmid":
        return f"(EXT_ID:{entry.value} AND SRC:MED)"
    if entry.kind == "pmcid":
        return f"PMCID:{entry.value}"
    return f'DOI:"{entry.value}"'


def build_query(entries: list[Entry]) -> str:
    """One query for all distinct valid entries, in first-seen order."""
    seen: set[tuple[str, str]] = set()
    clauses = []
    for entry in entries:
        key = (entry.kind, entry.value.lower())
        if entry.kind == "invalid" or key in seen:
            continue
        seen.add(key)
        clauses.append(clause(entry))
    return " OR ".join(clauses)


def distinct_valid(entries: list[Entry]) -> list[Entry]:
    seen: set[tuple[str, str]] = set()
    out = []
    for entry in entries:
        key = (entry.kind, entry.value.lower())
        if entry.kind != "invalid" and key not in seen:
            seen.add(key)
            out.append(entry)
    return out


def chunks(entries: list[Entry], size: int = CHUNK_SIZE) -> list[list[Entry]]:
    unique = distinct_valid(entries)
    return [unique[i : i + size] for i in range(0, len(unique), size)]


def _rank(record: dict[str, Any]) -> int:
    return _SOURCE_RANK.get(str(record.get("source") or ""), 9)


def index_records(records: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    """Index records by ``(kind, normalised id)``; the best-ranked record wins a collision."""
    index: dict[tuple[str, str], dict[str, Any]] = {}

    def put(key: tuple[str, str], record: dict[str, Any]) -> None:
        current = index.get(key)
        if current is None or _rank(record) < _rank(current):
            index[key] = record

    for record in records:
        if record.get("pmid"):
            put(("pmid", str(record["pmid"]).strip()), record)
        if record.get("pmcid"):
            put(("pmcid", str(record["pmcid"]).strip().upper()), record)
        if record.get("doi"):
            put(("doi", str(record["doi"]).strip().lower()), record)
    return index


def lookup(index: dict[tuple[str, str], dict[str, Any]], entry: Entry) -> dict[str, Any] | None:
    """The record for a valid entry, or ``None`` when Europe PMC did not return one."""
    if entry.kind == "invalid":
        return None
    value = entry.value.lower() if entry.kind == "doi" else entry.value.upper()
    if entry.kind == "pmid":
        value = entry.value
    return index.get((entry.kind, value))
