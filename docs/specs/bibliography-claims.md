# Bibliography and claims

Status: as built (main d90f3da1)

Source paths (under `src/pyeuropepmc/`): `features/bibliography/` (`bibtex.py`, `conversion.py`, `reference.py`, `zotero.py`, `models.py`), `claims/` (`extractor.py`, `verifier.py`, `reviewer.py`, `writer.py`, `models.py`, `cli.py`)

Back to [ARCHITECTURE.md](../ARCHITECTURE.md) and the [spec index](README.md). The LangGraph workflow that drives claims is in [agentic.md](agentic.md).

## Purpose

Read, write, convert and resolve references; extract claims from a text, look for evidence in Europe PMC, review it and write a report with a bibliography.

## Public interface

### Bibliography

```python
class BibtexManager:                                        # bibtex.py:44
    def __init__(self, prefer_v2: bool = True) -> None
    parse_file(path) -> BibLibrary / parse_string(content) -> BibLibrary
    write_file(library, path, **kwargs) -> Path / write_string(library, **kwargs) -> str
    validate(library) -> list[dict[str, Any]]
    merge(libraries: list[BibLibrary], deduplicate_by: str = "doi") -> BibLibrary
    enrich_entries(library: BibLibrary, resolve_doi: bool = True) -> BibLibrary
def is_bibtex_content(text: str) -> bool

class CitationConverter:                                    # conversion.py:28
    to_bibtex(source, **kwargs) -> str / to_ris(source) -> str / to_csl_json(source) -> dict
    from_bibtex(text) -> BibLibrary / from_ris(text) -> Reference / from_csl_json(data) -> Reference
    detect_format(text) -> str
    convert(source_text: str, target_format: str, input_format: str | None = None) -> str

class ReferenceResolver:                                    # reference.py:71
    def __init__(self, crossref_email: str | None = None) -> None
    resolve(identifier) / resolve_doi(doi) / resolve_pmid(pmid) / resolve_pmcid(pmcid)
    resolve_arxiv(arxiv_id) / resolve_isbn(isbn)            # -> Reference | None
    search_by_title(title: str, limit: int = 5, source: str = "crossref") -> list[Reference]
    resolve_many(identifiers: list[str]) -> list[Reference]
def detect_identifier_type(text: str) -> str

class ZoteroClient:                                         # zotero.py:33
    def __init__(self, library_id: str | None = None, library_type: str = "user",
                 api_key: str | None = None, local: bool = False) -> None
    search(query=None, limit=25, item_type=None, tag=None, qmode="titleCreatorYear",
           collection_key=None)
    get_item(item_key) / get_collections() / get_tags(collection_key=None) / get_recent(limit=25)
    get_bibtex(item_key, **kwargs) / item_to_reference(item) / item_to_bibentry(item, citation_key=None)
    add_paper(doi=None, title=None, arxiv_id=None, collection_key=None)
```

### Claims

```python
class ClaimExtractor:
    def __init__(self, llm_client: LLMClient | None = None, llm_enabled: bool = True,
                 min_confidence: float = 0.0)
    def extract(self, text: str, metadata: dict[str, Any] | None = None) -> ClaimSet
class ClaimVerifier:
    def __init__(self, llm_client=None, llm_enabled: bool = True, search_limit: int = 5,
                 max_evidence_per_claim: int = 3)
    verify_claim(claim: Claim) -> Claim / verify_claim_set(claim_set) -> ClaimSet / clear_cache()
class ClaimReviewer:
    def __init__(self, llm_client=None, llm_enabled: bool = True)
    def review_claim_set(self, claim_set: ClaimSet) -> dict[str, Any]
class ClaimWriter:
    def __init__(self, llm_client=None, llm_enabled: bool = True)
    def write_report(self, original_text: str, claim_set: ClaimSet,
                     user_decisions: dict[str, bool] | None = None,
                     bibliography_format: str = "bibtex") -> ClaimReport
def run_full_workflow(text: str, output_dir: str | Path | None = None, skip_llm: bool = False,
                      auto_accept: bool = False, bibliography_format: str = "bibtex") -> dict[str, Any]
```

`claims.run_full_workflow(*args, **kwargs)` imports `claims.cli` on first call.

## Inputs and outputs

- `BibLibrary`: `entries, file_path, preamble, strings, comments, parse_errors`. `BibEntry`: `entry_type, citation_key, fields, raw, start_line, tags, source`. `Reference` is the format-neutral record.
- Formats: `bibtex`, `ris`, `csl-json` (`CitationFormat`). `convert` uses the first entry of a BibTeX input and returns `""` if there is none.
- Zotero settings fall back to `ZOTERO_LIBRARY_ID`, `ZOTERO_API_KEY`, `ZOTERO_LOCAL`.
- `ClaimSet`: `source_text, claims, metadata`, with `supported / refuted / insufficient / unverified / verification_summary`.
- `Verdict`: `supported, refuted, insufficient_evidence, partially_supported, unverifiable, not_checked`. `ClaimType`: `numerical, causal, comparative, definitional, existence, relational, temporal, methodological, attributional, other`. `EvidenceQuality`: `high, medium, low, uncertain`.
- `ClaimEvidence`: `text, paper_title, authors, source, source_type="pmid", year, journal, relevance_score=0.5, quality, url, citation_count`.

## Invariants and error behaviour

- Missing `bibtexparser` or `pyzotero` raises `ImportError`.
- `CitationConverter` raises `TypeError` for an unsupported object and `ValueError` for an unknown input or target format.
- Claim components create an LLM client when none is passed. Without a usable LLM the extractor uses a rule-based fallback (`metadata["fallback"] = True`).
- Modules define `ClaimExtractionError`, `ClaimVerificationError`, `ClaimWriterError`.
- Verification results are cached in the verifier instance.
- HTTP behaviour comes from the Europe PMC and CrossRef clients used.

## Limits and measured figures

`search_limit=5`, `max_evidence_per_claim=3`. No measured figure.

## Tests

`tests/unit/bibliography/` (6 files), `tests/unit/claims/` (6 files), `tests/claims/` (2 files), `tests/mcp/unit/` for the `bib_*` and `ref_resolve_*` tools.

## Known gaps on main

- Without an LLM, `verify_claim` marks any claim with at least one search hit as `SUPPORTED` (`claims/verifier.py:180-184`).
- `claims/cli.py` (`cli_main`, interactive) has no console script.
- mypy errors are ignored for `claims.*` (`pyproject.toml` override).
- `ReferenceResolver` shares its name with a class in `features/fulltext/extensions/reference_resolver.py`.

See ARCHITECTURE.md, section [2.8 Partial or broken on main](../ARCHITECTURE.md#28-partial-or-broken-on-main).
