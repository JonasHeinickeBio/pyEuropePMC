"""Regression tests for defects found in the source review of the fulltext package."""

from defusedxml import ElementTree as ET
import pytest

from pyeuropepmc.features.fulltext.extensions.reference_resolver import EUROPE_PMC_API
from pyeuropepmc.features.fulltext.fulltext_client import FullTextClient
from pyeuropepmc.features.fulltext.rhetorical import RhetoricalHighlighter
from pyeuropepmc.features.fulltext.utils.xml_helpers import XMLHelper

pytestmark = pytest.mark.unit


def test_reference_resolver_uses_the_rest_search_endpoint():
    assert EUROPE_PMC_API == "https://www.ebi.ac.uk/europepmc/webservices/rest/search"


def test_analyze_download_with_invalid_id_and_output_dir_returns_the_report(tmp_path):
    client = FullTextClient(enable_cache=False)

    report = client.analyze_download("PMC", output_dir=str(tmp_path))

    assert report.overall_status == "failed"
    assert [p.name for p in tmp_path.iterdir()] == ["PMC_analysis.json"]


def test_pmcid_extraction_skips_records_without_a_pmc_id():
    client = FullTextClient(enable_cache=False)
    papers = [{"pmcid": None, "pmid": "1"}, {"pmid": "2"}, {"pmcid": "PMC123"}]

    assert client._extract_pmcids_from_papers(papers) == ["123"]


def test_inline_removal_keeps_the_same_digits_elsewhere_in_the_text():
    paragraph = ET.fromstring("<p>The doses were 1.5 and 1.6. See <sup>1</sup> for details.</p>")

    text = XMLHelper.get_text_without_inline_elements(paragraph)

    assert text == "The doses were 1.5 and 1.6. See  for details."


def test_inline_removal_keeps_the_tail_of_the_removed_element():
    paragraph = ET.fromstring("<p>Alpha<sup>a</sup> beta <b>bold<sup>b</sup></b> gamma</p>")

    assert XMLHelper.get_text_without_inline_elements(paragraph) == "Alpha beta bold gamma"


def test_sentence_offsets_point_into_the_original_text():
    text = "Intro sentence here.  Second sentence.\n\nThird sentence."

    document = RhetoricalHighlighter().highlight(text)

    assert len(document.sentences) == 3
    for sentence in document.sentences:
        assert text[sentence.start_char : sentence.end_char] == sentence.text
