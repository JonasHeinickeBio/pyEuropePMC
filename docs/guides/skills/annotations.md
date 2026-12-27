# Annotations skill card

Retrieve Europe PMC text-mining annotations (entities, relationships, sentences) with `AnnotationsClient` and parse them with `parse_annotations()`. See the [AnnotationsClient reference](../../api/annotations-client.md).

```python
from pyeuropepmc import AnnotationsClient, parse_annotations

with AnnotationsClient() as client:
    annotations = client.get_annotations_by_article_ids(
        article_ids=["PMC3359311"],
        section="abstract",  # "abstract", "fulltext" or "all"
        format="JSON-LD",
    )
    parsed = parse_annotations(annotations)
    print(f"Entities: {len(parsed['entities'])}")
    print(f"Relationships: {len(parsed['relationships'])}")

    ethanol = client.get_annotations_by_entity(entity_id="CHEBI:16236", entity_type="Chemicals")
```

## Many articles at once

For a systematic review, `get_annotations_batch()` takes the PMIDs and PMCIDs of the included studies, requests them 8 at a time and groups the annotations by ID:

```python
from pyeuropepmc import AnnotationsClient

included = ["16004729", "PMC3359311", "PMC3258128"]

with AnnotationsClient() as client:
    found = client.get_annotations_batch(included)

print("No annotation record:", [i for i in included if i not in found])
for article_id, annotations in found.items():
    diseases = {
        tag["name"] for a in annotations if a.get("type") == "Diseases" for tag in a["tags"]
    }
    print(article_id, sorted(diseases))
```

- Keys are the IDs as you passed them. An ID the API sent no record for is left out; a record without annotations has an empty list.
- A bare number is read as a PMID (`MED`). Give other sources as `"SOURCE:ID"`.
- The method has no section, provider or type filter. Each annotation carries `section`, `provider` and `type`, so filter the lists yourself.
- A failed request raises and nothing is returned. With caching enabled, a rerun takes the groups of 8 that already succeeded from the cache.
- One request is sent per 8 IDs, with `rate_limit_delay` between them.

Key tips:

- `get_annotations_by_article_ids(article_ids, section=None, provider=None, annotation_type=None, format="JSON-LD")` sends `PMC3359311` as `PMC:3359311`. `section=None` or `"all"` covers the whole article; `annotation_type` is sent as the `type` filter.
- `get_annotations_by_entity(entity_id, entity_type, provider=None, section=None, page=1, page_size=8, format="JSON-LD", cursor_mark=None)` returns annotations for one entity across articles.
- Both methods return a dict with `entities`, `sentences`, `relationships`, `metadata`, `raw` and `valid`, plus `annotations` when the response contains them.
- Formats are `"JSON-LD"`, `"JSON"` and `"XML"`; an unknown `section` or `format` raises `ValidationError`.
- The accepted entity types, providers and annotation types are defined by the [Europe PMC Annotations API](https://europepmc.org/AnnotationsApi).
- Caching is off by default; pass `cache_config=CacheConfig(enabled=True)`. See [Caching](../../features/caching/README.md).
