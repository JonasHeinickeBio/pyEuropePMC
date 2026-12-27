"""PaperProcessingPipeline reports failed steps and writes UTC timestamps."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from pyeuropepmc.pipeline import PaperProcessingPipeline, PipelineConfig

_XML = """<article><front><article-meta>
<title-group><article-title>T</article-title></title-group>
</article-meta></front></article>"""


@pytest.fixture
def pipeline(tmp_path):
    config = PipelineConfig(enable_cache=False, enable_enrichment=False, output_dir=str(tmp_path))
    p = PaperProcessingPipeline(config)
    p._get_search_data = MagicMock(return_value=None)
    return p


def test_failed_enrichment_is_reported_in_the_result(pipeline):
    pipeline.enricher = MagicMock()
    pipeline.enricher.enrich_paper.side_effect = RuntimeError("service down")

    result = pipeline.process_paper(_XML, doi="10.1/x", save_rdf=False)

    assert result["enrichment_data"] is None
    assert result["enrichment_error"] == "service down"


def test_successful_run_has_no_enrichment_error(pipeline):
    result = pipeline.process_paper(_XML, doi="10.1/x", save_rdf=False)

    assert result["enrichment_error"] is None


def test_extraction_timestamp_is_utc(pipeline):
    paper = MagicMock(pmcid=None)
    entities = {key: [] for key in ("authors", "sections", "tables", "figures", "references")}
    before = datetime.now(timezone.utc).replace(microsecond=0)

    pipeline._convert_to_rdf({"paper": paper, **entities})

    stamp = paper.to_rdf.call_args.kwargs["extraction_info"]["timestamp"]
    written = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    assert before <= written <= datetime.now(timezone.utc)


def test_backslashes_are_replaced_in_the_output_filename(pipeline):
    pipeline.rdf_mapper.serialize_graph = MagicMock()

    path = pipeline._save_rdf(MagicMock(), "10.1/a\\b")

    assert path.name == "10_1_a_b.ttl"
    assert path.parent == pipeline.output_dir
