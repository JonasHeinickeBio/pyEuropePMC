"""Metadata for a systematic-review screening list, run offline.

The HTTP answer is canned, so the script needs no network. Remove the ``patch`` block to
send the same list to Europe PMC.

    python examples/03-article-client/02-batch-metadata.py
"""

import json
from unittest.mock import patch

import requests

from pyeuropepmc import ArticleClient

SCREENING_LIST = ["1000001", "PMC1000002", "10.1000/example.3", "1000004", "not-an-id"]

ANSWER = {
    "hitCount": 3,
    "resultList": {
        "result": [
            {"id": "1000003", "source": "MED", "doi": "10.1000/example.3", "title": "Third"},
            {"id": "1000001", "source": "MED", "pmid": "1000001", "title": "First"},
            {"id": "1000002", "source": "MED", "pmcid": "PMC1000002", "title": "Second"},
        ]
    },
}


def canned_get(*args, **kwargs):
    response = requests.Response()
    response.status_code = 200
    response._content = json.dumps(ANSWER).encode("utf-8")
    return response


def main() -> None:
    with patch.object(requests.Session, "get", canned_get):
        with ArticleClient(rate_limit_delay=0) as client:
            batch = client.get_article_details_batch(SCREENING_LIST)

    for item in batch.items:
        detail = item.record["title"] if item.record else item.error or ""
        print(f"{item.identifier:20} {item.status:10} {detail}")

    # Keep these apart in the review log: not_found and invalid need a person to check the
    # reference, failed only needs another run.
    retry = [item.identifier for item in batch.items if item.status == "failed"]
    check = [item.identifier for item in batch.items if item.status in ("not_found", "invalid")]
    print(f"{len(batch.records)} records, check by hand: {check}, run again: {retry}")


if __name__ == "__main__":
    main()
