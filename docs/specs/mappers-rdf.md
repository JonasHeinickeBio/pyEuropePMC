# Mappers, RDF, entity models, processing pipeline

Status: as built (main d90f3da1)

Source paths (under `src/pyeuropepmc/`): `mappers/`, `conf/`, `models/`, `builders/from_parser.py`, `pipeline.py`; outside the package: `schemas/linkml/`, `shacl/pub.shacl.ttl`

Back to [ARCHITECTURE.md](../ARCHITECTURE.md) and the [spec index](README.md).

## Purpose

Turn parsed articles, search results, enrichment results and annotations into typed entities and RDF graphs.

## Public interface

`pyeuropepmc.mappers` exports: `RDFMapper, RMLRDFizer, RDFIZER_AVAILABLE, RDFConversionError, convert_search_to_rdf, convert_xml_to_rdf, convert_enrichment_to_rdf, convert_annotations_to_rdf, convert_pipeline_to_rdf, convert_incremental_to_rdf, add_external_identifiers, generate_entity_uri, map_ontology_alignments, normalize_name, rebind_namespaces`.

```python
class RDFMapper:                                           # rdf_mapper.py:26
    def __init__(self, config_path: str | None = None, enable_named_graphs: bool = True)
    add_types / map_fields / map_relationships / add_provenance / map_ontology_alignments
    generate_uri(entity_type, entity) -> URIRef
    serialize_graph(g, format="turtle", destination=None) -> str
    convert_and_save_entities_to_rdf(entities_data, output_dir="rdf_output", prefix="",
        extraction_info=None, filename_template=None, include_content=True)
    convert_and_save_papers_to_rdf(papers_dict, output_dir="rdf_output", prefix="",
        extraction_info=None, include_content=None)
    save_rdf(entities_data, output_dir="rdf_output", kg_type=None, extraction_info=None)
    save_metadata_rdf(...) / save_content_rdf(...) / save_complete_rdf(...)

# converters.py; each takes config_path=None, cache_backend=None, extraction_info=None
def convert_search_to_rdf(search_results, config_path=None, namespaces=None,
                          cache_backend=None, extraction_info=None) -> Dataset
def convert_xml_to_rdf(xml_data, ..., include_content: bool = True) -> Dataset
def convert_enrichment_to_rdf(enrichment_data, ...) -> Dataset
def convert_annotations_to_rdf(annotations_data, ...) -> Dataset
def convert_pipeline_to_rdf(search_results=None, xml_data=None, enrichment_data=None,
                            annotations_data=None, ..., include_content=True) -> Dataset
def convert_incremental_to_rdf(base_rdf: Graph, enrichment_data, ...) -> Graph
def convert_to_rdf(search_results=None, xml_data=None, enrichment_data=None, annotations_data=None,
    config_path=None, enable_citation_networks=True, enable_collaboration_networks=True,
    enable_institutional_hierarchies=True, enable_quality_metrics=True,
    enable_shacl_validation=False, cache_backend=None, extraction_info=None
    ) -> tuple[Dataset, dict[str, URIRef]]

class RMLRDFizer:                                          # rml_rdfizer.py:109
    def __init__(self, config_path: str | None = None, mapping_path: str | None = None)
    entities_to_rdf(entities, entity_type, output_format="turtle") -> Graph
    convert_json_to_rdf(json_data, entity_type, output_format="turtle") -> Graph

def build_paper_entities(parser: FullTextXMLParser, search_data: dict[str, Any] | None = None
    ) -> tuple[PaperEntity, list[AuthorEntity], list[SectionEntity], list[TableEntity],
               list[FigureEntity], list[ReferenceEntity]]
```

Further modules: `rdf_utils.py`, `processors.py`, `semantic_enrichment.py` (citation and collaboration networks, institution hierarchies, quality metrics), `provenance.py`, `validation.py` (SHACL shapes), `validators.py` (input checks), `quality_metrics.py`, `config_utils.py`. `conf.config_file(name: str) -> Path` returns a packaged mapping file.

### Entity models (`models/`)

`BaseEntity`, `PaperEntity`, `AuthorEntity`, `SectionEntity`, `TableEntity`, `TableRowEntity`, `FigureEntity`, `ReferenceEntity`, `JournalEntity`, `GrantEntity`, `InstitutionEntity`, `ScholarlyWorkEntity`, `MeSHHeadingEntity`, `MeSHQualifierEntity`, `ClinicalTrial`, `ICiteMetrics`, the annotation models, and `LiteratureResult` ([sources-unified-search.md](sources-unified-search.md)).

### Pipeline (`pipeline.py`)

```python
class PipelineConfig:
    def __init__(self, enable_cache: bool = True, cache_size_mb: int = 500,
        enable_enrichment: bool = True, enable_crossref: bool = True,
        enable_semantic_scholar: bool = True, enable_openalex: bool = True,
        enable_ror: bool = True, crossref_email: str | None = None,
        rdf_config_path: str | None = None, output_format: str = "turtle",
        output_dir: str = "output")
    to_cache_config() -> CacheConfig / to_enrichment_config() -> EnrichmentConfig
class PaperProcessingPipeline:
    def __init__(self, config: PipelineConfig)
    process_paper(xml_content=None, doi=None, pmcid=None, annotations_data=None,
                  save_rdf=True, filename_prefix="") -> dict[str, Any]
    process_papers(xml_contents: dict[str, str], save_rdf=True, filename_prefix="") -> dict
```

## Inputs and outputs

- Configuration files in `conf/`: `rdf_map.yml` (field to predicate map), `rml_mappings.ttl`, `rdfizer_config.ini`, `pyeuropepmc-vocab.ttl`.
- Converters return an rdflib `Dataset` with named graphs, or a `Graph` for the incremental one; `serialize_graph` returns the serialisation and writes it when `destination` is set.
- With a `cache_backend`, converted graphs are cached as `SEARCH`, `FULLTEXT` or `RECORD` data ([cache.md](cache.md)).

## Invariants and error behaviour

- Converters wrap failures in `RDFConversionError`.
- `RDFMapper` raises `FileNotFoundError` for a missing `config_path`.
- `RMLRDFizer` raises `ImportError` without the `rdfizer` package and `FileNotFoundError` for missing config or mapping files.
- `rdflib` is a core dependency; the `rdf` extra is empty.

## Limits and measured figures

No measured figure.

## Tests

`tests/mappers/unit/`, `tests/mappers/real_data/`, `tests/mappers/functional/` (`functional`), `tests/models/`, `tests/builders/`, `tests/test_pipeline.py`, `tests/test_pipeline_coverage.py`, `tests/test_converters_demo.py`, `tests/extensions/test_linkml_models.py`.

## Known gaps on main

- `rdfizer` is in no extra; `RMLRDFizer` needs a separate install.
- The generated LinkML models are not used by the package code.
- `add_provenance_and_metadata`, `add_paper_metadata`, `add_author_metadata` and `add_quality_metrics` exist in both `provenance.py` and `semantic_enrichment.py` under the same names.

See ARCHITECTURE.md, section [2.8 Partial or broken on main](../ARCHITECTURE.md#28-partial-or-broken-on-main).
