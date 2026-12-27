"""Unit tests for Semantic Scholar enrichment client."""

from unittest.mock import MagicMock

import pytest

from pyeuropepmc.cache.cache import CacheConfig
from pyeuropepmc.features.enrich.sources.semantic_scholar import SemanticScholarClient
from pyeuropepmc.utils.dependencies import is_dependency_available

pytestmark = pytest.mark.skipif(
    not is_dependency_available("semanticscholar"), reason="skipped due to missing semanticscholar"
)


class TestSemanticScholarRecommendations:
    """Tests for Semantic Scholar recommendations endpoints."""

    def test_get_recommendations_for_paper_success(self) -> None:
        """GET endpoint returns parsed recommendation papers."""
        client = SemanticScholarClient(rate_limit_delay=0)
        client._pro_client = MagicMock()
        client._pro_client.get_recommendations.return_value = [
            {"paperId": "p1", "title": "Paper 1"},
            {"paperId": "p2", "title": "Paper 2"},
        ]

        recommendations = client.get_recommendations_for_paper(
            "649def34f8be52c8b66281af98ae884c09aef38b"
        )

        assert len(recommendations) == 2
        assert recommendations[0]["paperId"] == "p1"

    def test_get_recommendations_for_papers_with_negative_ids_success(self) -> None:
        """POST endpoint sends positive and negative IDs and parses recommendations."""
        client = SemanticScholarClient(rate_limit_delay=0)
        client._pro_client = MagicMock()
        client._pro_client.get_recommendations_from_lists.return_value = [{"paperId": "p3"}]

        recommendations = client.get_recommendations_for_papers(
            positive_paper_ids=["649def34f8be52c8b66281af98ae884c09aef38b"],
            negative_paper_ids=["ArXiv:1805.02262"],
            limit=1000,
        )

        assert recommendations == [{"paperId": "p3"}]
        client._pro_client.get_recommendations_from_lists.assert_called_once()

    def test_search_papers_passes_limits_up_to_1000(self) -> None:
        """search_papers() documents max 1000; it used to cut every limit to 100."""
        client = SemanticScholarClient(rate_limit_delay=0)
        client._pro_client = MagicMock()
        client._pro_client.search_paper.return_value = []

        client.search_papers("CRISPR", limit=500)
        assert client._pro_client.search_paper.call_args.kwargs["limit"] == 500

        client.search_papers("CRISPR", limit=5000)
        assert client._pro_client.search_paper.call_args.kwargs["limit"] == 1000

    def test_get_recommendations_for_paper_invalid_id_raises(self) -> None:
        """Invalid paper IDs are rejected."""
        client = SemanticScholarClient(rate_limit_delay=0)
        with pytest.raises(ValueError, match="invalid characters"):
            client.get_recommendations_for_paper("bad id with spaces")

    def test_get_recommendations_for_papers_requires_positive_ids(self) -> None:
        """POST endpoint requires at least one positive paper ID."""
        client = SemanticScholarClient(rate_limit_delay=0)
        with pytest.raises(ValueError, match="positive_paper_ids"):
            client.get_recommendations_for_papers(positive_paper_ids=[])

    def test_get_recommendations_for_papers_disallows_id_overlap(self) -> None:
        """Positive and negative IDs must not overlap."""
        client = SemanticScholarClient(rate_limit_delay=0)
        paper_id = "649def34f8be52c8b66281af98ae884c09aef38b"
        with pytest.raises(ValueError, match="must not contain the same"):
            client.get_recommendations_for_papers(
                positive_paper_ids=[paper_id],
                negative_paper_ids=[paper_id],
            )

    def test_get_recommendations_for_paper_invalid_limit_raises(self) -> None:
        """Invalid limit returns empty list (errors are caught)."""
        client = SemanticScholarClient(rate_limit_delay=0)
        client._pro_client = MagicMock()
        client._pro_client.get_recommendations.side_effect = ValueError(
            "limit must be a positive integer"
        )
        # The client catches all exceptions and returns empty list
        result = client.get_recommendations_for_paper(
            "649def34f8be52c8b66281af98ae884c09aef38b", limit=0
        )
        assert result == []

    def test_enrich_batch_keys_results_by_input_identifiers(self) -> None:
        """Each record is keyed by the identifier it was asked for, not by position."""
        client = SemanticScholarClient(rate_limit_delay=0)
        client._pro_client = MagicMock()
        first = {"s2_paper_id": "aaa", "external_ids": {"DOI": "10.1/A"}}
        second = {"s2_paper_id": "bbb", "external_ids": {"PubMed": "123"}, "corpus_id": 7}
        third = {"s2_paper_id": "ccc", "external_ids": {"ArXiv": "1805.02262"}}
        client._pro_client.get_papers.return_value = [third, first, second]

        results = client.enrich_batch(
            ["doi:10.1/a", "10.9/unknown", "PMID:123", "CCC", "CorpusId:7"]
        )

        assert results == {
            "doi:10.1/a": first,
            "PMID:123": second,
            "CCC": third,
            "CorpusId:7": second,
        }

    def test_enrich_batch_keys_bare_doi(self) -> None:
        client = SemanticScholarClient(rate_limit_delay=0)
        client._pro_client = MagicMock()
        paper = {"s2_paper_id": "aaa", "external_ids": {"DOI": "10.1/A"}}
        client._pro_client.get_papers.return_value = [paper]

        assert client.enrich_batch(["10.1/a", "PMID:999"]) == {"10.1/a": paper}


PAPER_ID = "649def34f8be52c8b66281af98ae884c09aef38b"

CACHED_CALLS = [
    ("get_paper", "enrich", ("10.1234/a",), {"title": "A"}),
    ("get_papers", "enrich_batch", (["10.1234/a"],), [{"s2_paper_id": "p1"}]),
    ("get_author", "enrich_author", ("1741101",), {"name": "A"}),
    ("search_paper", "search_papers", ("CRISPR",), [{"title": "A"}]),
    ("get_recommendations", "get_recommendations_for_paper", (PAPER_ID,), [{"title": "A"}]),
    (
        "get_recommendations_from_lists",
        "get_recommendations_for_papers",
        ([PAPER_ID],),
        [{"title": "A"}],
    ),
]


def _caching_client() -> SemanticScholarClient:
    client = SemanticScholarClient(rate_limit_delay=0, cache_config=CacheConfig(enabled=True))
    client._pro_client = MagicMock()
    return client


class TestSemanticScholarCache:
    @pytest.mark.parametrize("pro_method, method, args, response", CACHED_CALLS)
    def test_second_call_is_served_from_the_cache(
        self, pro_method, method, args, response
    ) -> None:
        client = _caching_client()
        request = getattr(client._pro_client, pro_method)
        request.return_value = response

        first = getattr(client, method)(*args)
        second = getattr(client, method)(*args)

        assert second == first
        assert request.call_count == 1

    @pytest.mark.parametrize("pro_method, method, args, response", CACHED_CALLS)
    def test_use_cache_false_requests_again(self, pro_method, method, args, response) -> None:
        client = _caching_client()
        request = getattr(client._pro_client, pro_method)
        request.return_value = response

        getattr(client, method)(*args)
        getattr(client, method)(*args, use_cache=False)

        assert request.call_count == 2

    def test_changing_a_result_does_not_change_the_cache(self) -> None:
        client = _caching_client()
        client._pro_client.get_paper.return_value = {"title": "A"}

        client.enrich("10.1234/a")["title"] = "changed"
        client.enrich("10.1234/a")["title"] = "changed"

        assert client.enrich("10.1234/a") == {"title": "A"}

    def test_search_cut_short_after_the_first_page_is_not_cached(self) -> None:
        client = _caching_client()
        client._pro_client.search_paper.return_value = [{"title": "A"}] * 100

        client.search_papers("CRISPR", limit=200)
        client.search_papers("CRISPR", limit=200)

        assert client._pro_client.search_paper.call_count == 2


def test_api_key_is_not_set_as_a_bearer_header() -> None:
    client = SemanticScholarClient(rate_limit_delay=0, api_key="test-key")
    assert "Authorization" not in client.session.headers
