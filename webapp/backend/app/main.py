"""HTTP API and static frontend for the PyEuropePMC webapp."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi import Path as ApiPath
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from pyeuropepmc.core.exceptions import PyEuropePMCError

from . import db, europepmc

PMCID_PATTERN = r"^PMC\d+$"
FRONTEND_DIST = Path(os.environ.get("FRONTEND_DIST", "../frontend/dist"))


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    db.init_db()
    yield


app = FastAPI(title="PyEuropePMC webapp", lifespan=lifespan)


class PaperIn(BaseModel):
    """A search hit the user chose to save to the library."""

    pmcid: str = Field(pattern=PMCID_PATTERN)
    pmid: str | None = None
    doi: str | None = None
    title: str | None = None
    authors: str | None = None
    journal: str | None = None
    year: str | None = None


def _stored_path(pmcid: str, column: str) -> str:
    """Return a file path stored for a library paper, or raise 404."""
    with db.connect() as conn:
        row = conn.execute(f"SELECT {column} FROM papers WHERE pmcid = ?", (pmcid,)).fetchone()
    if row is None or not row[column] or not Path(row[column]).is_file():
        raise HTTPException(status_code=404, detail="File not available. Download the paper first.")
    return str(row[column])


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/search")
def search(
    q: str = Query(..., min_length=1, max_length=500),
    size: int = Query(20, ge=1, le=100),
) -> list[dict[str, Any]]:
    try:
        return europepmc.search(q, page_size=size)
    except PyEuropePMCError as exc:
        raise HTTPException(status_code=502, detail=f"Europe PMC search failed: {exc}") from exc


@app.get("/api/library")
def list_library() -> list[dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM papers ORDER BY added_at DESC").fetchall()
    return [dict(row) for row in rows]


@app.post("/api/library", status_code=201)
def save_paper(paper: PaperIn) -> dict[str, Any]:
    """Add a paper to the library. Saving a paper twice keeps the existing row."""
    with db.connect() as conn:
        conn.execute(
            """INSERT OR IGNORE INTO papers (pmcid, pmid, doi, title, authors, journal, year)
               VALUES (:pmcid, :pmid, :doi, :title, :authors, :journal, :year)""",
            paper.model_dump(),
        )
        row = conn.execute("SELECT * FROM papers WHERE pmcid = ?", (paper.pmcid,)).fetchone()
    return dict(row)


@app.delete("/api/library/{pmcid}")
def remove_paper(pmcid: str = ApiPath(..., pattern=PMCID_PATTERN)) -> dict[str, bool]:
    """Remove a paper from the library. Downloaded files stay on disk."""
    with db.connect() as conn:
        cursor = conn.execute("DELETE FROM papers WHERE pmcid = ?", (pmcid,))
        removed = cursor.rowcount
    if removed == 0:
        raise HTTPException(status_code=404, detail="Paper is not in the library")
    return {"removed": True}


@app.post("/api/library/{pmcid}/download")
def download_paper(pmcid: str = ApiPath(..., pattern=PMCID_PATTERN)) -> dict[str, Any]:
    """Download the PDF and XML of a library paper and record where they were saved."""
    with db.connect() as conn:
        known = conn.execute("SELECT 1 FROM papers WHERE pmcid = ?", (pmcid,)).fetchone()
    if known is None:
        raise HTTPException(status_code=404, detail="Paper is not in the library")

    result = europepmc.download(pmcid)
    pdf = result["pdf"] or {}
    with db.connect() as conn:
        # COALESCE keeps a file saved by an earlier download when this attempt fails.
        conn.execute(
            """UPDATE papers SET
                   pdf_path = COALESCE(?, pdf_path),
                   pdf_source = COALESCE(?, pdf_source),
                   pdf_license = COALESCE(?, pdf_license),
                   xml_path = COALESCE(?, xml_path),
                   last_error = ?
               WHERE pmcid = ?""",
            (
                pdf.get("path"),
                pdf.get("source"),
                pdf.get("license"),
                result["xml"],
                "; ".join(result["errors"]) or None,
                pmcid,
            ),
        )
    return result


@app.get("/api/library/{pmcid}/pdf")
def get_pdf(pmcid: str = ApiPath(..., pattern=PMCID_PATTERN)) -> FileResponse:
    path = _stored_path(pmcid, "pdf_path")
    return FileResponse(path, media_type="application/pdf")


@app.get("/api/library/{pmcid}/text")
def get_text(pmcid: str = ApiPath(..., pattern=PMCID_PATTERN)) -> dict[str, str]:
    xml_path = _stored_path(pmcid, "xml_path")
    try:
        markdown = europepmc.markdown_for(xml_path)
    except (PyEuropePMCError, OSError) as exc:
        raise HTTPException(status_code=422, detail=f"Could not read full text: {exc}") from exc
    return {"pmcid": pmcid, "markdown": markdown}


if FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
