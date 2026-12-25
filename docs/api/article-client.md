# ArticleClient API reference

`ArticleClient` reads the resources Europe PMC keeps for a single article: its metadata, the records that cite it, its reference list, database cross-references, lab and data links, and supplementary files.

```python
from pyeuropepmc import ArticleClient
```

The class is defined in `pyeuropepmc.features.literature.article`.

## Identifying an article

Every method except `get_supplementary_files()` takes a `source` and an `article_id`, the `source` and `id` values of a search result:

| `source` | Records | Example `article_id` |
|---|---|---|
| `MED` | PubMed/MEDLINE | `"39709209"` |
| `PMC` | PubMed Central | `"PMC3258128"` |
| `PPR` | Preprints | `"PPR123456"` |
| `AGR`, `CBA`, `CTX`, `ETH`, `HIR`, `NBK`, `PAT` | Agricola, Chinese Biological Abstracts, CiteXplore, EThOS theses, NHS Evidence, Europe PMC Bookshelf, biological patents | |

The client only checks that `source` is a three-letter string and that `article_id` is a non-empty string.

## Constructor

`ArticleClient(rate_limit_delay=1.0, cache_config=None)`

| Parameter | Type | Default | Description |
|---|---|---|---|
| `rate_limit_delay` | `float` | `1.0` | Seconds to wait after each request |
| `cache_config` | `CacheConfig` or `None` | `None` | Response cache settings; `None` disables caching |

The client can be used as a context manager; otherwise call `close()`.

## Methods

| Method | Endpoint | Returns |
|---|---|---|
| `get_article_details(source, article_id, result_type="core", format="json", **kwargs)` | `article/{source}/{id}` | `dict` |
| [`get_article_details_batch(identifiers, result_type="core")`](#get_article_details_batch) | `search` | `BatchArticleResult` |
| `get_citations(source, article_id, page=1, page_size=25, format="json", callback=None, **kwargs)` | `{source}/{id}/citations` | `dict` |
| `get_references(source, article_id, page=1, page_size=25, format="json", callback=None, **kwargs)` | `{source}/{id}/references` | `dict` |
| `get_citation_count(source, article_id, **kwargs)` | `{source}/{id}/citations` | `int` |
| `get_reference_count(source, article_id, **kwargs)` | `{source}/{id}/references` | `int` |
| `get_related_articles(source, article_id, basis="auto", match="any", max_terms=3, terms=None, page_size=25, cursor_mark="*", result_type="lite", sort="", **kwargs)` | `search` | `dict` |
| `get_database_links(source, article_id, page=1, page_size=25, format="json", callback=None, **kwargs)` | `{source}/{id}/databaseLinks` | `dict` |
| `get_lab_links(source, article_id, provider_id=None, format="json", callback=None, **kwargs)` | `{source}/{id}/labsLinks` | `dict` |
| `get_data_links(source, article_id, format="json", callback=None, **kwargs)` | `{source}/{id}/datalinks` | `dict` |
| `get_supplementary_files(article_id, include_inline_image=True, **kwargs)` | `{id}/supplementaryFiles` | `bytes` |
| `export_results(results, format="dataframe", path=None, **kwargs)` | | Same as [`SearchClient.export_results()`](search-client.md#export_results) |
| `get_cache_stats()`, `get_cache_health()`, `clear_cache()`, `invalidate_article_cache(source=None, article_id=None)` | | Cache management |
| `close()` | | Release the HTTP session and the cache |

Extra keyword arguments are added to the request as query-string parameters.

A failed request raises `APIClientError` with the code of the failure: `HTTP404`, `HTTP403`, `HTTP500` or `RATE429` for those HTTP statuses, `NET001` for a network error or another status, and `FULL007` after `close()`.

### Common parameters

| Parameter | Type | Default | Description |
|---|---|---|---|
| `page` | `int` | `1` | Page number, starting at 1 |
| `page_size` | `int` | `25` | Records per page, 1 to 1000 |
| `format` | `str` | `"json"` | `"json"` returns the parsed response. `"xml"` (and `"dc"` for `get_article_details()`) returns the body as text in `{"xml_response": <text>}` or `{"dc_response": <text>}`; the methods that cache JSON responses cache these too |
| `callback` | `str` or `None` | `None` | JSONP function name; the method then returns `{"jsonp_response": <text>}` and skips the cache. Requires `format="json"` |

### get_article_details

Returns `{"version", "hitCount", "request", "result"}`, where `result` is the article record. `result_type` is `"idlist"`, `"lite"` or `"core"` (default); `core` records carry the abstract, author list, MeSH headings and grants, as described under [Result types](../features/search/README.md#result-types).

### get_article_details_batch

Looks up many articles at once, for example the records of a systematic-review screening list. `identifiers` is a list of PMIDs, PMCIDs and DOIs, which may be mixed. Bare digits are read as a PMID (`MED`), and a DOI may carry a `doi:` or `https://doi.org/` prefix. `result_type` is `"core"` (default) or `"lite"`.

```mermaid
flowchart TD
    A[identifiers] --> B{PMID, PMCID or DOI?}
    B -- no --> I[invalid]
    B -- yes, distinct --> C{record cached?}
    C -- yes --> F[found]
    C -- no --> D[search request per 50 identifiers, all result pages]
    D -- request fails --> E[failed]
    D -- record returned --> F
    D -- no record --> N[not_found]
```

The result has one `BatchArticleItem` per input in `items`, in input order; a repeated identifier gets an item each time but is requested once. `records` lists the records that were found and `failures` the items without one.

| Field | Content |
|---|---|
| `identifier` | The input as given |
| `kind` | `"pmid"`, `"pmcid"`, `"doi"` or `"invalid"` |
| `status` | `"found"`, `"not_found"` (Europe PMC returned no record), `"invalid"` (nothing was sent) or `"failed"` (the request failed, so the record may exist) |
| `record` | The Europe PMC record when `status` is `"found"`, else `None` |
| `error` | The reason when `status` is `"invalid"` or `"failed"`, else `None` |

A request that fails after the usual retries (including `429` with `Retry-After`) does not raise: the identifiers of that group are `"failed"` and the other groups are still requested. `rate_limit_delay` applies after every request. When one DOI names several records, such as a preprint and its published version, the `MED` record is preferred, then `PMC`. With the cache enabled, found records are cached per identifier and `invalidate_article_cache()` removes them (use source `"DOI"` for an identifier given as a DOI); other outcomes are not cached.

The group size of 50 keeps the request URL short. It is the client's choice, not a documented Europe PMC limit.

```python
from pyeuropepmc import ArticleClient

screening_list = ["23087375", "PMC3258128", "10.1038/nature12373", "not-an-id"]

with ArticleClient() as client:
    batch = client.get_article_details_batch(screening_list)

for item in batch.items:
    title = item.record["title"] if item.record else item.error or ""
    print(item.identifier, item.status, title)

retry = [item.identifier for item in batch.items if item.status == "failed"]
```

[`examples/03-article-client/02-batch-metadata.py`](../../examples/03-article-client/02-batch-metadata.py) runs the same steps without network access.

### get_citations and get_references

`get_citations()` returns `{"version", "hitCount", "request", "citationList": {"citation": [...]}}`. `get_references()` returns the same outer keys with `"referenceList": {"reference": [...]}`. `hitCount` is the total across all pages. Each item describes one publication, with keys such as `id`, `source`, `citationType`, `title`, `authorString`, `journalAbbreviation`, `pubYear`, `volume`, `issue` and `pageInfo`; citation items also carry `citedByCount`, and reference items `citedOrder` and `match`.

`get_citation_count()` and `get_reference_count()` request one record and return `hitCount` as an `int` (0 if it cannot be read).

When a response has `hitCount` 0, the client emits a `UserWarning`.

### get_related_articles

Finds articles on the same subject as the given one. Europe PMC's REST API has no "similar articles" endpoint, so the method builds a search from what the article is indexed with and leaves the article itself out. It reads the article's `core` record (a cached `get_article_details()` call) and takes, up to `max_terms`, its MeSH headings, major topics first and without the headings that nearly every article carries (`Humans`, `Animals`, `Male`, `Female`, age groups, `Mice`, `Rats` and a few more). The query for PMID 23087375 is, for example:

```text
MESH:("Mutation" OR "Mitochondria" OR "DNA, Mitochondrial") AND NOT (EXT_ID:23087375 AND SRC:MED)
```

| Parameter | Default | Description |
|---|---|---|
| `basis` | `"auto"` | `"mesh"` uses MeSH headings, `"keywords"` the author keywords, `"auto"` MeSH headings and, when the article has none, its keywords |
| `match` | `"any"` | `"any"` finds articles that share at least one term, best matches first; `"all"` only those that carry every term |
| `max_terms` | `3` | Number of terms, 1 to 10 |
| `terms` | `None` | Search these terms instead of reading them from the article (as MeSH headings, or keywords with `basis="keywords"`). This saves the request for the article when fetching the next pages |
| `page_size`, `cursor_mark`, `result_type`, `sort` | `25`, `"*"`, `"lite"`, `""` | As for [`SearchClient.search()`](search-client.md#search); `result_type` is `"lite"`, `"core"` or `"idlist"` |

It returns `{"query", "terms", "hitCount", "nextCursorMark", "results"}`. `results` holds the records as [`SearchClient.search_and_parse()`](search-client.md#search_and_parse) returns them. Pass `terms` and `nextCursorMark` of one response to the next call to get the next page. When the article has no usable terms, `terms` is empty, `query` is `None`, `results` is empty and no search is made; a failed request raises `APIClientError`.

```python
from pyeuropepmc import ArticleClient

with ArticleClient() as client:
    page = client.get_related_articles("MED", "23087375", page_size=10)
    print(page["terms"], page["hitCount"])
    for record in page["results"]:
        print(record["id"], record["title"])

    more = client.get_related_articles(
        "MED", "23087375", terms=page["terms"], cursor_mark=page["nextCursorMark"], page_size=10
    )
```

The result is a ranking by shared subject headings, not Europe PMC's own "similar articles" list, which the REST API does not expose.

### get_database_links, get_lab_links and get_data_links

`get_database_links()` returns the biological database records that cite the article under `dbCrossReferenceList`. `get_lab_links()` returns external links added by third-party providers; pass `provider_id` to restrict it to one provider. `get_data_links()` returns the article's data-literature links in Scholix format.

### get_supplementary_files

Downloads the supplementary material of an open-access article as a ZIP archive and returns its bytes. `article_id` is the PMC ID, for example `"PMC3258128"`. `include_inline_image=False` leaves inline images out of the archive. A missing archive raises `APIClientError` (`HTTP404`).

## Examples

### Details, citations and references

```python
from pyeuropepmc import ArticleClient

with ArticleClient() as client:
    details = client.get_article_details("MED", "39709209")
    print(details["result"]["title"])

    citations = client.get_citations("MED", "39709209", page_size=100)
    print(f"Cited by {citations['hitCount']} records")
    for item in citations.get("citationList", {}).get("citation", []):
        print(f"  {item['source']}:{item['id']} {item.get('title')}")

    references = client.get_references("MED", "39709209")
    for item in references.get("referenceList", {}).get("reference", []):
        print(f"  {item.get('title')}")
```

### Collect every citing record

```python
from pyeuropepmc import ArticleClient

citing = []
with ArticleClient() as client:
    total = client.get_citation_count("MED", "39709209")
    page = 1
    while len(citing) < total:
        response = client.get_citations("MED", "39709209", page=page, page_size=1000)
        batch = response.get("citationList", {}).get("citation", [])
        if not batch:
            break
        citing.extend(batch)
        page += 1

print(f"{len(citing)} of {total} citing records")
```

### Save supplementary files

```python
from pathlib import Path

from pyeuropepmc import ArticleClient

with ArticleClient() as client:
    archive = client.get_supplementary_files("PMC3258128")

Path("PMC3258128_supplementary.zip").write_bytes(archive)
```

## Caching

With `cache_config=CacheConfig(enabled=True)`, the responses of `get_article_details()`, `get_citations()` and `get_references()` and the records found by `get_article_details_batch()` are cached, each under a key made from every parameter of the request, so a call with another `sort`, `cursorMark` or other extra parameter is a separate entry. A request with a JSONP `callback` is never cached. Database, lab and data links and supplementary files are always fetched. `invalidate_article_cache(source=None, article_id=None)` removes cached entries for one article, for one source, or all entries when called without arguments, and returns the number removed. See [Caching](../features/caching/README.md).

```python
from pyeuropepmc import ArticleClient, CacheConfig

with ArticleClient(cache_config=CacheConfig(enabled=True)) as client:
    client.get_citations("MED", "39709209")
    client.get_citations("MED", "39709209")  # served from the cache
    removed = client.invalidate_article_cache(source="MED", article_id="39709209")
```

## Errors

| Exception | Raised when |
|---|---|
| `ValidationError` | An argument is invalid: `source` not three letters, empty `article_id`, `page` below 1, `page_size` outside 1 to 1000, an unknown `result_type` or `format`, `callback` with a non-JSON format, or (for `get_related_articles()`) an unknown `basis` or `match`, or `max_terms` outside 1 to 10 |
| `APIClientError` | The request fails or the response is not JSON |

`APIClientError` is exported by `pyeuropepmc`; `ValidationError` is imported from `pyeuropepmc.core.exceptions`. Both derive from `PyEuropePMCError`.

```python
from pyeuropepmc import APIClientError, ArticleClient
from pyeuropepmc.core.exceptions import ValidationError

with ArticleClient() as client:
    try:
        client.get_citations("MEDLINE", "39709209")
    except ValidationError as error:
        print(f"Invalid argument: {error}")
    except APIClientError as error:
        print(f"Request failed: {error}")
```

## Related pages

- [SearchClient](search-client.md) finds articles and their `source` and `id`
- [FullTextClient](fulltext-client.md) downloads full-text XML and PDF
