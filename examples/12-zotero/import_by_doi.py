"""Add a paper to a Zotero collection by DOI.

Needs the ``zotero`` extra, ``ZOTERO_LIBRARY_ID`` and ``ZOTERO_API_KEY`` (with
write access). Usage::

    python import_by_doi.py 10.1038/nature12373 "To read"
"""

import sys

from pyeuropepmc import ZoteroClient


def main(doi: str, collection_name: str) -> str:
    """Create the item in the named collection and return its Zotero key."""
    zotero = ZoteroClient()
    keys = {c["data"]["name"]: c["key"] for c in zotero.get_collections()}
    if collection_name not in keys:
        raise SystemExit(f"No collection named {collection_name!r}; found: {sorted(keys)}")

    response = zotero.add_paper(doi=doi, collection_key=keys[collection_name])
    if not response or not response.get("successful"):
        raise SystemExit(f"Zotero import of {doi} failed: {response}")

    item_key: str = response["successful"]["0"]["key"]
    print(f"Added {doi} to {collection_name!r} as item {item_key}")
    return item_key


if __name__ == "__main__":
    main(*sys.argv[1:])
