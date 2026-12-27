# GrantsClient

`GrantsClient` reads award records from the Europe PMC Grants API
(`https://www.ebi.ac.uk/europepmc/GristAPI/rest/get/`): funder, title, investigators and, with the
`core` result type, abstract, dates and amount. The API covers awards from the Europe PMC funders,
so a grant ID acknowledged in an article may have no record here.

It is separate from metadata enrichment: it returns awards, not article records.

```python
from pyeuropepmc import GrantsClient

with GrantsClient() as grants:
    page = grants.search("title:malaria", agency="Wellcome Trust")
    print(page.hit_count, [g.grant_id for g in page.grants])

    grant = grants.get_grant("081052", agency="Wellcome Trust")
    if grant:
        print(grant.title, grant.amount, grant.currency)
        papers = grants.get_publications(grant, max_results=10)
        print([p["title"] for p in papers])
```

## Constructor

`GrantsClient(rate_limit_delay=1.0, cache_config=None)`. Requests time out after 60 seconds and are
retried like those of the other clients. Caching is off unless you pass a `CacheConfig`.

## Searching

`search(query=None, *, grant_id=None, agency=None, pi=None, page=1, result_type="lite")` returns a
`GrantSearchResult` with `hit_count`, `page` and `grants`.

`search_all()` takes the same criteria, plus `max_results`, and pages through the results.

| Argument | API field | Meaning |
|---|---|---|
| `query` | any | Free text or a fielded query such as `title:malaria`, `abstract:malaria` or `aff:Oxford`; sent as written |
| `grant_id` | `gid` | Grant identifier |
| `agency` | `ga` | Exact funder name: `"Wellcome Trust"` matches, `"Wellcome"` does not |
| `pi` | `pi` | Family name, optionally followed by initials: `"Osrin D"` |

The criteria are combined with AND. The filter values cannot contain double quotes. The API does
not report errors in a query: an unknown field or a form it cannot read gives no results. In
particular, do not put parentheses around an `OR` group that is combined with other terms; group
the values inside one field instead, as in `title:(malaria OR dengue)`.

A page holds 25 API records and the size cannot be changed. The API returns one record per
investigator and grant. The client merges records of the same funder and grant ID into one `Grant`,
so a page can hold fewer than 25 grants, `hit_count` can exceed the number of grants, and a grant
can be split across two pages of `search()`. `search_all()` merges across pages.

## One grant

`get_grant(grant_id, agency=None)` returns a `Grant` with the `core` fields, or `None` if there is
no record. If two funders use the same identifier it raises `ValidationError`; pass `agency`.

## Publications of an award

`get_publications(grant, agency=None, *, max_results=None, search_client=None, **search_kwargs)`
searches Europe PMC articles for `GRANT_ID` and `GRANT_AGENCY` with
[`SearchClient.search_all()`](search-client.md) and returns its article records, or an empty list.

`grant` is a `Grant` or an ID string. With a `Grant`, its aliases are searched too (`get_grant()`
fills them in) and `funder_search_name` is used as the agency, because article search can spell a
funder differently from the Grants API. With a string, pass `agency` in the article-search spelling
or leave it out to search the ID alone, which can match other funders' awards.

## Records

`Grant` has `grant_id`, `funder`, `funder_search_name`, `title`, `doi`, `investigators`, and, for
`core` results, `aliases`, `abstract`, `grant_type`, `stream`, `start_date`, `end_date`, `amount`
and `currency`. Fields the funder did not supply are `None` or empty.

`Investigator` has `family_name`, `given_name`, `initials`, `title`, `orcid` (`core` results) and
`institution`.

## Errors

| Exception | When |
|---|---|
| `ValidationError` | No criterion, an invalid argument, or an ambiguous `get_grant()` |
| `APIClientError` | The request to the Grants API fails |
| `ParsingError` | The response is not JSON or lacks the expected fields |
| `SearchError` | The article search in `get_publications()` fails |
