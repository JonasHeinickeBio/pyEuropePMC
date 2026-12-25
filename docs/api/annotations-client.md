# AnnotationsClient

`AnnotationsClient` reads the text-mined annotations (genes, diseases, chemicals, sentences) of the [Europe PMC Annotations API](https://europepmc.org/AnnotationsApi). It is part of the base install. The [annotations skill card](../guides/skills/annotations.md) has a shorter recipe.

```python
from pyeuropepmc import AnnotationsClient
```

## Constructor

`AnnotationsClient(rate_limit_delay=1.0, cache_config=None)`

| Parameter | Type | Default | Meaning |
|---|---|---|---|
| `rate_limit_delay` | `float` | `1.0` | Seconds to wait after each request |
| `cache_config` | `CacheConfig` or `None` | `None` | Response cache; off when `None`. See [Caching](../features/caching/README.md) |

Use it as a context manager, or call `close()`. A closed client raises `APIClientError` with code `FULL007`.

## Methods

| Method | Returns annotations for |
|---|---|
| `get_annotations_by_article_ids(article_ids, section=None, provider=None, annotation_type=None, format="JSON-LD")` | the listed articles |
| `get_annotations_by_entity(entity_id, entity_type=None, provider=None, section=None, page=1, page_size=8, format="JSON-LD", cursor_mark=None)` | articles that mention an entity |
| `get_annotations_by_provider(provider, article_ids=None, section=None, annotation_type=None, format="JSON-LD")` | one annotation provider |

- Article IDs are written `SOURCE:ID`, for example `MED:32791984` or `PMC:3359311`. `get_annotations_by_article_ids()` also turns `PMC3359311` into `PMC:3359311`; `get_annotations_by_provider()` sends IDs as given.
- `section` is `"abstract"`, `"fulltext"`, `"all"` or `None`.
- `format` is `"JSON-LD"`, `"JSON"` or `"XML"`. The method reads the response as JSON, so `"XML"` ends in `APIClientError` when the server answers with XML.
- `page_size` is 1 to 8. `page` is checked but not sent; page through results with `cursor_mark`.
- The docstring of `get_annotations_by_entity()` records that in October 2026 the API returned the same articles whatever `type`, `provider` and `section` were sent, so filter the returned annotations yourself.

Cache methods: `clear_cache()`, `get_cache_stats()`, `get_cache_health()` and `invalidate_annotations_cache(pattern="*:annotations_*")`.

## Return value

All three methods return a `dict`:

| Key | Content |
|---|---|
| `raw` | The response as the API sent it |
| `annotations` | Present when the response is a list (by article ID) or has an `annotations` key |
| `entities`, `sentences`, `relationships`, `metadata` | Copied from the response; empty for a list response |
| `valid` | `False` when the response was neither a list nor an object |

For entity queries the response is an object, and its records are under `raw["articles"]`, with the cursor of the next page in `raw["nextCursorMark"]` (`-1.0` on the last page).

`parse_annotations()` turns a response that has `annotations` into lists of entities, sentences and relationships.

## Examples

```python
# Needs network access.
from pyeuropepmc import AnnotationsClient, parse_annotations

with AnnotationsClient() as client:
    response = client.get_annotations_by_article_ids(["PMC3359311"], section="abstract", format="JSON")
    parsed = parse_annotations(response)
    for entity in parsed["entities"][:10]:
        print(entity["type"], entity["name"])
```

Page through the articles that mention an entity:

```python
# Needs network access.
from pyeuropepmc import AnnotationsClient

with AnnotationsClient() as client:
    cursor = None
    for _ in range(3):
        page = client.get_annotations_by_entity("CHEBI:16236", format="JSON", cursor_mark=cursor)
        for article in page["raw"]["articles"]:
            print(article.get("source"), article.get("extId"))
        next_cursor = page["raw"].get("nextCursorMark")
        if next_cursor in (None, -1.0):
            break
        cursor = str(next_cursor)
```

## Errors and rate limits

Invalid arguments raise `ValidationError` (from `pyeuropepmc.core.exceptions`) before any request. Failed requests raise `pyeuropepmc.APIClientError`. Connection errors, timeouts and HTTP 408, 425, 429, 500, 502, 503 and 504 are tried up to five times with exponential backoff, or after the server's `Retry-After`; a `Retry-After` above 30 seconds is not waited out and is reported in `error.context["retry_after"]`.

```python
from pyeuropepmc import AnnotationsClient
from pyeuropepmc.core.exceptions import ValidationError

with AnnotationsClient() as client:
    try:
        client.get_annotations_by_entity("CHEBI:16236", page_size=25)
    except ValidationError as error:
        print(error.field_name, error.actual_value)  # page_size 25; nothing was sent
```
