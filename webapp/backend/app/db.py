"""SQLite storage for the local paper library."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

DATA_DIR = Path(os.environ.get("WEBAPP_DATA_DIR", "data"))
DB_PATH = DATA_DIR / "library.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
    pmcid       TEXT PRIMARY KEY,
    pmid        TEXT,
    doi         TEXT,
    title       TEXT,
    authors     TEXT,
    journal     TEXT,
    year        TEXT,
    pdf_path    TEXT,
    pdf_source  TEXT,
    pdf_license TEXT,
    xml_path    TEXT,
    last_error  TEXT,
    added_at    TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


def init_db() -> None:
    """Create the data folder and the papers table if they do not exist."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.executescript(SCHEMA)


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Open a connection that commits on success and always closes."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
