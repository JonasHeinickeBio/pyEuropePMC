"""Compare ``LiteratureMerger`` with the unoptimised fuzzy title pass it replaced."""

from difflib import SequenceMatcher
import random
from typing import Any

import pytest

from pyeuropepmc.features.enrich.merger import (
    DedupConfig,
    DedupMode,
    LiteratureMerger,
    MatchLevel,
    MergeRecord,
    MergeReport,
    _extract_author_last_names,
    _has_part_marker,
    _merge_two_papers,
    _normalize_journal_for_compare,
    _normalize_title_for_compare,
)

pytestmark = pytest.mark.unit


def _reference_similarity(t1: str, t2: str) -> float:
    n1 = _normalize_title_for_compare(t1)
    n2 = _normalize_title_for_compare(t2)
    base_sim = SequenceMatcher(None, n1, n2).ratio()
    if _has_part_marker(t1) != _has_part_marker(t2) and base_sim >= 0.80:
        base_sim *= 0.85
    return base_sim


class ReferenceMerger(LiteratureMerger):
    """Runs ``SequenceMatcher.ratio()`` on every pair inside the year window."""

    def _fuzzy_dedup_pass(  # noqa: C901
        self,
        papers: list[dict[str, Any]],
        report: MergeReport,
        similarity_threshold: float = 0.90,
        year_window: int = 2,
    ) -> tuple[list[dict[str, Any]], MergeReport]:
        cfg = self.config
        kept: list[tuple[int, str, int | None, set[str] | None, str | None]] = []
        removed_map: dict[int, int] = {}
        removed_scores: dict[int, float] = {}

        for idx, paper in enumerate(papers):
            title = paper.get("title")
            if not title or not isinstance(title, str):
                continue
            year = paper.get("publication_year")
            yr = int(year) if year else None
            a_set = _extract_author_last_names(paper) if cfg.require_author_overlap else None
            j_norm = (
                _normalize_journal_for_compare(paper.get("journal"))
                if cfg.require_journal_overlap
                else None
            )

            for kept_idx, kept_title, kept_yr, kept_a_set, kept_j_norm in kept:
                if yr is not None and kept_yr is not None and abs(yr - kept_yr) > year_window:
                    continue
                sim = _reference_similarity(title, kept_title)
                if sim < similarity_threshold:
                    continue
                if (
                    a_set
                    and kept_a_set
                    and len(a_set & kept_a_set) / len(a_set | kept_a_set) < 0.3
                ):
                    continue
                if j_norm is not None and kept_j_norm is not None and j_norm != kept_j_norm:
                    continue
                removed_map[idx] = kept_idx
                removed_scores[idx] = sim
                break
            else:
                kept.append((idx, title, yr, a_set, j_norm))

        for removed_idx, kept_idx in removed_map.items():
            report.records.append(
                MergeRecord(
                    kept_index=kept_idx,
                    removed_index=removed_idx,
                    match_level=MatchLevel.FUZZY_TITLE,
                    reason=(
                        f"Duplicate by fuzzy title (±{year_window}yr, "
                        f"sim={removed_scores[removed_idx]:.3f})"
                    ),
                    kept_source=papers[kept_idx].get("source"),
                    removed_source=papers[removed_idx].get("source"),
                    kept_title=papers[kept_idx].get("title"),
                    removed_title=papers[removed_idx].get("title"),
                    similarity_score=removed_scores[removed_idx],
                )
            )
            papers[kept_idx] = _merge_two_papers(
                papers[kept_idx],
                papers[removed_idx],
                preferences=cfg._field_preferences,
                keep_provenance=cfg.keep_provenance,
            )

        return [p for i, p in enumerate(papers) if i not in removed_map], report


_VOCABULARY = (
    "protein gene cell expression cancer patients treatment analysis study clinical "
    "immune response viral infection model risk outcomes therapy receptor signalling"
)
_WORDS = _VOCABULARY.split()
_NAMES = ["Smith, J", "Garcia, M", "Chen, L", "Okafor, N", "Weber, T", "Sato, K", "Silva, R"]
_JOURNALS = ["Cell", "Nature", "The Lancet", "BMJ", None]
_SOURCES = ["europepmc", "pubmed", "crossref", "openalex", "semanticscholar"]


def _edit(rng: random.Random, title: str) -> str:
    """Change between no and a fifth of the characters, around every threshold."""
    chars = list(title)
    for _ in range(rng.randint(0, max(1, len(chars) // 5))):
        pos = rng.randrange(len(chars))
        action = rng.randrange(3)
        if action == 0:
            chars[pos] = rng.choice("abcdefgh ")
        elif action == 1:
            chars.insert(pos, rng.choice("abcdefgh "))
        elif len(chars) > 1:
            del chars[pos]
    return "".join(chars)


def _records(count: int, seed: int) -> list[list[dict[str, Any]]]:
    """Result lists from several sources with every kind of duplicate."""
    rng = random.Random(seed)
    records: list[dict[str, Any]] = []
    for i in range(count):
        if records and rng.random() < 0.4:
            record = dict(rng.choice(records))
            kind = rng.choice(["identifier", "doi", "title", "title", "title"])
            if kind != "identifier":
                record.pop("pmid", None)
            if kind == "title":
                record.pop("doi", None)
                if record.get("title"):
                    record["title"] = _edit(rng, record["title"])
                    if rng.random() < 0.1:
                        record["title"] += rng.choice([" Part II", ": part 2", " (supplement)"])
                    if rng.random() < 0.3:
                        record["title"] = record["title"].upper() + "."
            if record.get("publication_year"):
                record["publication_year"] += rng.choice([0, 0, 0, 1, -1, 2, -2, 3, -4])
        else:
            # A few titles pass 200 characters, where SequenceMatcher drops popular ones
            length = rng.randint(30, 40) if rng.random() < 0.03 else rng.randint(3, 14)
            record = {
                "pmid": str(1_000_000 + i),
                "doi": f"10.1000/ref.{i}",
                "title": " ".join(rng.choice(_WORDS) for _ in range(length)),
                "authors": rng.sample(_NAMES, rng.randint(1, 3)),
                "journal": rng.choice(_JOURNALS),
                "publication_year": rng.randint(2010, 2022),
                "citation_count": rng.randrange(100),
            }
            for field, share in (("publication_year", 0.1), ("authors", 0.1), ("title", 0.03)):
                if rng.random() < share:
                    record.pop(field)
        record["source"] = rng.choice(_SOURCES)
        records.append(record)
    return [[r for r in records if r["source"] == source] for source in _SOURCES]


def _assert_same_output(count: int, seed: int, config: DedupConfig) -> None:
    merged, report = LiteratureMerger(config).merge_results(_records(count, seed))
    expected, expected_report = ReferenceMerger(config).merge_results(_records(count, seed))

    assert merged == expected
    assert [list(p) for p in merged] == [list(p) for p in expected]
    assert report.records == expected_report.records
    assert any(r.match_level == MatchLevel.FUZZY_TITLE for r in report.records)


@pytest.mark.parametrize("mode", list(DedupMode))
def test_same_output_as_reference(mode: DedupMode) -> None:
    _assert_same_output(400, seed=605, config=DedupConfig(mode=mode))


@pytest.mark.slow
@pytest.mark.timeout(1800)
@pytest.mark.parametrize("mode", list(DedupMode))
def test_same_output_as_reference_large(mode: DedupMode) -> None:
    _assert_same_output(3000, seed=606, config=DedupConfig(mode=mode))
