# Bibliography

`pyeuropepmc.features.bibliography` reads, writes and converts references, resolves identifiers and reads Zotero libraries.

```python
from pyeuropepmc.features.bibliography import (
    BibtexManager,
    CitationConverter,
    Reference,
    ReferenceResolver,
    ZoteroClient,
)
```

| Part | Needs |
|---|---|
| Models, `ReferenceResolver`, RIS and CSL-JSON conversion | base install |
| `BibtexManager` and any BibTeX reading or writing | `pip install "pyeuropepmc[bibliography]"` |
| `ZoteroClient` | `pip install "pyeuropepmc[zotero]"` |

To follow citations between papers, see [Citation graph walking](../features/citation-walking.md).

## Data models

| Class | Content |
|---|---|
| `Reference` | One reference: `title`, `authors`, `year`, `journal`, `volume`, `issue`, `pages`, `doi`, `pmid`, `pmcid`, `arxiv_id`, `isbn`, `publisher`, `url`, `abstract`, `entry_type`, `source`, `extra`. Methods `to_bib_entry(citation_key=None)` and `to_dict()` |
| `BibEntry` | One BibTeX entry: `entry_type`, `citation_key`, `fields` |
| `BibLibrary` | `entries` and `parse_errors`; methods `add()`, `remove()`, `filter()`, `to_dict()`, `from_dict()` |

## BibtexManager

`BibtexManager(prefer_v2=True)`

| Method | Returns |
|---|---|
| `parse_string(content)`, `parse_file(path)` | `BibLibrary` |
| `write_string(library)` | `str` |
| `write_file(library, path)` | `Path` |
| `validate(library)` | `list[dict]` with `severity`, `message`, `entry_key` |
| `merge(libraries, deduplicate_by="doi")` | `BibLibrary`; entries with a repeated citation key are dropped too |
| `enrich_entries(library, resolve_doi=True)` | `BibLibrary` with missing titles and authors filled from CrossRef (network) |

Without `bibtexparser`, parsing and writing raise `ImportError` with the install command.

## CitationConverter

| Method | Returns |
|---|---|
| `to_bibtex(source)` | `str`, from a `Reference`, `BibEntry` or `BibLibrary` |
| `to_ris(source)` | `str`, from a `Reference` or `BibEntry` |
| `to_csl_json(source)` | `dict`, from a `Reference` or `BibEntry` |
| `from_bibtex(text)` | `BibLibrary` |
| `from_ris(text)`, `from_csl_json(data)` | `Reference` |
| `detect_format(text)` | `"bibtex"`, `"ris"` or `"csl-json"`; unrecognised text gives `"bibtex"` |
| `convert(source_text, target_format, input_format=None)` | `str`; for BibTeX input only the first entry is converted |

## Example

This runs offline and needs only the base install:

```python
from pyeuropepmc.features.bibliography import CitationConverter, Reference

converter = CitationConverter()
reference = Reference(
    title="Array programming with NumPy",
    authors=["Harris, Charles R.", "Millman, K. Jarrod"],
    year=2020,
    journal="Nature",
    doi="10.1038/s41586-020-2649-2",
)

print(converter.to_ris(reference))
print(converter.to_csl_json(reference)["author"][0])  # {'family': 'Harris', 'given': 'Charles R.'}
```

With the `bibliography` extra:

```python
from pyeuropepmc.features.bibliography import BibtexManager

manager = BibtexManager()
library = manager.parse_string("@article{harris2020, title = {Array programming with NumPy}}")
for issue in manager.validate(library):
    print(issue["severity"], issue["message"])  # warning Missing author, warning Missing year
print(manager.write_string(library))
```

## ReferenceResolver

`ReferenceResolver(crossref_email=None)`

| Method | Returns |
|---|---|
| `resolve(identifier)` | `Reference` or `None`; detects DOI, PMID, PMCID, arXiv ID or ISBN and logs failures |
| `resolve_doi()`, `resolve_pmid()`, `resolve_pmcid()`, `resolve_arxiv()`, `resolve_isbn()` | `Reference` or `None`; request errors can be raised |
| `resolve_many(identifiers)` | `list[Reference]`; unresolved identifiers are left out |
| `search_by_title(title, limit=5, source="crossref")` | `list[Reference]`; `source` is `"crossref"` or `"pmc"` |

```python
# Needs network access.
from pyeuropepmc.features.bibliography import ReferenceResolver

reference = ReferenceResolver(crossref_email="you@example.org").resolve("10.1038/s41586-020-2649-2")
if reference:
    print(reference.title, reference.journal)
```

Known limitations in version 4.8.2: only DOI lookup through CrossRef returns data, and it leaves `year` and `pages` empty. Lookups through Europe PMC (PMID, PMCID, `source="pmc"`) return nothing, and `search_by_title()` with the default `source="crossref"` raises `AttributeError`.

## ZoteroClient

`ZoteroClient(library_id=None, library_type="user", api_key=None, local=False)`

`library_id`, `api_key` and `local` fall back to `ZOTERO_LIBRARY_ID`, `ZOTERO_API_KEY` and `ZOTERO_LOCAL`. Without `pyzotero` the constructor raises `ImportError`. `local=True` reads the running Zotero application and needs no key.

| Method | Returns |
|---|---|
| `search(query=None, limit=25, item_type=None, tag=None, qmode="titleCreatorYear", collection_key=None)` | `list[dict]` of Zotero items; with `collection_key` the collection's items are returned and the other filters are only passed as request parameters |
| `get_item(item_key)` | `dict` or `None` |
| `get_collections()`, `get_recent(limit=25)` | `list[dict]` |
| `get_tags(collection_key=None)` | `list[str]` |
| `get_bibtex(item_key)` | `str` |
| `item_to_reference(item)`, `item_to_bibentry(item, citation_key=None)` | `Reference`, `BibEntry` |
| `add_paper(doi=None, title=None, arxiv_id=None, collection_key=None)` | `dict` or `None`; writes to the library |

```python
# Needs a Zotero library and network access (or a running Zotero with local=True).
from pyeuropepmc.features.bibliography import ZoteroClient

zotero = ZoteroClient()
for item in zotero.search("NumPy", limit=5):
    print(zotero.item_to_reference(item).title)
```

Errors from the Zotero API are raised by `pyzotero`; its handling of rate limits applies.
