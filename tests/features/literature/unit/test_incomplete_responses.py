"""Europe PMC search responses with missing or wrong-typed keys."""

from __future__ import annotations

from typing import Any

import pytest

from pyeuropepmc.core.error_codes import ErrorCodes
from pyeuropepmc.core.exceptions import ParsingError
from pyeuropepmc.features.literature.search_parser import EuropePMCParser

GOOD = {"id": "1", "title": "Good", "doi": "10.1234/good", "pubYear": "2021"}


@pytest.mark.parametrize(
    "response",
    [{"resultList": None}, {"resultList": []}, {"resultList": "none"}],
    ids=["null", "list", "string"],
)
def test_wrong_typed_result_list(response: dict[str, Any]) -> None:
    with pytest.raises(ParsingError) as excinfo:
        EuropePMCParser.parse_json(response)
    assert excinfo.value.error_code is ErrorCodes.PARSE003


@pytest.mark.parametrize(
    "bad",
    [
        {"authorList": None},
        {"authorList": {"author": ["a name"]}},
        {"journalInfo": None},
        {"pubYear": "unknown"},
        {"citedByCount": "many"},
        {"grantsList": {"grant": [None]}},
        {"fullTextUrlList": {"fullTextUrl": [None]}},
    ],
    ids=lambda bad: next(iter(bad)),
)
def test_a_bad_record_does_not_cost_the_others(bad: dict[str, Any]) -> None:
    (entry,) = EuropePMCParser.parse_search_results_with_entities([bad, GOOD])

    paper = entry["entity"]
    assert (paper.title, paper.doi, paper.publication_year) == ("Good", "10.1234/good", 2021)
