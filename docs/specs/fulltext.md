# Full text

Status: as built (main d90f3da1)

Source paths (under `src/pyeuropepmc/features/`): `fulltext/fulltext_client.py`, `fulltext/oa_pdf.py`, `fulltext/pdf_result.py`, `fulltext/xml_strategies.py`, `fulltext/fulltext_parser.py`, `fulltext/parsers/`, `fulltext/converters/`, `fulltext/config/`, `fulltext/utils/`, `fulltext/extensions/`, `fulltext/jats_normalizer.py`, `fulltext/figures.py`, `fulltext/rhetorical.py`, `fulltext/index.py`, `literature/ftp_downloader.py`

Back to [ARCHITECTURE.md](../ARCHITECTURE.md) and the [spec index](README.md).

## Purpose

Download of open-access full text (XML, PDF, HTML), bulk archives, parsing of JATS XML into metadata, sections, tables, figures and references, and a local SQLite FTS5 index.

## Public interface

### FullTextClient (`fulltext_client.py:454`, subclass of `core.base.BaseAPIClient`)

```python
def __init__(self, rate_limit_delay: float = 1.0, enable_cache: bool = True,
             cache_dir: str | Path | None = None, cache_max_age_days: int = 30,
             verify_cached_files: bool = True, cache_config: CacheConfig | None = None,
             email: str | None = None) -> None

def download_xml_by_pmcid(self, pmcid: str, output_path: str | Path | None = None,
    rate_limiter: RateLimiter | None = None, doi: str | None = None,
    extra_strategies: bool = True) -> Path
def download_xml_by_pmcid_bulk(self, pmcid: str, output_path: str | Path | None = None) -> Path
def download_pdf_by_pmcid(self, pmcid: str, output_path: str | Path | None = None,
    rate_limiter: RateLimiter | None = None, doi: str | None = None,
    max_bytes: int | None = None, open_access: bool | None = None) -> Path | None
def download_pdf_with_provenance(...)   # same parameters -> PdfResult | None
def download_pdf_by_doi(self, doi: str, output_path: str | Path, max_bytes: int | None = None,
    skip: tuple[str, ...] = ()) -> PdfResult | None
def download_html_by_pmcid(self, pmcid: str, output_path: str | Path | None = None,
    rate_limiter: RateLimiter | None = None) -> Path | None
def get_html_article_url(self, pmcid: str, medid: str | None = None) -> str
def get_fulltext_content(self, pmcid: str, format_type: str = "xml") -> str
def check_fulltext_availability(self, pmcid: str) -> dict[str, bool]
def download_fulltext_batch(self, pmcids: list[str], format_type: str = "pdf",
    output_dir: str | Path | None = None, skip_errors: bool = True,
    progress_callback: Callable[[ProgressInfo], None] | None = None,
    progress_update_interval: float = 1.0) -> dict[str, Path | None]
def download_fulltext_batch_parallel(self, pmcids: list[str], format_type: str = "pdf",
    output_dir: str | Path | None = None, skip_errors: bool = True,
    max_workers: int | None = None, show_progress: bool = True,
    verbose: bool = False) -> dict[str, Path | None]
def search_and_download_fulltext(self, query: str, format_type: str = "pdf",
    max_results: int = 10, output_dir: str | Path | None = None,
    only_available: bool = True) -> dict[str, Path | None]
def analyze_download(self, pmcid: str, output_dir: str | Path | None = None,
    run_all_strategies: bool = False) -> DownloadReport
def clear_cache(self, format_type: str | None = None, max_age_days: int | None = None) -> int
# also: get_cache_stats, get_file_cache_health, get_api_cache_stats, get_api_cache_health,
# clear_api_cache, invalidate_fulltext_cache(pmcid=None), export_results, close
```

Helper classes in the same module: `ProgressInfo`, `DownloadReport`, `RateLimiter(worker_id, max_requests_per_second=1.0)`; function `looks_like_jats_xml(text) -> bool`.

### Other download modules

```python
# oa_pdf.py
def download_pdf_by_doi(doi: str, output_path: str | Path, email: str | None = None,
    max_bytes: int | None = None, skip: tuple[str, ...] = ()) -> PdfResult | None
def fetch_pdf(url: str, output_path: Path, max_bytes: int | None = None) -> bool
def is_public_url(url: str) -> bool
# pdf_result.py (frozen dataclass)
PdfResult(path, source, url=None, license=None, md5_verified=False, from_cache=False)
# xml_strategies.py
def register_strategy(name: str, strategy: XmlFetchStrategy, *, replace: bool = False) -> None
def default_strategies(names: list[str] | None = None) -> list[tuple[str, XmlFetchStrategy]]
def run_strategies(ctx: FetchContext, names: list[str] | None = None) -> tuple[str | None, str | None]
# DEFAULT_ORDER = ["pmc_oa_service", "ncbi_efetch", "bioc_pmc", "doi_negotiation", "biorxiv"]

# literature/ftp_downloader.py, FTPDownloader(BaseAPIClient), HTTPS directory listing
def __init__(self, rate_limit_delay: float = 1.0)
def get_available_directories(self) -> list[str]
def get_zip_files_in_directory(self, directory: str) -> list[dict[str, str | int]]
def query_pmcids_in_ftp(self, pmcids: list[str], max_directories: int = 100) -> dict[str, dict | None]
def download_pdf_zip(self, zip_info: dict[str, str | int], output_dir: str | Path) -> Path
def extract_pdf_from_zip(self, zip_path: Path, extract_dir: str | Path, keep_zip: bool = True) -> list[Path]
def bulk_download_and_extract(self, pmcids: list[str], output_dir: str | Path,
    extract_pdfs: bool = True, keep_zips: bool = False, max_concurrent: int = 3) -> dict[str, dict]
```

### Parser, normalizer, index

```python
class FullTextXMLParser:                                   # fulltext_parser.py:77
    def __init__(self, xml_content: str | ET.Element | None = None,
                 config: ElementPatterns | None = None)
    parse(xml_content) -> ET.Element
    extract_metadata() / extract_authors() / extract_authors_detailed() / extract_affiliations()
    extract_pub_date() / extract_keywords() / extract_funding() / extract_license()
    extract_publisher() / extract_article_categories()
    extract_references() / extract_tables() / extract_figures()
    get_full_text_sections() / get_full_text_sections_structured()
    to_plaintext() -> str / to_markdown() -> str
    detect_schema() / list_element_types() / validate_schema_coverage()
    extract_elements_by_patterns(patterns, return_type="text", first_only=False, get_attribute=None)

class JATSNormalizer:                                      # jats_normalizer.py:416
    def __init__(self, **kwargs: bool)
    normalize_xml(xml_content) -> dict / normalize_text(...) -> str / normalize_sections(...) -> list
def classify_section(heading: str) -> str

class FullTextIndex:                                       # index.py:199
    def __init__(self, db_path: str | None = None, create: bool = True)
    add(entry) -> int / add_many(entries) -> int / update(entry) -> bool / delete(rowid) -> bool
    clear() / close()
    search(query: str, limit: int = 25, offset: int = 0, highlighted: bool = True) -> list[SearchResult]
    count(query=None) / get(rowid) / get_by_doi(doi) / get_by_pmid(pmid) / stats()
def create_index(db_path: str | None = None) -> FullTextIndex
def open_index(db_path: str | None = None) -> FullTextIndex
```

Further modules: `figures.py` (`FigureExtractor`, `FigureInfo`), `rhetorical.py` (`RhetoricalHighlighter`, sentence role tagging), `extensions/` (content blocks, batch processor, image fetcher, JATS4R, local processing, MathML, peer review, reference resolver, LinkML models). Their signatures are not listed here.

## Inputs and outputs

- PMC ids are accepted with or without the `PMC` prefix and must be digits.
- Default output paths: `PMC{id}.xml` / `PMC{id}.pdf` in the working directory.
- File cache (on by default): `<tempdir>/pyeuropepmc_cache/{pdf,xml,html}/PMC{id}.{ext}`, or under `cache_dir`; PDF origin records in `pdf-provenance/PMC{id}.json` (`sha256, source, url, license, md5_verified`). Separate from the API response cache (`cache_config`, off by default).
- Index entry fields (`IndexEntry`): `title, abstract, full_text, authors, journal, doi, pmid, pmcid, source, source_id, year, citation_count, metadata`. Default database `~/.pyeuropepmc/fts_index.db`; `":memory:"` allowed.

### Fallback order

XML (`download_xml_by_pmcid`); the winner is stored in `last_xml_source`:

1. file cache
2. `europepmc_rest` (`PMC{id}/fullTextXML`)
3. `europepmc_ftp_bulk` (`ftp.ebi.ac.uk/pub/databases/pmc/oa/`)
4. `europepmc_fulltext_repo`
5. the `xml_strategies` chain (unless `extra_strategies=False`)
6. `unpaywall` (needs a contact e-mail)

PDF (`download_pdf_with_provenance`): file cache, then `europepmc_render`, `europepmc_backend`, `pmc_open_data` (`pmc-oa-opendata.s3.amazonaws.com`), `europepmc_ftp_zip`, `unpaywall`. `pmc_open_data` and `europepmc_ftp_zip` are skipped when `open_access=False`.

PDF by DOI: `arxiv`, `unpaywall`, `openalex`, `semantic_scholar` (`oa_pdf.py:42`); a failing source is skipped.

## Invariants and error behaviour

| Situation | Behaviour |
|---|---|
| Empty / non-numeric PMC id | `FullTextError(FULL001 / FULL002)` |
| No XML source succeeds | `FullTextError(FULL003)` |
| No PDF source succeeds | `None` |
| `get_fulltext_content` format not `xml`/`html` | `FullTextError` |
| Unknown URL format type | `FullTextError(FULL011)` |
| Closed client in availability check or HTML download | `FullTextError(FULL007)` |
| XML cannot be written | `FullTextError(FULL009)` |
| Empty parser input | `ParsingError(PARSE003)`; XML goes through `parse_xml` |
| FTP listing or download failure | `FullTextError(FULL005)`; bad `zip_info` raises `TypeError` |

- Retries, timeout 15 s and delay 1.0 s from the base client; availability `HEAD`/`GET` for PDF and HTML use 5 s (`fulltext_client.py:1132,1148`).
- A Cloudflare challenge on a PDF host skips that host for `CHALLENGE_COOLDOWN_SECONDS = 600` (class-wide, `fulltext_client.py:491`).
- DOI PDF links: `MAX_REDIRECTS = 5`, `API_TIMEOUT = (5, 20)`, `FETCH_TIMEOUT = (8, 60)`; every redirect target is checked with `is_public_url`; the body must start with `%PDF` and respect `max_bytes`.
- Cached files are rejected when empty or older than `cache_max_age_days`; format checks apply when `verify_cached_files`.
- Parallel batch: `max_workers` is `min(cpu_count, 8)` by default and clamped to 1..8; each worker has a `RateLimiter` of 1 request per second.
- `max_bytes=None` by default.

## Limits and measured figures

No measured figure.

## Tests

`tests/features/fulltext/unit/`, `real_data/`, `parsers/`, `converters/`, `utils/`, `functional/` (marked `functional`), `tests/parser/`, `tests/extensions/`, `tests/ftp_downloader/`, `tests/test_parallel_download.py`, `tests/test_flexible_parsing.py`, `tests/security/test_hostile_xml.py`. PDF and XML fixtures in `tests/fixtures/fulltext_downloads/` are stored with Git LFS.

## Known gaps on main

- Nothing in the package writes to `FullTextIndex` (`add`/`add_many` have no caller); the index must be filled from Python code.
- `extensions/linkml_models.py` is imported only by tests, and several names (`ContentBlock`, `StructuredSection`, `AssetRef`) exist both there and in hand-written modules.
- Class name `ReferenceResolver` is used both in `extensions/reference_resolver.py:83` and `bibliography/reference.py:71`.
- File cache and API cache are two separate mechanisms with different switches.

See ARCHITECTURE.md, section [2.8 Partial or broken on main](../ARCHITECTURE.md#28-partial-or-broken-on-main).
