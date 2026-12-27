"""RDFMapper with a user-supplied rdf_map.yml.

The round trip compares graphs: tests/fixtures/rdf_mapping holds the record,
the mapping and the expected triples. ``prov:generatedAtTime`` is left out
because it is the wall clock for some linked entities (see the xfail below).
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from rdflib import Dataset, Graph, Literal, Namespace, URIRef
from rdflib.compare import isomorphic
import yaml

from pyeuropepmc.mappers import RDFMapper
from pyeuropepmc.models import (
    AuthorEntity,
    GrantEntity,
    JournalEntity,
    PaperEntity,
    ReferenceEntity,
    TableEntity,
    TableRowEntity,
)
from pyeuropepmc.pipeline import PaperProcessingPipeline, PipelineConfig

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "rdf_mapping"
MAPPING = FIXTURES / "rdf_map.yml"

EX = Namespace("http://example.org/terms/")
PROV = Namespace("http://www.w3.org/ns/prov#")
DCTERMS = Namespace("http://purl.org/dc/terms/")

TIMESTAMP = "2024-01-01T00:00:00Z"
PAPER_URI = URIRef("https://doi.org/10.1234/roundtrip.1")


def _record_graph(mapper: RDFMapper, g: Graph | None = None, reverse: bool = False) -> Graph:
    record = json.loads((FIXTURES / "record.json").read_text(encoding="utf-8"))
    data = record["paper"]
    data["journal"] = JournalEntity(**data["journal"])
    data["grants"] = [
        GrantEntity(
            award_id=grant["award_id"],
            recipients=[AuthorEntity(**r) for r in grant["recipients"]],
        )
        for grant in data["grants"]
    ]
    authors = [AuthorEntity(**a) for a in record["authors"]]
    if reverse:
        authors.reverse()
        data["keywords"].reverse()

    g = Graph() if g is None else g
    PaperEntity(**data).to_rdf(
        g,
        mapper=mapper,
        related_entities={"authors": authors},
        extraction_info={"timestamp": TIMESTAMP},
    )
    return g


def _without_timestamps(g: Graph) -> Graph:
    out = Graph()
    for triple in g.triples((None, None, None)):
        if triple[1] != PROV.generatedAtTime:
            out.add(triple)
    return out


@pytest.fixture
def mapper():
    return RDFMapper(config_path=str(MAPPING))


def _write_mapping(tmp_path: Path, config: object) -> str:
    path = tmp_path / "rdf_map.yml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return str(path)


class TestRoundTrip:
    def test_graph_matches_the_expected_triples(self, mapper):
        expected = Graph().parse(FIXTURES / "expected.ttl", format="turtle")
        actual = _without_timestamps(_record_graph(mapper))
        missing = sorted(t for t in expected if t not in actual)
        extra = sorted(t for t in actual if t not in expected)
        assert (missing, extra) == ([], [])

    @pytest.mark.parametrize("rdf_format", ["turtle", "json-ld", "xml", "nt"])
    def test_serialization_parses_back_to_the_same_graph(self, mapper, rdf_format):
        g = _record_graph(mapper)
        parsed = Graph().parse(
            data=mapper.serialize_graph(g, format=rdf_format), format=rdf_format
        )
        assert isomorphic(parsed, g)

    def test_json_ld_does_not_depend_on_input_order(self, mapper):
        def canonical(reverse: bool) -> list[str]:
            g = _without_timestamps(_record_graph(mapper, reverse=reverse))
            nodes = json.loads(mapper.serialize_graph(g, format="json-ld"))
            for node in nodes:
                for values in node.values():
                    if isinstance(values, list):
                        values.sort(key=lambda v: json.dumps(v, sort_keys=True))
            return sorted(json.dumps(node, sort_keys=True) for node in nodes)

        assert canonical(False) == canonical(True)

    def test_dataset_json_ld_keeps_the_named_graph(self, tmp_path):
        config = yaml.safe_load(MAPPING.read_text(encoding="utf-8"))
        graph_uri = "http://example.org/graphs/papers"
        config["_named_graphs"] = {"paper": {"enabled": True, "uri_base": graph_uri}}
        mapper = RDFMapper(config_path=_write_mapping(tmp_path, config))
        ds = _record_graph(mapper, Dataset())

        text = mapper.serialize_graph(ds, format="json-ld")

        json.loads(text)
        parsed = Dataset().parse(data=text, format="json-ld")
        title = (PAPER_URI, DCTERMS.title, Literal("Mapping round trip"))
        assert title in parsed.graph(URIRef(graph_uri))


class TestOptionalValues:
    def test_missing_values_add_no_triples(self, mapper):
        g = Graph()
        PaperEntity(doi="10.1234/roundtrip.1").to_rdf(
            g, mapper=mapper, extraction_info={"timestamp": TIMESTAMP}
        )
        assert {p for _, p, _ in g.triples((PAPER_URI, None, None))} == {
            URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type"),
            URIRef("http://www.w3.org/2002/07/owl#sameAs"),
            EX.doi,
            PROV.generatedAtTime,
            PROV.wasGeneratedBy,
        }
        assert len(g) == 5


class TestPipelineConfigMapping:
    def test_custom_predicates_reach_the_saved_file(self, tmp_path):
        config = PipelineConfig(
            enable_enrichment=False,
            enable_cache=False,
            rdf_config_path=str(MAPPING),
            output_dir=str(tmp_path),
        )
        xml = (
            '<article><front><article-meta><article-id pub-id-type="doi">10.1234/p'
            "</article-id><title-group><article-title>From XML</article-title></title-group>"
            "</article-meta></front><body/></article>"
        )

        with patch.object(PaperProcessingPipeline, "_get_search_data", return_value=None):
            PaperProcessingPipeline(config).process_paper(xml_content=xml, doi="10.1234/p")

        (saved,) = tmp_path.glob("*.ttl")
        g = Graph().parse(saved, format="turtle")
        assert (None, EX.doi, None) in g
        assert (None, DCTERMS.title, Literal("From XML")) in g


class TestInvalidMappings:
    def test_missing_file(self, tmp_path):
        path = tmp_path / "absent.yml"
        with pytest.raises(FileNotFoundError, match="RDF mapping config not found: .*absent.yml"):
            RDFMapper(config_path=str(path))

    def test_malformed_yaml_names_the_line(self, tmp_path):
        path = tmp_path / "rdf_map.yml"
        path.write_text("PaperEntity:\n  fields: {title: dcterms:title\n", encoding="utf-8")
        with pytest.raises(yaml.YAMLError, match="line 3"):
            RDFMapper(config_path=str(path))

    def test_empty_file(self, tmp_path):
        path = tmp_path / "rdf_map.yml"
        path.write_text("", encoding="utf-8")
        with pytest.raises(AttributeError, match="'NoneType' object has no attribute 'get'"):
            RDFMapper(config_path=str(path))

    @pytest.mark.parametrize(
        ("entry", "error"),
        [
            ({"fields": ["title"]}, "'list' object has no attribute 'items'"),
            ({"multi_value_fields": "keywords"}, "'str' object has no attribute 'items'"),
            (
                {"relationships": {"authors": "ex:writtenBy"}},
                "'str' object has no attribute 'get'",
            ),
        ],
    )
    def test_wrongly_shaped_entry(self, tmp_path, entry, error):
        mapper = RDFMapper(config_path=_write_mapping(tmp_path, {"PaperEntity": entry}))
        with pytest.raises(AttributeError, match=error):
            PaperEntity(title="T", keywords=["k"]).to_rdf(Graph(), mapper=mapper)

    def test_undeclared_prefix_is_kept_verbatim(self, tmp_path):
        config = {"PaperEntity": {"fields": {"title": "zzz:title"}}}
        mapper = RDFMapper(config_path=_write_mapping(tmp_path, config))
        g = Graph()
        PaperEntity(title="T").to_rdf(g, mapper=mapper)
        assert (None, URIRef("zzz:title"), Literal("T")) in g

    @pytest.mark.xfail(
        strict=True, reason="a field entry without a 'predicate' key is skipped without an error"
    )
    def test_misspelled_predicate_key_is_reported(self, tmp_path):
        config = {"PaperEntity": {"fields": {"title": {"predicat": "dcterms:title"}}}}
        mapper = RDFMapper(config_path=_write_mapping(tmp_path, config))
        with pytest.raises(ValueError, match="title"):
            PaperEntity(title="T").to_rdf(Graph(), mapper=mapper)


class TestKnownMetadataLoss:
    """Defects in the packaged mapping and mapper, kept visible until fixed."""

    @staticmethod
    def _literals(entity) -> set[str]:
        g = Graph()
        entity.to_rdf(g, mapper=RDFMapper())
        return {str(o) for o in g.objects()}

    @pytest.mark.xfail(
        strict=True,
        reason="rdf_map.yml maps license_url/license_text, PaperEntity only has `license`",
    )
    def test_paper_license_is_written(self):
        paper = PaperEntity(doi="10.1/x", license={"url": "https://example.org/cc-by"})
        assert "https://example.org/cc-by" in self._literals(paper)

    @pytest.mark.xfail(strict=True, reason="rdf_map.yml has no journal field for references")
    def test_reference_journal_name_is_written(self):
        reference = ReferenceEntity(doi="10.1/x", journal="Journal of Tests")
        assert "Journal of Tests" in self._literals(reference)

    @pytest.mark.xfail(
        strict=True, reason="attribute relationships are mapped twice and row URIs are random"
    )
    def test_each_table_row_is_written_once(self):
        g = Graph()
        table = TableEntity(table_label="Table 1", rows=[TableRowEntity(cells=["a"])])
        table.to_rdf(g, mapper=RDFMapper())
        assert len(list(g.objects(predicate=DCTERMS.hasPart))) == 1

    @pytest.mark.xfail(strict=True, reason="TableRowEntity URIs are built from uuid4")
    def test_table_row_uris_are_stable(self):
        row = TableRowEntity(cells=["a"])
        mapper = RDFMapper()
        assert mapper._generate_entity_uri(row) == mapper._generate_entity_uri(row)

    @pytest.mark.xfail(
        strict=True, reason="extraction_info is not passed to entities linked by attribute"
    )
    def test_extraction_timestamp_applies_to_linked_entities(self, mapper):
        g = _record_graph(mapper)
        assert len({str(o) for o in g.objects(predicate=PROV.generatedAtTime)}) == 1
