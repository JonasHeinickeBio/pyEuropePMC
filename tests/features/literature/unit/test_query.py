"""Offline unit tests for ``pyeuropepmc.features.literature.query``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from pyeuropepmc.core.error_codes import ErrorCodes
from pyeuropepmc.core.exceptions import QueryBuilderError
from pyeuropepmc.features.literature import (
    filters as filters_mod,
    pagination as pagination_mod,
    query as literature_query,
    query_builder as qb_mod,
)
from pyeuropepmc.features.literature.query import (
    PICOElements,
    QueryBuilder,
    expand_with_mesh,
    get_field_info,
    pico_to_pubmed_query,
    pico_to_query,
)
from pyeuropepmc.features.review import mesh as mesh_mod, pico as pico_mod
from pyeuropepmc.utils.dependencies import is_dependency_available

needs_search_query = pytest.mark.skipif(
    not is_dependency_available("search_query"),
    reason="search_query is not installed",
)


class TestLiteratureQueryExports:
    """Verify the public re-export surface of ``features.literature.query``."""

    def test_all_exports_resolve_to_canonical_objects(self) -> None:
        canonical: dict[str, Any] = {
            "filter_pmc_papers": filters_mod.filter_pmc_papers,
            "filter_pmc_papers_or": filters_mod.filter_pmc_papers_or,
            "CursorPaginator": pagination_mod.CursorPaginator,
            "PaginationCheckpoint": pagination_mod.PaginationCheckpoint,
            "PaginationState": pagination_mod.PaginationState,
            "QueryBuilder": qb_mod.QueryBuilder,
            "get_available_fields": qb_mod.get_available_fields,
            "get_field_info": qb_mod.get_field_info,
            "validate_field_coverage": qb_mod.validate_field_coverage,
            "MeSHExpander": mesh_mod.MeSHExpander,
            "MeSHExpansionResult": mesh_mod.MeSHExpansionResult,
            "expand_with_mesh": mesh_mod.expand_with_mesh,
            "lookup_mesh_descriptor": mesh_mod.lookup_mesh_descriptor,
            "suggest_mesh_terms": mesh_mod.suggest_mesh_terms,
            "translate_to_mesh": mesh_mod.translate_to_mesh,
            "PICOElements": pico_mod.PICOElements,
            "PICOParser": pico_mod.PICOParser,
            "PICOSDecomposer": pico_mod.PICOSDecomposer,
            "PICOTDecomposer": pico_mod.PICOTDecomposer,
            "SPIDERDecomposer": pico_mod.SPIDERDecomposer,
            "pico_decompose": pico_mod.pico_decompose,
            "pico_to_pubmed_query": pico_mod.pico_to_pubmed_query,
            "pico_to_query": pico_mod.pico_to_query,
        }

        assert set(literature_query.__all__) == set(canonical)
        for name, target in canonical.items():
            assert getattr(literature_query, name) is target


class TestFieldAndBooleanComposition:
    """Deterministic offline tests for composing fields and boolean operators."""

    def test_compose_fields_ranges_identifiers_and_boolean_operators(self) -> None:
        topic_group = (
            QueryBuilder(validate=False)
            .keyword("CRISPR", field="title")
            .or_()
            .keyword("gene editing", field="abstract")
        )
        built = (
            QueryBuilder(validate=False)
            .group(topic_group)
            .and_()
            .field("author", "Smith J")
            .and_()
            .field("open_access", True)
            .and_()
            .field("has_pdf", False)
            .and_()
            .field("pub_year", 2024)
            .and_()
            .date_range(start_date="2024-01-01", end_date="2024-12-31")
            .and_()
            .citation_count(min_count=5, max_count=100)
            .and_()
            .not_()
            .field("pub_type", "review")
            .build(validate=False)
        )

        assert built == (
            '(TITLE:CRISPR OR ABSTRACT:"gene editing") '
            'AND AUTH:"Smith J" '
            "AND OPEN_ACCESS:y "
            "AND HAS_PDF:n "
            "AND PUB_YEAR:2024 "
            "AND (FIRST_PDATE:[2024-01-01 TO 2024-12-31]) "
            "AND (CITED:[5 TO 100]) "
            "AND NOT PUB_TYPE:review"
        )

    def test_field_transform_escape_and_special_character_quoting(self) -> None:
        built = (
            QueryBuilder(validate=False)
            .field("doi", "10.1038/s41586-020-2649-2", escape=False)
            .and_()
            .field("source", "  med ", transform=lambda v: str(v).strip().upper())
            .and_()
            .keyword('term "quoted" (a:b)', field="title")
            .build(validate=False)
        )

        assert built == (
            'DOI:10.1038/s41586-020-2649-2 AND SRC:MED AND TITLE:"term \\"quoted\\" (a:b)"'
        )

    def test_helper_clauses_normalize_identifiers_and_sources(self) -> None:
        built = (
            QueryBuilder(validate=False)
            .pmcid("1234567")
            .or_()
            .pmcid("PMC7654321")
            .and_()
            .source(" med ")
            .and_()
            .accession_type(" PDB ")
            .and_()
            .cites("8521067", source="MED")
            .and_()
            .raw("(HAS_DATA:y)")
            .build(validate=False)
        )

        assert built == (
            "PMCID:PMC1234567 OR PMCID:PMC7654321 AND SRC:MED "
            "AND ACCESSION_TYPE:pdb AND CITES:8521067_med AND (HAS_DATA:y)"
        )

    def test_get_field_info_is_case_insensitive(self) -> None:
        api_name, description = get_field_info("Author")
        assert api_name == "AUTH"
        assert "Author" in description
        assert get_field_info("auth")[0] == "AUTH"

    def test_pico_and_offline_mesh_query_composition(self) -> None:
        pico = PICOElements(
            population="type 2 diabetes",
            intervention="metformin",
            comparison="placebo",
            outcome="mortality reduction",
            study_design="RCT",
            time_frame="12 months",
        )

        assert pico_to_query(pico, use_boolean=True) == (
            "(type AND 2 AND diabetes) AND (metformin) AND (mortality AND reduction) "
            "AND (placebo) AND RCT AND 12 months"
        )
        assert pico_to_query(pico, use_boolean=False) == (
            "type 2 diabetes AND metformin AND mortality reduction "
            "AND placebo AND RCT AND 12 months"
        )
        assert pico_to_pubmed_query(pico, use_mesh=True) == (
            "(type 2 diabetes[MeSH]) AND (metformin[MeSH]) "
            "AND (mortality reduction[MeSH]) AND (placebo[MeSH])"
        )
        assert pico_to_pubmed_query(pico, use_mesh=False) == (
            "(type 2 diabetes[tiab]) AND (metformin[tiab]) "
            "AND (mortality reduction[tiab]) AND (placebo[tiab])"
        )

        expansion = expand_with_mesh("cancer AND TITLE:CRISPR", use_api=False)
        assert "Neoplasms" in expansion.mesh_terms
        assert expansion.expanded_query.endswith("AND TITLE:CRISPR")


class TestQuerySerialization:
    """Tests for serializing, loading, and translating built queries."""

    def test_repr_and_string_serialization(self) -> None:
        empty = QueryBuilder(validate=False)
        assert repr(empty) == "QueryBuilder(parts='<empty>')"

        populated = (
            QueryBuilder(validate=False)
            .keyword("cancer", field="title")
            .and_()
            .date_range(start_year=2020, end_year=2023)
        )
        assert (
            repr(populated) == "QueryBuilder(parts='TITLE:cancer AND (PUB_YEAR:[2020 TO 2023])')"
        )
        assert populated.build(validate=False) == "TITLE:cancer AND (PUB_YEAR:[2020 TO 2023])"

    @needs_search_query
    def test_validated_build_and_json_round_trip(self, tmp_path: Path) -> None:
        validated = (
            QueryBuilder(validate=True)
            .keyword("cancer", field="title")
            .and_()
            .date_range(start_year=2020, end_year=2023)
            .and_()
            .field("open_access", True)
            .build()
        )
        assert validated == "TITLE:cancer AND (PUB_YEAR:[2020 TO 2023]) AND OPEN_ACCESS:y"

        target = tmp_path / "query.json"
        original = QueryBuilder(validate=False).keyword("cancer").and_().keyword("therapy")
        original.save(
            str(target),
            platform="pubmed",
            authors=[{"name": "Jane Roe"}],
            database=["Europe PMC"],
        )

        saved = json.loads(target.read_text(encoding="utf-8"))
        assert saved["search_string"] == "cancer AND therapy"
        assert saved["platform"] == "pubmed"

        reloaded = QueryBuilder.from_file(str(target), validate=True)
        assert reloaded.build() == "cancer AND therapy"

    @needs_search_query
    def test_from_string_and_platform_translation(self) -> None:
        qb = QueryBuilder.from_string("cancer[ti] AND therapy[tiab]", platform="pubmed")
        assert qb.build(validate=False) == "cancer[ti] AND therapy[tiab]"
        translated = qb.translate("wos")
        assert "cancer" in translated
        assert "therapy" in translated


class TestInvalidAndEmptyInputs:
    """Tests for empty inputs, malformed ranges, and invalid operator placement."""

    def test_empty_builder_and_empty_terms_raise_query001(self) -> None:
        with pytest.raises(QueryBuilderError) as exc_info:
            QueryBuilder(validate=False).build()
        assert exc_info.value.error_code == ErrorCodes.QUERY001

        empty_calls = [
            lambda qb: qb.keyword(""),
            lambda qb: qb.keyword("   "),
            lambda qb: qb.field("title", ""),
            lambda qb: qb.field("title", "   "),
            lambda qb: qb.field("", "cancer"),  # type: ignore[arg-type]
            lambda qb: qb.field("title", None),  # type: ignore[arg-type]
            lambda qb: qb.pmcid("  "),
            lambda qb: qb.source(""),
            lambda qb: qb.accession_type(" "),
            lambda qb: qb.cites(""),
            lambda qb: qb.raw("   "),
            lambda qb: qb.group(QueryBuilder(validate=False)),
        ]
        for call in empty_calls:
            with pytest.raises(QueryBuilderError) as exc_info:
                call(QueryBuilder(validate=False))
            assert exc_info.value.error_code == ErrorCodes.QUERY001

    def test_unknown_field_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match="Unknown field"):
            QueryBuilder(validate=False).field("nonexistent_field", "cancer")  # type: ignore[arg-type]

        with pytest.raises(ValueError, match="Unknown field"):
            get_field_info("nonexistent_field")

    @pytest.mark.parametrize(
        "build_bad_sequence",
        [
            lambda qb: qb.and_(),
            lambda qb: qb.or_(),
            lambda qb: qb.not_(),
            lambda qb: qb.keyword("a").and_().and_(),
            lambda qb: qb.keyword("a").and_().or_(),
            lambda qb: qb.keyword("a").or_().not_(),
            lambda qb: qb.keyword("a").and_().build(validate=False),
            lambda qb: qb.keyword("a").or_().build(validate=False),
            lambda qb: qb.keyword("a").and_().not_().build(validate=False),
        ],
    )
    def test_invalid_boolean_operator_sequences_raise_query003(
        self, build_bad_sequence: Any
    ) -> None:
        with pytest.raises(QueryBuilderError) as exc_info:
            build_bad_sequence(QueryBuilder(validate=False))
        assert exc_info.value.error_code == ErrorCodes.QUERY003

    @pytest.mark.parametrize(
        "build_bad_range",
        [
            lambda qb: qb.date_range(start_year=999),
            lambda qb: qb.date_range(end_year=9999),
            lambda qb: qb.date_range(start_year=2024, end_year=2020),
            lambda qb: qb.date_range(start_date="2024/01/01"),
            lambda qb: qb.citation_count(min_count=-1),
            lambda qb: qb.citation_count(max_count=-5),
            lambda qb: qb.citation_count(min_count=50, max_count=10),
        ],
    )
    def test_invalid_date_and_citation_ranges_raise_query002(self, build_bad_range: Any) -> None:
        with pytest.raises(QueryBuilderError) as exc_info:
            build_bad_range(QueryBuilder(validate=False))
        assert exc_info.value.error_code == ErrorCodes.QUERY002

    @needs_search_query
    def test_empty_and_malformed_query_strings_fail_validation(self) -> None:
        for raw_empty in ("", "   "):
            with pytest.raises(QueryBuilderError) as exc_info:
                QueryBuilder.from_string(raw_empty, platform="pubmed")
            assert exc_info.value.error_code == ErrorCodes.QUERY001

        with pytest.raises(QueryBuilderError) as exc_info:
            QueryBuilder.from_string("(cancer AND therapy", platform="pubmed")
        assert exc_info.value.error_code == ErrorCodes.QUERY004

        with pytest.raises(QueryBuilderError) as exc_info:
            QueryBuilder(validate=True).raw("(TITLE:cancer AND").build()
        assert exc_info.value.error_code == ErrorCodes.QUERY004

    def test_empty_pico_elements_serialize_to_empty_query(self) -> None:
        empty = PICOElements()
        assert pico_to_query(empty) == ""
        assert pico_to_pubmed_query(empty) == ""
