# ZoteroClient

`ZoteroClient` reads a Zotero library and adds papers to it, using [pyzotero](https://github.com/urschrei/pyzotero).

## Installation

```bash
pip install "pyeuropepmc[zotero]"
```

```python
from pyeuropepmc import ZoteroClient
```

The import also works without the extra; creating a client then raises `ImportError` with the install command.

## Lifecycle

```python
zotero = ZoteroClient(library_id="1234567", api_key="...", library_type="user")
```

| Parameter | Default | Meaning |
|---|---|---|
| `library_id` | `ZOTERO_LIBRARY_ID` | Numeric ID of the user or group library |
| `library_type` | `"user"` | `"user"` or `"group"` |
| `api_key` | `ZOTERO_API_KEY` | Key from the Zotero account settings; `add_paper()` needs write access |
| `local` | `False`, or `True` if `ZOTERO_LOCAL` is `1` or `true` | Use the Zotero desktop app's local API, which is read-only |

Creating a client sends no request. The pyzotero connection is opened by the first call and reused for later ones. There is no `close()` method and the client is not a context manager.

## Methods

| Method | Returns |
|---|---|
| `search(query, limit=25, item_type=None, tag=None, qmode="titleCreatorYear", collection_key=None)` | Item dicts |
| `get_item(item_key)` | One item dict, or `None` |
| `get_collections()` | Collection dicts, each with `key` and `data["name"]` |
| `get_tags(collection_key=None)` | Tag names |
| `get_recent(limit=25)` | Items, newest first |
| `get_bibtex(item_key)` | BibTeX for one key or a list of keys |
| `item_to_reference(item)`, `item_to_bibentry(item)` | `Reference` or `BibEntry` |
| `add_paper(doi=None, title=None, arxiv_id=None, collection_key=None)` | Zotero's write response, or `None` |

Errors from pyzotero in the read methods are passed on to the caller.

## Adding papers and assigning a collection

`add_paper()` looks up the metadata (by DOI, else arXiv ID, else title), creates the item and, with `collection_key`, adds it to that collection.

```mermaid
flowchart TD
    A[add_paper] --> L{local mode?}
    L -- yes --> N[return None]
    L -- no --> R{metadata found?}
    R -- no --> N
    R -- yes --> C[create item]
    C -- error --> N
    C --> K{collection_key and item created?}
    K -- yes --> P[add to collection]
    K -- no --> O[return Zotero response]
    P --> O
    P -- error --> W[log warning]
    W --> O
```

A created item is listed under `response["successful"]["0"]`, a rejected one under `response["failed"]`. `None` means that no item was created. If only the collection step fails, `add_paper()` still returns the write response and logs a warning with the collection key; do not call it again, or the library gets a second copy. The response does not mark this failure. The reason for a `None` is in the log.

```python
from pyeuropepmc import ZoteroClient

zotero = ZoteroClient()
keys = {c["data"]["name"]: c["key"] for c in zotero.get_collections()}
response = zotero.add_paper(doi="10.1038/nature12373", collection_key=keys["To read"])
if response and response.get("successful"):
    print(response["successful"]["0"]["key"])
```

`add_paper()` takes no PMID. Look up the DOI in Europe PMC first:

```python
from pyeuropepmc import SearchClient, ZoteroClient

with SearchClient() as search:
    hit = search.search("EXT_ID:23903748 AND SRC:MED", pageSize=1)["resultList"]["result"][0]

ZoteroClient().add_paper(doi=hit["doi"], collection_key="ABCD2345")
```

Two scripts with error handling are in the repository: [import by DOI](https://github.com/JonasHeinickeBio/pyEuropePMC/blob/main/examples/12-zotero/import_by_doi.py) and [import by PMID](https://github.com/JonasHeinickeBio/pyEuropePMC/blob/main/examples/12-zotero/import_by_pmid.py).
