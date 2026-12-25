"""Write pages of records to a JSONL or CSV file without holding them all in memory."""

from collections.abc import Iterable, Iterator, Sequence
import json
import os
from typing import Any

from pyeuropepmc.utils.export import to_csv

#: CSV columns used when no fields are given; all are part of a ``lite`` search record.
DEFAULT_CSV_FIELDS = (
    "id",
    "source",
    "pmid",
    "pmcid",
    "doi",
    "title",
    "authorString",
    "journalTitle",
    "pubYear",
    "firstPublicationDate",
    "citedByCount",
    "isOpenAccess",
)


def _unseen(page: list[dict[str, Any]], seen: set[tuple[Any, Any]]) -> Iterator[dict[str, Any]]:
    """Records whose ``(source, id)`` is not in ``seen``; those without an ``id`` always pass."""
    for record in page:
        if record.get("id") is not None:
            key = (record.get("source"), record["id"])
            if key in seen:
                continue
            seen.add(key)
        yield record


def _cell(value: Any) -> str:
    """Text for one CSV cell. Converting here keeps a column's format the same on every page."""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _csv_parts(rows: list[dict[str, str]]) -> tuple[str, str]:
    """Header line and body of ``rows`` as written by :func:`to_csv`."""
    header, _, body = to_csv(rows).partition("\n")
    return header + "\n", body


def export_pages(
    pages: Iterable[list[dict[str, Any]]],
    path: str | os.PathLike[str],
    format: str = "jsonl",
    fields: Sequence[str] | None = None,
    deduplicate: bool = False,
) -> int:
    """
    Write pages of records to a file, one page at a time.

    Records are written to ``<path>.part``, which replaces ``path`` once the last page is
    written. If reading a page or writing fails, the error is raised, ``path`` is not
    touched and ``<path>.part`` holds what was written.

    Args:
        pages: Iterable of record lists, such as ``SearchClient.iter_pages()``
        path: Output file, overwritten if it exists
        format: ``"jsonl"`` (one JSON object per line) or ``"csv"`` (needs pandas)
        fields: Keys to write, in this order. A missing key is ``null`` in JSONL and an
            empty cell in CSV. ``None`` writes whole records to JSONL and
            ``DEFAULT_CSV_FIELDS`` to CSV
        deduplicate: Skip a record whose ``source`` and ``id`` were already written

    Returns:
        Number of records written

    Raises:
        ValueError: If ``format`` is unknown or ``fields`` is empty
    """
    if format not in ("jsonl", "csv"):
        raise ValueError(f"Unsupported export format: {format}")
    if fields is not None and not fields:
        raise ValueError("fields must name at least one key, or be None")

    columns = tuple(fields) if fields else DEFAULT_CSV_FIELDS
    # Built before the file is opened, so a missing pandas leaves nothing behind.
    header = _csv_parts([dict.fromkeys(columns, "")])[0] if format == "csv" else ""
    seen: set[tuple[Any, Any]] = set()
    count = 0
    part = f"{os.fspath(path)}.part"

    with open(part, "w", encoding="utf-8", newline="") as handle:
        handle.write(header)
        for page in pages:
            records = list(_unseen(page, seen)) if deduplicate else page
            if format == "csv":
                rows = [{name: _cell(r.get(name)) for name in columns} for r in records]
                handle.write(_csv_parts(rows)[1])
            else:
                for record in records:
                    if fields:
                        record = {name: record.get(name) for name in fields}
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            count += len(records)

    os.replace(part, path)
    return count
