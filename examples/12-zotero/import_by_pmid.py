"""Add a paper to a Zotero collection by PubMed ID.

``ZoteroClient.add_paper()`` takes no PMID, so the DOI is looked up in Europe PMC
first. Needs the ``zotero`` extra, ``ZOTERO_LIBRARY_ID`` and ``ZOTERO_API_KEY``
(with write access). The collection key is the last part of the collection's URL
on zotero.org. Usage::

    python import_by_pmid.py 23903748 ABCD2345
"""

import sys

from pyeuropepmc import SearchClient, ZoteroClient


def main(pmid: str, collection_key: str) -> str:
    """Create the item in the collection and return its Zotero key."""
    with SearchClient() as search:
        response = search.search(f"EXT_ID:{pmid} AND SRC:MED", pageSize=1)
    hits = response["resultList"]["result"]
    if not hits or not hits[0].get("doi"):
        raise SystemExit(f"Europe PMC has no DOI for PMID {pmid}")
    doi = hits[0]["doi"]

    created = ZoteroClient().add_paper(doi=doi, collection_key=collection_key)
    if not created or not created.get("successful"):
        raise SystemExit(f"Zotero import of PMID {pmid} ({doi}) failed: {created}")

    item_key: str = created["successful"]["0"]["key"]
    print(f"Added PMID {pmid} ({doi}) as item {item_key}")
    return item_key


if __name__ == "__main__":
    main(*sys.argv[1:])
