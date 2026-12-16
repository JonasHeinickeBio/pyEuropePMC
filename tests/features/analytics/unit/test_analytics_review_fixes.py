"""Regression tests for defects found in the source review of the analytics package."""

import pytest

from pyeuropepmc.features.analytics.analytics import (
    disease_comparison_trends,
    remove_duplicates,
)
from pyeuropepmc.utils.dependencies import is_dependency_available

pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(
        not is_dependency_available("pandas"), reason="skipped due to missing pandas"
    ),
]


def _papers():
    return [
        {"title": "A", "doi": "10.1/a", "citedByCount": 1},
        {"title": "A again", "doi": "10.1/a", "citedByCount": 9},
        {"title": "B", "doi": None, "citedByCount": 2},
        {"title": "C", "doi": "", "citedByCount": 3},
        {"title": "D", "citedByCount": 4},
    ]


@pytest.mark.parametrize("keep", ["first", "last", "most_cited"])
def test_remove_duplicates_keeps_every_paper_without_a_doi(keep):
    result = remove_duplicates(_papers(), method="doi", keep=keep)

    assert sorted(result["title"]) == sorted(
        ["A" if keep == "first" else "A again", "B", "C", "D"]
    )


def test_remove_duplicates_keeps_papers_with_an_empty_title():
    papers = [
        {"title": None},
        {"title": None},
        {"title": ""},
        {"title": ""},
        {"title": "x"},
        {"title": "X"},
    ]

    result = remove_duplicates(papers, method="title")

    assert len(result) == 5


def test_disease_without_terms_matches_no_paper():
    papers = [
        {"title": "long cov study", "pubYear": "2020"},
        {"title": "other", "pubYear": "2021"},
    ]

    result = disease_comparison_trends(papers, {"ME/CFS": [], "Long-COVID": ["long cov"]})

    assert result["ME/CFS"]["total_publications"] == 0
    assert result["Long-COVID"]["total_publications"] == 1
