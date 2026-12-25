# Annotations

Status: as built (main d90f3da1)

Source paths (under `src/pyeuropepmc/`): `features/literature/annotations.py`, `features/fulltext/annotation_parser.py`, `models/annotation.py`, `features/literature/annotations_to_rdf.py`

Back to [ARCHITECTURE.md](../ARCHITECTURE.md) and the [spec index](README.md).

## Purpose

Text-mined annotations from the Europe PMC Annotations API, parsing of the JSON-LD responses into entities, sentences and relationships, and conversion to models and RDF.

## Public interface

### AnnotationsClient (`annotations.py:24`, subclass of `core.base.BaseAPIClient`)

`ANNOTATIONS_BASE_URL = "https://www.ebi.ac.uk/europepmc/annotations_api/"`.

```python
def __init__(self, rate_limit_delay: float = 1.0, cache_config: CacheConfig | None = None) -> None
def get_annotations_by_article_ids(self, article_ids: list[str], section: str | None = None,
    provider: str | None = None, annotation_type: str | None = None,
    format: str = "JSON-LD", **kwargs: Any) -> dict[str, Any]
def get_annotations_by_entity(self, entity_id: str, entity_type: str | None = None,
    provider: str | None = None, section: str | None = None, page: int = 1,
    page_size: int = 8, format: str = "JSON-LD", cursor_mark: str | None = None,
    **kwargs: Any) -> dict[str, Any]
def get_annotations_by_provider(self, provider: str, article_ids: list[str] | None = None,
    section: str | None = None, annotation_type: str | None = None,
    format: str = "JSON-LD", **kwargs: Any) -> dict[str, Any]
def clear_cache(self) -> bool
def get_cache_stats(self) -> dict[str, Any]
def get_cache_health(self) -> dict[str, Any]
def invalidate_annotations_cache(self, pattern: str = "*:annotations_*") -> int
def close(self) -> None
```

### Parser and conversion

```python
class AnnotationParser:                      # annotation_parser.py:40, static methods
    parse_annotations(response: dict[str, Any] | list[dict[str, Any]]) -> dict[str, Any]
    extract_entities(annotations, parent_metadata_cache=None) -> list[dict[str, Any]]
    extract_sentences(annotations) -> list[dict[str, Any]]
    extract_relationships(annotations) -> list[dict[str, Any]]
# module functions: normalize_annotations_response, parse_annotations,
#                   extract_entities, extract_sentences, extract_relationships

# annotations_to_rdf.py
def entity_annotation_to_model(entity_dict: dict[str, Any]) -> EntityAnnotation
def relationship_annotation_to_model(relationship_dict: dict[str, Any]) -> RelationshipAnnotation
def annotations_to_entities(parsed_annotations: dict[str, Any]) -> list[EntityAnnotation | RelationshipAnnotation]
def annotations_to_rdf(parsed_annotations: dict[str, Any], graph: Graph | None = None,
                       mapper: RDFMapper | None = None,
                       base_uri: str = "http://example.org/annotations/") -> Graph
```

Models (`models/annotation.py`): `AnnotationEntity`, `EntityAnnotation`, `RelationshipAnnotation` (dataclasses with `validate()`; `EntityAnnotation.to_rdf`).

## Inputs and outputs

- Article ids are joined with commas as `articleIds`; `PMC123` without a colon is rewritten to `PMC:123` (`_normalize_article_ids`).
- `section`: `abstract`, `fulltext` or `all` (`all` is not sent).
- `format`: `JSON-LD`, `JSON`, `XML` (upper or lower case as listed in `_validate_format`).
- `get_annotations_by_entity` sends `entity`, `type`, `pageSize`, `cursorMark`; `page` is validated and not sent. The method docstring records that, checked in October 2026, the API ignored `type`, `provider` and `section` on this endpoint.
- `parse_annotations` returns `{"entities", "sentences", "relationships", "metadata", "raw"}`. Invalid input gives empty lists with `raw: None`. Entities are deduplicated on id, exact text, section, provider and article.

## Invariants and error behaviour

| Situation | Exception |
|---|---|
| Empty or non-list `article_ids`, empty `entity_id` / `entity_type` / `provider` | `ValidationError(VALID001)` |
| Invalid `section` or `format` | `ValidationError(VALID001)` |
| `page < 1`, or entity `page_size` outside 1..8 (`_ENTITY_MAX_PAGE_SIZE = 8`) | `ValidationError(VALID001)` |
| Request failure | `APIClientError` from the base client, unchanged |
| Other failure | `APIClientError(NET001)` |

Retries, timeout (15 s) and delay (1.0 s) come from the base client ([core.md](core.md)). Caching is off by default; keys use `_normalize_key("annotations_by_...")` and entries live for `CacheConfig.ttl`.

## Limits and measured figures

Entity queries: 1 to 8 articles per page (the docstring states that the API rejects more with HTTP 400). No measured figure.

## Tests

`tests/features/literature/test_annotations_client.py`, `test_annotations_to_rdf.py`, `unit/test_annotations_error_codes.py`, `tests/features/fulltext/annotations/test_annotation_parser.py`, `tests/models/test_annotation_models.py`, `tests/mcp/unit/test_mcp_annotations.py`.

## Known gaps on main

- Requests are sent by replacing `self.BASE_URL` for the duration of the call (`annotations.py:499-506`); the client does not set `serialize_requests`, so one instance used by several threads shares that mutable state.
- `get_annotations_by_entity` still accepts `page`, `provider`, `section` and `entity_type` although the docstring says they have no or no effective role.
- No limit on the number of `article_ids` is enforced in the client; the API limit is not determined.

See ARCHITECTURE.md, section [2.8 Partial or broken on main](../ARCHITECTURE.md#28-partial-or-broken-on-main).
