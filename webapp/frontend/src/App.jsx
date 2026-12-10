import { useEffect, useState } from "react";
import { api } from "./api.js";

export default function App() {
  const [view, setView] = useState("search");

  return (
    <div className="shell">
      <header className="topbar">
        <h1>PyEuropePMC</h1>
        <nav className="tabs" aria-label="Main">
          <button
            type="button"
            className={view === "search" ? "tab active" : "tab"}
            aria-pressed={view === "search"}
            onClick={() => setView("search")}
          >
            Search
          </button>
          <button
            type="button"
            className={view === "library" ? "tab active" : "tab"}
            aria-pressed={view === "library"}
            onClick={() => setView("library")}
          >
            Library
          </button>
        </nav>
      </header>
      <main>{view === "search" ? <SearchView /> : <LibraryView />}</main>
    </div>
  );
}

function SearchView() {
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState([]);
  const [savedIds, setSavedIds] = useState(() => new Set());
  const [status, setStatus] = useState("");
  const [searching, setSearching] = useState(false);

  useEffect(() => {
    api
      .library()
      .then((rows) => setSavedIds(new Set(rows.map((row) => row.pmcid))))
      .catch(() => {});
  }, []);

  async function handleSearch(event) {
    event.preventDefault();
    const trimmed = query.trim();
    if (!trimmed) return;
    setSearching(true);
    setStatus("Searching Europe PMC...");
    try {
      const results = await api.search(trimmed);
      setHits(results);
      setStatus(results.length ? `${results.length} results` : "No results. Try other keywords.");
    } catch (error) {
      setHits([]);
      setStatus(error.message);
    } finally {
      setSearching(false);
    }
  }

  async function handleSave(hit) {
    try {
      await api.save(hit);
      setSavedIds((previous) => new Set(previous).add(hit.pmcid));
    } catch (error) {
      setStatus(error.message);
    }
  }

  return (
    <section>
      <form className="search-form" onSubmit={handleSearch} role="search">
        <label htmlFor="query" className="visually-hidden">
          Search query
        </label>
        <input
          id="query"
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder='e.g. "chronic fatigue syndrome" AND OPEN_ACCESS:y'
        />
        <button type="submit" disabled={searching}>
          {searching ? "Searching..." : "Search"}
        </button>
      </form>
      <p className="status" role="status">{status}</p>
      <ul className="results">
        {hits.map((hit, index) => {
          const saved = Boolean(hit.pmcid) && savedIds.has(hit.pmcid);
          return (
            <li key={hit.pmcid || hit.doi || index} className="card">
              <h2>{hit.title || "Untitled"}</h2>
              <p className="meta">{[hit.authors, hit.journal, hit.year].filter(Boolean).join(" · ")}</p>
              <div className="card-actions">
                {hit.pmcid ? (
                  <button type="button" onClick={() => handleSave(hit)} disabled={saved}>
                    {saved ? "Saved" : "Save to library"}
                  </button>
                ) : (
                  <span className="muted">No PMCID, so it cannot be saved yet</span>
                )}
                {hit.doi && <span className="muted">DOI {hit.doi}</span>}
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function LibraryView() {
  const [papers, setPapers] = useState([]);
  const [message, setMessage] = useState("");
  const [busyId, setBusyId] = useState(null);
  const [reading, setReading] = useState(null);

  async function refresh() {
    setPapers(await api.library());
  }

  useEffect(() => {
    refresh().catch((error) => setMessage(error.message));
  }, []);

  async function handleDownload(paper) {
    setBusyId(paper.pmcid);
    setMessage(`Downloading ${paper.pmcid}...`);
    try {
      const result = await api.download(paper.pmcid);
      setMessage(
        result.errors.length
          ? `${paper.pmcid}: ${result.errors.join("; ")}`
          : `${paper.pmcid}: PDF and full text saved.`,
      );
      await refresh();
    } catch (error) {
      setMessage(error.message);
    } finally {
      setBusyId(null);
    }
  }

  async function handleRead(paper) {
    setBusyId(paper.pmcid);
    setMessage("");
    try {
      const { markdown } = await api.text(paper.pmcid);
      setReading({ pmcid: paper.pmcid, title: paper.title, markdown });
    } catch (error) {
      setMessage(error.message);
    } finally {
      setBusyId(null);
    }
  }

  async function handleRemove(paper) {
    if (!window.confirm(`Remove ${paper.pmcid} from the library? Downloaded files stay on disk.`)) {
      return;
    }
    try {
      await api.remove(paper.pmcid);
      setReading((current) => (current?.pmcid === paper.pmcid ? null : current));
      await refresh();
    } catch (error) {
      setMessage(error.message);
    }
  }

  return (
    <section>
      <p className="status" role="status">{message}</p>
      {papers.length === 0 && (
        <p className="muted">Your library is empty. Save papers from the Search tab.</p>
      )}
      <ul className="results">
        {papers.map((paper) => (
          <li key={paper.pmcid} className="card">
            <h2>{paper.title || paper.pmcid}</h2>
            <p className="meta">{[paper.authors, paper.journal, paper.year].filter(Boolean).join(" · ")}</p>
            <p className="meta">
              {paper.pmcid}
              {paper.pdf_path ? " · PDF saved" : " · no PDF yet"}
              {paper.xml_path ? " · full text saved" : ""}
            </p>
            {paper.last_error && <p className="warning">Last download: {paper.last_error}</p>}
            <div className="card-actions">
              <button type="button" onClick={() => handleDownload(paper)} disabled={busyId === paper.pmcid}>
                Download
              </button>
              <button
                type="button"
                onClick={() => handleRead(paper)}
                disabled={busyId === paper.pmcid || !paper.xml_path}
              >
                Read text
              </button>
              {paper.pdf_path && (
                <a href={api.pdfUrl(paper.pmcid)} target="_blank" rel="noreferrer">
                  Open PDF
                </a>
              )}
              <button type="button" className="danger" onClick={() => handleRemove(paper)}>
                Remove
              </button>
            </div>
          </li>
        ))}
      </ul>
      {reading && (
        <article className="reader" aria-label={`Full text of ${reading.pmcid}`}>
          <div className="reader-head">
            <h2>{reading.title || reading.pmcid}</h2>
            <button type="button" onClick={() => setReading(null)}>
              Close
            </button>
          </div>
          <pre>{reading.markdown}</pre>
        </article>
      )}
    </section>
  );
}
