"""Pure helpers for the batch lookup tools: project the fields asked for.

Identifier classification, query building and record matching live in
``pyeuropepmc.features.literature._batch``, shared with ``ArticleClient``, and are
re-exported here.
"""

from __future__ import annotations

from typing import Any

from pyeuropepmc.features.literature._batch import (
    CHUNK_SIZE,
    Entry,
    build_query,
    chunks,
    classify,
    clause,
    distinct_valid,
    index_records,
    lookup,
)

__all__ = [
    "CHUNK_SIZE",
    "DEFAULT_FIELDS",
    "FIELDS",
    "Entry",
    "build_query",
    "chunks",
    "classify",
    "clause",
    "distinct_valid",
    "index_records",
    "lookup",
    "project",
    "validate_fields",
]

#: Field name -> how to read it from a lite record, a core record, or either.
FIELDS = (
    "id",
    "source",
    "pmid",
    "pmcid",
    "doi",
    "title",
    "authors",
    "journal",
    "year",
    "cited_by",
    "is_open_access",
    "pub_types",
    "abstract",
)
DEFAULT_FIELDS = (
    "id",
    "source",
    "pmid",
    "pmcid",
    "doi",
    "title",
    "authors",
    "journal",
    "year",
    "cited_by",
    "is_open_access",
)


def _to_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _journal(record: dict[str, Any]) -> str | None:
    title = record.get("journalTitle")
    if isinstance(title, str) and title:
        return title
    info = record.get("journalInfo")
    journal = info.get("journal") if isinstance(info, dict) else None
    value = journal.get("title") if isinstance(journal, dict) else None
    return value if isinstance(value, str) and value else None


def _pub_types(record: dict[str, Any]) -> list[str]:
    listed = record.get("pubTypeList")
    if isinstance(listed, dict) and isinstance(listed.get("pubType"), list):
        return [str(t) for t in listed["pubType"]]
    text = record.get("pubType")
    return [t.strip() for t in text.split(";") if t.strip()] if isinstance(text, str) else []


def project(record: dict[str, Any], fields: tuple[str, ...] | list[str]) -> dict[str, Any]:
    """The requested fields in a stable, flat shape (lite and core records alike)."""
    readers: dict[str, Any] = {
        "id": lambda r: r.get("id"),
        "source": lambda r: r.get("source"),
        "pmid": lambda r: r.get("pmid") or None,
        "pmcid": lambda r: r.get("pmcid") or None,
        "doi": lambda r: r.get("doi") or None,
        "title": lambda r: r.get("title"),
        "authors": lambda r: r.get("authorString"),
        "journal": _journal,
        "year": lambda r: _to_int(r.get("pubYear")),
        "cited_by": lambda r: _to_int(r.get("citedByCount")),
        "is_open_access": lambda r: r.get("isOpenAccess") == "Y",
        "pub_types": _pub_types,
        "abstract": lambda r: r.get("abstractText"),
    }
    return {name: readers[name](record) for name in fields}


def validate_fields(fields: list[str] | None) -> tuple[str, ...]:
    """The fields to return; an unknown name is an error listing the valid ones."""
    if not fields:
        return DEFAULT_FIELDS
    unknown = [f for f in fields if f not in FIELDS]
    if unknown:
        raise ValueError(f"unknown field(s) {unknown}; valid fields: {list(FIELDS)}")
    return tuple(dict.fromkeys(fields))
