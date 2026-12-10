# PyEuropePMC webapp

## What

A local web app for searching Europe PMC, saving papers to a personal library, downloading their open-access PDF and full-text XML, and reading the full text. It runs in Docker on your own machine.

Stage 1 (this version) covers search, library, download and a plain-text reader. Planned next: a reading view with highlights and notes, then metadata enrichment, citation connections and export.

## Why

The [pyeuropepmc](https://pypi.org/project/pyeuropepmc/) library does the Europe PMC work. This app adds a browser interface on top of it, so you do not need to write Python to use it.

## Install

Requirements: Docker with Compose.

```bash
cd webapp
UNPAYWALL_EMAIL=you@example.org docker compose up --build
```

Open http://localhost:8000. Saved data lives in `webapp/data/`. The contact e-mail is optional, but Unpaywall (one of the PDF sources) needs it.

For development without Docker:

```bash
cd webapp
poetry install
poetry run uvicorn app.main:app --app-dir backend --reload --port 8000

# in a second terminal
cd webapp/frontend
npm install
npm run dev
```

## Usage

1. **Search**: enter keywords or a Europe PMC query, for example `chronic fatigue syndrome AND OPEN_ACCESS:y`.
2. **Save to library**: papers with a PMCID can be saved.
3. **Library > Download**: fetches the PDF and the full-text XML. The status shows which sources were tried if no open-access PDF is found.
4. **Read text**: shows the full text as Markdown. **Open PDF** opens the saved PDF in your browser.

## Cite

If this app supports your research, cite the underlying library as described in the [pyEuropePMC README](https://github.com/JonasHeinickeBio/pyEuropePMC/blob/main/README.md#-citation), and acknowledge Europe PMC as the data source.
