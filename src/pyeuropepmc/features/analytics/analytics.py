"""
Analytics utilities for Europe PMC search results.

This module provides functions for analyzing and processing Europe PMC search results,
including publication year distribution, citation patterns, duplicate detection,
and quality metrics computation. It also provides utilities to convert results
to pandas DataFrames for further analysis.
"""

from __future__ import annotations

from collections import Counter
from itertools import combinations
import logging
import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pandas as pd

logger = logging.getLogger("pyeuropepmc.analytics")
logger.addHandler(logging.NullHandler())


def _extract_journal_title(paper: dict[str, Any]) -> str:
    """Extract journal title from paper data."""
    journal_title = paper.get("journalTitle", "")
    if not journal_title:
        # Try nested structure for core results
        journal_info = paper.get("journalInfo", {})
        if isinstance(journal_info, dict):
            journal = journal_info.get("journal", {})
            if isinstance(journal, dict):
                journal_title = journal.get("title", "")
    return str(journal_title) if journal_title else ""


def _extract_publisher(paper: dict[str, Any]) -> str:
    """Extract publisher information for preprints."""
    book_details = paper.get("bookOrReportDetails", {})
    return book_details.get("publisher", "") if book_details else ""


def _extract_mesh_terms(paper: dict[str, Any]) -> str:
    """Extract and flatten MeSH terms."""
    mesh_terms = []
    mesh_list = paper.get("meshHeadingList", {}).get("meshHeading", [])
    if isinstance(mesh_list, list):
        for mesh in mesh_list:
            if isinstance(mesh, dict) and "descriptorName" in mesh:
                term = mesh["descriptorName"]
                if mesh.get("majorTopic_YN") == "Y":
                    term += "*"  # Mark major topics
                mesh_terms.append(term)
    return "; ".join(mesh_terms) if mesh_terms else ""


def _extract_grants(paper: dict[str, Any]) -> str:
    """Extract and flatten grant information."""
    grants = []
    grant_list = paper.get("grantsList", {}).get("grant", [])
    if isinstance(grant_list, list):
        for grant in grant_list:
            if isinstance(grant, dict) and "agency" in grant:
                grants.append(grant["agency"])
    return "; ".join(grants) if grants else ""


def to_dataframe(papers: list[dict[str, Any]]) -> pd.DataFrame:
    """
    Convert list of papers to pandas DataFrame.

    Parameters
    ----------
    papers : list[dict[str, Any]]
        List of paper dictionaries from Europe PMC API.

    Returns
    -------
    pd.DataFrame
        DataFrame with paper information.

    Examples
    --------
    >>> from pyeuropepmc.features.analytics.analytics import to_dataframe
    >>> df = to_dataframe(papers)
    >>> print(df.head())
    """
    import pandas as pd

    if not papers:
        return pd.DataFrame()

    df_data = []
    for paper in papers:
        try:
            row = {
                "id": paper.get("id"),
                "source": paper.get("source"),
                "title": paper.get("title", ""),
                "authorString": paper.get("authorString", ""),
                "journalTitle": _extract_journal_title(paper),
                "pubYear": paper.get("pubYear"),
                "pubType": _flatten_pub_type(paper),
                "isOpenAccess": paper.get("isOpenAccess", "N"),
                "citedByCount": int(paper.get("citedByCount", 0)),
                "doi": paper.get("doi"),
                "pmid": paper.get("pmid"),
                "pmcid": paper.get("pmcid"),
                "abstractText": paper.get("abstractText", ""),
                "hasAbstract": bool(paper.get("abstractText", "").strip()),
                "hasPDF": paper.get("hasPDF", "N") == "Y",
                "inPMC": paper.get("inPMC", "N") == "Y",
                "inEPMC": paper.get("inEPMC", "N") == "Y",
                "language": paper.get("language", ""),
                "pageInfo": paper.get("pageInfo", ""),
                "affiliation": paper.get("affiliation", ""),
                "meshTerms": _extract_mesh_terms(paper),
                "grants": _extract_grants(paper),
                "publisher": _extract_publisher(paper),
                "firstPublicationDate": paper.get("firstPublicationDate", ""),
                "hasReferences": paper.get("hasReferences", "N") == "Y",
                "hasTextMinedTerms": paper.get("hasTextMinedTerms", "N") == "Y",
                "hasDbCrossReferences": paper.get("hasDbCrossReferences", "N") == "Y",
            }
            df_data.append(row)
        except Exception as e:
            logger.exception(f"Error converting paper id={paper.get('id')} to DataFrame: {e}")

    return pd.DataFrame(df_data)


def _flatten_pub_type(paper: dict[str, Any]) -> str:
    """Flatten publication type from various possible structures."""
    try:
        pub_types = []
        pub_type_list = paper.get("pubTypeList", {}).get("pubType", [])
        if isinstance(pub_type_list, str):
            pub_types.append(pub_type_list)
        elif isinstance(pub_type_list, list):
            pub_types.extend(str(pt) for pt in pub_type_list)

        top_pub_type = paper.get("pubType")
        if top_pub_type:
            if isinstance(top_pub_type, str):
                pub_types.append(top_pub_type)
            elif isinstance(top_pub_type, list):
                pub_types.extend(str(pt) for pt in top_pub_type)

        return "; ".join(pub_types) if pub_types else ""
    except Exception:
        return ""


def publication_year_distribution(
    papers: list[dict[str, Any]] | pd.DataFrame,
) -> pd.Series:
    """
    Calculate publication year distribution from papers.

    Parameters
    ----------
    papers : list[dict[str, Any]] | pd.DataFrame
        List of papers or DataFrame with paper data.

    Returns
    -------
    pd.Series
        Series with year as index and count as values, sorted by year.

    Examples
    --------
    >>> from pyeuropepmc.features.analytics.analytics import publication_year_distribution
    >>> dist = publication_year_distribution(papers)
    >>> print(dist)
    """
    import pandas as pd

    df = to_dataframe(papers) if isinstance(papers, list) else papers

    if df.empty or "pubYear" not in df.columns:
        return pd.Series(dtype=int)

    # Convert pubYear to numeric, dropping NaN values
    year_series = pd.to_numeric(df["pubYear"], errors="coerce").dropna()
    return year_series.value_counts().sort_index()


def citation_statistics(
    papers: list[dict[str, Any]] | pd.DataFrame,
) -> dict[str, Any]:
    """
    Calculate citation statistics for papers.

    Parameters
    ----------
    papers : list[dict[str, Any]] | pd.DataFrame
        List of papers or DataFrame with paper data.

    Returns
    -------
    dict[str, Any]
        Dictionary containing citation statistics:
        - total_papers: Total number of papers
        - mean_citations: Mean number of citations
        - median_citations: Median number of citations
        - std_citations: Standard deviation of citations
        - min_citations: Minimum citations
        - max_citations: Maximum citations
        - total_citations: Total citations across all papers
        - papers_with_citations: Number of papers with at least one citation
        - papers_without_citations: Number of papers with zero citations
        - citation_distribution: Distribution of citations by percentile

    Examples
    --------
    >>> from pyeuropepmc.features.analytics.analytics import citation_statistics
    >>> stats = citation_statistics(papers)
    >>> print(f"Mean citations: {stats['mean_citations']:.2f}")
    """
    df = to_dataframe(papers) if isinstance(papers, list) else papers

    if df.empty or "citedByCount" not in df.columns:
        return {
            "total_papers": 0,
            "mean_citations": 0.0,
            "median_citations": 0.0,
            "std_citations": 0.0,
            "min_citations": 0,
            "max_citations": 0,
            "total_citations": 0,
            "papers_with_citations": 0,
            "papers_without_citations": 0,
            "citation_distribution": {},
        }

    citations = df["citedByCount"].astype(int)

    return {
        "total_papers": len(citations),
        "mean_citations": float(citations.mean()),
        "median_citations": float(citations.median()),
        "std_citations": float(citations.std()),
        "min_citations": int(citations.min()),
        "max_citations": int(citations.max()),
        "total_citations": int(citations.sum()),
        "papers_with_citations": int((citations > 0).sum()),
        "papers_without_citations": int((citations == 0).sum()),
        "citation_distribution": {
            "25th_percentile": float(citations.quantile(0.25)),
            "50th_percentile": float(citations.quantile(0.50)),
            "75th_percentile": float(citations.quantile(0.75)),
            "90th_percentile": float(citations.quantile(0.90)),
            "95th_percentile": float(citations.quantile(0.95)),
        },
    }


def detect_duplicates(
    papers: list[dict[str, Any]] | pd.DataFrame,
    method: str = "title",
) -> list[list[int]]:
    """
    Detect duplicate papers based on various criteria.

    Parameters
    ----------
    papers : list[dict[str, Any]] | pd.DataFrame
        List of papers or DataFrame with paper data.
    method : str, default="title"
        Method to detect duplicates. Options:
        - "title": Exact title match (case-insensitive)
        - "doi": Exact DOI match
        - "pmid": Exact PMID match
        - "pmcid": Exact PMCID match

    Returns
    -------
    list[list[int]]
        List of lists, where each inner list contains indices of duplicate papers.

    Examples
    --------
    >>> from pyeuropepmc.features.analytics.analytics import detect_duplicates
    >>> duplicates = detect_duplicates(papers, method="title")
    >>> print(f"Found {len(duplicates)} sets of duplicates")
    """
    import pandas as pd

    df = to_dataframe(papers) if isinstance(papers, list) else papers

    if df.empty:
        return []

    # Map method to column name
    column_map = {
        "title": "title",
        "doi": "doi",
        "pmid": "pmid",
        "pmcid": "pmcid",
    }

    if method not in column_map:
        raise ValueError(f"Invalid method '{method}'. Choose from: {list(column_map.keys())}")

    column = column_map[method]
    if column not in df.columns:
        return []

    # For title, normalize to lowercase for comparison
    if method == "title":
        df_copy = df.copy()
        df_copy["_normalized"] = df_copy[column].str.lower().str.strip()
        column = "_normalized"
    else:
        df_copy = df

    # Find duplicates
    duplicates_list = []
    seen_groups = set()

    for value in df_copy[column].dropna().unique():
        if not value or pd.isna(value):
            continue

        indices = df_copy[df_copy[column] == value].index.tolist()
        if len(indices) > 1:
            indices_tuple = tuple(sorted(indices))
            if indices_tuple not in seen_groups:
                seen_groups.add(indices_tuple)
                duplicates_list.append(indices)

    return duplicates_list


def remove_duplicates(
    papers: list[dict[str, Any]] | pd.DataFrame,
    method: str = "title",
    keep: str = "first",
) -> pd.DataFrame:
    """
    Remove duplicate papers.

    Parameters
    ----------
    papers : list[dict[str, Any]] | pd.DataFrame
        List of papers or DataFrame with paper data.
    method : str, default="title"
        Method to detect duplicates. Options: "title", "doi", "pmid", "pmcid"
    keep : str, default="first"
        Which duplicate to keep:
        - "first": Keep first occurrence
        - "last": Keep last occurrence
        - "most_cited": Keep the one with most citations

    Returns
    -------
    pd.DataFrame
        DataFrame with duplicates removed.

    Examples
    --------
    >>> from pyeuropepmc.features.analytics.analytics import remove_duplicates
    >>> unique_papers = remove_duplicates(papers, method="title", keep="most_cited")
    """

    df = to_dataframe(papers) if isinstance(papers, list) else papers.copy()

    if df.empty:
        return df

    column_map = {
        "title": "title",
        "doi": "doi",
        "pmid": "pmid",
        "pmcid": "pmcid",
    }

    if method not in column_map:
        raise ValueError(f"Invalid method '{method}'. Choose from: {list(column_map.keys())}")

    column = column_map[method]
    if column not in df.columns:
        return df

    # For title, normalize to lowercase for comparison
    if method == "title":
        df["_normalized"] = df[column].str.lower().str.strip()
        subset_col = "_normalized"
    else:
        subset_col = column

    # Papers without the key are all kept: drop_duplicates would treat their missing values
    # as equal to each other and reduce them to one row.
    def drop_repeated(frame: pd.DataFrame, keep_value: Any) -> pd.DataFrame:
        has_key = frame[subset_col].notna() & (frame[subset_col].astype(str).str.strip() != "")
        repeated = frame.duplicated(subset=subset_col, keep=keep_value) & has_key
        return frame[~repeated]

    if keep == "most_cited":
        # Sort by citations descending, then keep first (most cited)
        df = df.sort_values("citedByCount", ascending=False)
        df = drop_repeated(df, "first")
        df = df.sort_index()
    else:
        # keep should be "first" or "last"
        keep_value = "first" if keep not in ["first", "last"] else keep
        df = drop_repeated(df, keep_value)

    # Clean up temporary column
    if method == "title" and "_normalized" in df.columns:
        df = df.drop(columns=["_normalized"])

    return df


def quality_metrics(papers: list[dict[str, Any]] | pd.DataFrame) -> dict[str, Any]:
    """
    Calculate quality metrics for papers.

    Parameters
    ----------
    papers : list[dict[str, Any]] | pd.DataFrame
        List of papers or DataFrame with paper data.

    Returns
    -------
    dict[str, Any]
        Dictionary containing quality metrics:
        - total_papers: Total number of papers
        - open_access_count: Number of open access papers
        - open_access_percentage: Percentage of open access papers
        - with_abstract_count: Number of papers with abstracts
        - with_abstract_percentage: Percentage with abstracts
        - with_doi_count: Number of papers with DOI
        - with_doi_percentage: Percentage with DOI
        - in_pmc_count: Number of papers in PMC
        - in_pmc_percentage: Percentage in PMC
        - with_pdf_count: Number of papers with PDF available
        - with_pdf_percentage: Percentage with PDF
        - peer_reviewed_estimate: Estimated peer-reviewed papers (based on pub type)

    Examples
    --------
    >>> from pyeuropepmc.features.analytics.analytics import quality_metrics
    >>> metrics = quality_metrics(papers)
    >>> print(f"Open access: {metrics['open_access_percentage']:.1f}%")
    """
    import pandas as pd

    df = to_dataframe(papers) if isinstance(papers, list) else papers

    if df.empty:
        return {
            "total_papers": 0,
            "open_access_count": 0,
            "open_access_percentage": 0.0,
            "with_abstract_count": 0,
            "with_abstract_percentage": 0.0,
            "with_doi_count": 0,
            "with_doi_percentage": 0.0,
            "in_pmc_count": 0,
            "in_pmc_percentage": 0.0,
            "with_pdf_count": 0,
            "with_pdf_percentage": 0.0,
            "peer_reviewed_estimate": 0,
            "peer_reviewed_percentage": 0.0,
        }

    total = len(df)

    # Open access
    open_access_count = int((df["isOpenAccess"] == "Y").sum())

    # Abstract
    with_abstract_count = int(df.get("hasAbstract", pd.Series([False] * total)).sum())

    # DOI
    with_doi_count = int(df["doi"].notna().sum())

    # In PMC
    in_pmc_count = int(df.get("inPMC", pd.Series([False] * total)).sum())

    # With PDF
    with_pdf_count = int(df.get("hasPDF", pd.Series([False] * total)).sum())

    # Estimate peer-reviewed based on publication type
    peer_reviewed_types = [
        "journal article",
        "research article",
        "review",
        "systematic review",
        "clinical trial",
        "case reports",
    ]
    peer_reviewed_count = 0
    if "pubType" in df.columns:
        for pub_type_str in df["pubType"]:
            if pd.notna(pub_type_str):
                pub_type_lower = str(pub_type_str).lower()
                if any(prt in pub_type_lower for prt in peer_reviewed_types):
                    peer_reviewed_count += 1

    return {
        "total_papers": total,
        "open_access_count": open_access_count,
        "open_access_percentage": (open_access_count / total * 100) if total > 0 else 0.0,
        "with_abstract_count": with_abstract_count,
        "with_abstract_percentage": (with_abstract_count / total * 100) if total > 0 else 0.0,
        "with_doi_count": with_doi_count,
        "with_doi_percentage": (with_doi_count / total * 100) if total > 0 else 0.0,
        "in_pmc_count": in_pmc_count,
        "in_pmc_percentage": (in_pmc_count / total * 100) if total > 0 else 0.0,
        "with_pdf_count": with_pdf_count,
        "with_pdf_percentage": (with_pdf_count / total * 100) if total > 0 else 0.0,
        "peer_reviewed_estimate": peer_reviewed_count,
        "peer_reviewed_percentage": (peer_reviewed_count / total * 100) if total > 0 else 0.0,
    }


def publication_type_distribution(
    papers: list[dict[str, Any]] | pd.DataFrame,
) -> pd.Series:
    """
    Calculate publication type distribution.

    Parameters
    ----------
    papers : list[dict[str, Any]] | pd.DataFrame
        List of papers or DataFrame with paper data.

    Returns
    -------
    pd.Series
        Series with publication type as index and count as values.

    Examples
    --------
    >>> from pyeuropepmc.features.analytics.analytics import publication_type_distribution
    >>> dist = publication_type_distribution(papers)
    >>> print(dist.head())
    """
    import pandas as pd

    df = to_dataframe(papers) if isinstance(papers, list) else papers

    if df.empty or "pubType" not in df.columns:
        return pd.Series(dtype=int)

    # Split multiple types and count them
    all_types = []
    for pub_type_str in df["pubType"].dropna():
        if pub_type_str:
            types = [t.strip() for t in str(pub_type_str).split(";")]
            all_types.extend(types)

    return pd.Series(Counter(all_types)).sort_values(ascending=False)


def journal_distribution(
    papers: list[dict[str, Any]] | pd.DataFrame, top_n: int = 10
) -> pd.Series:
    """
    Calculate journal distribution (top N journals).

    Parameters
    ----------
    papers : list[dict[str, Any]] | pd.DataFrame
        List of papers or DataFrame with paper data.
    top_n : int, default=10
        Number of top journals to return.

    Returns
    -------
    pd.Series
        Series with journal name as index and count as values.

    Examples
    --------
    >>> from pyeuropepmc.features.analytics.analytics import journal_distribution
    >>> dist = journal_distribution(papers, top_n=15)
    >>> print(dist)
    """
    import pandas as pd

    df = to_dataframe(papers) if isinstance(papers, list) else papers

    if df.empty or "journalTitle" not in df.columns:
        return pd.Series(dtype=int)

    # Filter out empty, None, or invalid journal titles
    valid_journals = df["journalTitle"].str.strip()
    valid_journals = valid_journals[
        (valid_journals != "")
        & (valid_journals.notna())
        & (valid_journals.str.lower() != "journaltitle")  # Filter out literal "journalTitle"
        & (valid_journals.str.lower() != "journal title")  # Filter out variations
        & (valid_journals.str.len() > 2)  # Filter out very short titles
    ]

    return valid_journals.value_counts().head(top_n)


def author_statistics(
    papers: list[dict[str, Any]] | pd.DataFrame, top_n: int = 10
) -> dict[str, Any]:
    """
    Calculate author statistics from papers.

    Parameters
    ----------
    papers : list[dict[str, Any]] | pd.DataFrame
        List of papers or DataFrame with paper data.
    top_n : int, default=10
        Number of top authors to return in statistics.

    Returns
    -------
    dict[str, Any]
        Dictionary containing author statistics:
        - total_authors: Total unique authors across all papers
        - total_author_mentions: Total author mentions (including duplicates)
        - avg_authors_per_paper: Average number of authors per paper
        - max_authors_per_paper: Maximum authors on a single paper
        - min_authors_per_paper: Minimum authors on a single paper
        - single_author_papers: Number of single-author papers
        - multi_author_papers: Number of multi-author papers
        - top_authors: Series with top N most prolific authors
        - author_collaboration_patterns: Dict with collaboration statistics

    Examples
    --------
    >>> from pyeuropepmc.features.analytics.analytics import author_statistics
    >>> stats = author_statistics(papers, top_n=15)
    >>> print(f"Total authors: {stats['total_authors']}")
    >>> print(f"Average authors per paper: {stats['avg_authors_per_paper']:.1f}")
    >>> print("Top authors:")
    >>> print(stats['top_authors'])
    """
    import pandas as pd

    df = to_dataframe(papers) if isinstance(papers, list) else papers

    if df.empty or "authorString" not in df.columns:
        return {
            "total_authors": 0,
            "total_author_mentions": 0,
            "avg_authors_per_paper": 0.0,
            "max_authors_per_paper": 0,
            "min_authors_per_paper": 0,
            "single_author_papers": 0,
            "multi_author_papers": 0,
            "top_authors": pd.Series(dtype=int),
            "author_collaboration_patterns": {},
        }

    # Parse authors from authorString
    all_authors = []
    author_counts_per_paper = []

    for author_str in df["authorString"].dropna():
        if author_str and author_str.strip():
            # Split by comma and clean up
            authors = [author.strip() for author in str(author_str).split(",") if author.strip()]
            all_authors.extend(authors)
            author_counts_per_paper.append(len(authors))
        else:
            author_counts_per_paper.append(0)

    if not all_authors:
        return {
            "total_authors": 0,
            "total_author_mentions": 0,
            "avg_authors_per_paper": 0.0,
            "max_authors_per_paper": 0,
            "min_authors_per_paper": 0,
            "single_author_papers": 0,
            "multi_author_papers": 0,
            "top_authors": pd.Series(dtype=int),
            "author_collaboration_patterns": {},
        }

    # Calculate basic statistics
    total_author_mentions = len(all_authors)
    unique_authors = len(set(all_authors))
    avg_authors_per_paper = total_author_mentions / len(df) if len(df) > 0 else 0.0

    author_counts = pd.Series(author_counts_per_paper)
    max_authors = int(author_counts.max()) if not author_counts.empty else 0
    min_authors = int(author_counts.min()) if not author_counts.empty else 0

    single_author_papers = int((author_counts == 1).sum())
    multi_author_papers = int((author_counts > 1).sum())

    # Top authors
    author_freq = pd.Series(Counter(all_authors)).sort_values(ascending=False)
    top_authors = author_freq.head(top_n)

    # Collaboration patterns
    collaboration_patterns = {
        "solo_authors": int((author_counts == 1).sum()),
        "two_author_papers": int((author_counts == 2).sum()),
        "three_author_papers": int((author_counts == 3).sum()),
        "four_or_more_author_papers": int((author_counts >= 4).sum()),
        "avg_collaboration_size": (
            float(author_counts[author_counts > 1].mean()) if (author_counts > 1).any() else 0.0
        ),
    }

    return {
        "total_authors": unique_authors,
        "total_author_mentions": total_author_mentions,
        "avg_authors_per_paper": round(avg_authors_per_paper, 2),
        "max_authors_per_paper": max_authors,
        "min_authors_per_paper": min_authors,
        "single_author_papers": single_author_papers,
        "multi_author_papers": multi_author_papers,
        "top_authors": top_authors,
        "author_collaboration_patterns": collaboration_patterns,
    }


def geographic_analysis(
    papers: list[dict[str, Any]] | pd.DataFrame, top_n: int = 10
) -> dict[str, Any]:
    """
    Analyze geographic and institutional distributions from paper affiliations.

    Parameters
    ----------
    papers : list[dict[str, Any]] | pd.DataFrame
        List of papers or DataFrame with paper data.
    top_n : int, default=10
        Number of top countries/institutions to return.

    Returns
    -------
    dict[str, Any]
        Dictionary containing geographic and institutional statistics.

    Examples
    --------
    >>> from pyeuropepmc.features.analytics.analytics import geographic_analysis
    >>> geo_stats = geographic_analysis(papers, top_n=15)
    >>> print(f"Top country: {geo_stats['top_countries'].index[0]}")
    """
    import pandas as pd

    df = to_dataframe(papers) if isinstance(papers, list) else papers

    if df.empty:
        return _empty_geographic_result()

    total_papers = len(df)
    papers_with_affiliation = int(df["affiliation"].notna().sum())

    # Parse all affiliations
    parsed_data = _parse_all_affiliations(df["affiliation"].dropna())

    # Calculate distributions
    country_distribution = pd.Series(Counter(parsed_data["countries"])).sort_values(
        ascending=False
    )
    institution_distribution = pd.Series(Counter(parsed_data["institutions"])).sort_values(
        ascending=False
    )

    # Calculate international collaboration rate
    international_collaboration_rate = _calculate_collaboration_rate(
        parsed_data["multi_country_count"], papers_with_affiliation
    )

    return {
        "country_distribution": country_distribution,
        "institution_distribution": institution_distribution,
        "top_countries": country_distribution.head(top_n),
        "top_institutions": institution_distribution.head(top_n),
        "international_collaboration_rate": international_collaboration_rate,
        "papers_with_affiliation": papers_with_affiliation,
        "total_papers": total_papers,
    }


def _empty_geographic_result() -> dict[str, Any]:
    """Return empty result structure for geographic analysis."""
    import pandas as pd

    empty_series = pd.Series(dtype=int)
    return {
        "country_distribution": empty_series,
        "institution_distribution": empty_series,
        "top_countries": empty_series,
        "top_institutions": empty_series,
        "international_collaboration_rate": 0.0,
        "papers_with_affiliation": 0,
        "total_papers": 0,
    }


def _parse_all_affiliations(affiliations: pd.Series) -> dict[str, Any]:
    """Parse affiliation strings to extract countries and institutions."""
    countries = []
    institutions = []
    multi_country_count = 0

    for affiliation_str in affiliations:
        if not affiliation_str or str(affiliation_str).strip() == "":
            continue

        paper_data = _parse_single_affiliation(affiliation_str)
        countries.extend(paper_data["countries"])
        institutions.extend(paper_data["institutions"])

        if len(paper_data["countries"]) > 1:
            multi_country_count += 1

    return {
        "countries": countries,
        "institutions": institutions,
        "multi_country_count": multi_country_count,
    }


def _parse_single_affiliation(affiliation_str: str) -> dict[str, list[str]]:
    """Parse a single affiliation string."""
    affiliations = _split_affiliations(affiliation_str)
    countries = set()
    institutions = []

    for aff in affiliations:
        country = _extract_country_from_affiliation(aff)
        if country:
            countries.add(country)

        institution = _extract_institution_from_affiliation(aff)
        if institution:
            institutions.append(institution)

    return {
        "countries": list(countries),
        "institutions": institutions,
    }


def _split_affiliations(affiliation_str: str) -> list[str]:
    """Split affiliation string into individual affiliations."""
    return [
        aff.strip() for aff in str(affiliation_str).replace("\n", ";").split(";") if aff.strip()
    ]


def _extract_country_from_affiliation(affiliation: str) -> str:
    """Extract country from a single affiliation string."""
    parts = [part.strip() for part in affiliation.split(",")]
    if len(parts) >= 2:
        country = parts[-1]
        return _normalize_country(country)
    return ""


def _extract_institution_from_affiliation(affiliation: str) -> str:
    """Extract institution from a single affiliation string."""
    # Remove email addresses
    affiliation = " ".join(word for word in affiliation.split() if "@" not in word)

    parts = [part.strip() for part in affiliation.split(",")]
    if not parts:
        return ""

    institution = parts[0]
    return _clean_institution_name(institution)


def _clean_institution_name(institution: str) -> str:
    """Clean and normalize institution name."""
    if not institution or len(institution) < 3:
        return ""

    # Remove common prefixes
    prefixes_to_remove = [
        "Department of",
        "Institute of",
        "Center for",
        "Centre for",
        "Laboratory of",
    ]
    for prefix in prefixes_to_remove:
        institution = institution.replace(prefix, "").strip()

    # Skip if it looks like a department only
    if institution.lower().startswith(("dept", "department", "lab")):
        return ""

    return institution


def _calculate_collaboration_rate(multi_country_count: int, total_with_affiliation: int) -> float:
    """Calculate international collaboration rate."""
    if total_with_affiliation == 0:
        return 0.0
    return round((multi_country_count / total_with_affiliation * 100), 2)


def _normalize_country(country: str) -> str:
    """Normalize country names for consistent analysis."""
    if not country:
        return ""

    # The country is the last comma-separated part of an affiliation, which ends in a full stop
    # ("Ethiopia.", "U.S.A."): without the dots "USA" and "Usa." would be different countries.
    country = country.replace(".", "").strip().title()

    # Common country name mappings
    country_mappings = {
        "Usa": "United States",
        "Us": "United States",
        "U.S.A.": "United States",
        "U.S.": "United States",
        "America": "United States",
        "Uk": "United Kingdom",
        "U.K.": "United Kingdom",
        "England": "United Kingdom",
        "Scotland": "United Kingdom",
        "Wales": "United Kingdom",
        "Northern Ireland": "United Kingdom",
        "Deutschland": "Germany",
        "Italia": "Italy",
        "España": "Spain",
        "France": "France",
        "China": "China",
        "Japan": "Japan",
        "Canada": "Canada",
        "Australia": "Australia",
        "Netherlands": "Netherlands",
        "Sweden": "Sweden",
        "Norway": "Norway",
        "Denmark": "Denmark",
        "Finland": "Finland",
        "Switzerland": "Switzerland",
        "Austria": "Austria",
        "Belgium": "Belgium",
        "Portugal": "Portugal",
        "Ireland": "Ireland",
        "Poland": "Poland",
        "Czech Republic": "Czech Republic",
        "Hungary": "Hungary",
        "Greece": "Greece",
        "Turkey": "Turkey",
        "Israel": "Israel",
        "South Korea": "South Korea",
        "Brazil": "Brazil",
        "India": "India",
        "Russia": "Russia",
        "South Africa": "South Africa",
        "Mexico": "Mexico",
        "Argentina": "Argentina",
        "Chile": "Chile",
    }

    return country_mappings.get(country, country)


def _count_access_types(df: pd.DataFrame, total: int) -> tuple[int, int]:
    """Count open access and closed access papers."""
    import pandas as pd

    oa_col = df["isOpenAccess"] if "isOpenAccess" in df.columns else pd.Series(["N"] * total)
    open_access_count = int((oa_col == "Y").sum())
    closed_access_count = total - open_access_count
    return open_access_count, closed_access_count


def _count_fulltext_availability(
    df: pd.DataFrame,
    papers: list[dict[str, Any]] | pd.DataFrame,
    total: int,
) -> int:
    """Count papers with fulltext available via API."""
    import pandas as pd

    has_fulltext = pd.Series([False] * total, index=df.index)
    if "hasPDF" in df.columns:
        has_fulltext = has_fulltext | df["hasPDF"].fillna(False).astype(bool)
    if "inPMC" in df.columns:
        has_fulltext = has_fulltext | df["inPMC"].fillna(False).astype(bool)
    if "inEPMC" in df.columns:
        has_fulltext = has_fulltext | df["inEPMC"].fillna(False).astype(bool)

    if isinstance(papers, list):
        for i, paper in enumerate(papers):
            if i < total and paper.get("hasFullText") == "Y":
                has_fulltext.iloc[i] = True

    return int(has_fulltext.sum())


def _count_license_distribution(
    df: pd.DataFrame,
    papers: list[dict[str, Any]] | pd.DataFrame,
) -> dict[str, int]:
    """Count and normalize license distribution from papers."""
    license_dist: dict[str, int] = {}
    if "license" in df.columns:
        for lic in df["license"].dropna():
            lic_str = str(lic).strip()
            if lic_str and lic_str.lower() not in ("", "none", "null", "n/a"):
                lic_normalized = _normalize_license(lic_str)
                license_dist[lic_normalized] = license_dist.get(lic_normalized, 0) + 1

    # For raw papers, also check for 'license' field at top level
    if isinstance(papers, list) and not license_dist:
        for paper in papers:
            lic = paper.get("license", "")
            if lic and str(lic).strip().lower() not in ("", "none", "null", "n/a"):
                lic_normalized = _normalize_license(str(lic).strip())
                license_dist[lic_normalized] = license_dist.get(lic_normalized, 0) + 1
    return license_dist


def _count_fulltext_breakdown(
    df: pd.DataFrame, has_fulltext_api_count: int, total: int
) -> dict[str, int]:
    """Count fulltext availability breakdown by source type."""
    breakdown: dict[str, int] = {"pdf": 0, "pmc": 0, "epmc": 0, "none": 0}
    if "hasPDF" in df.columns:
        breakdown["pdf"] = int(df["hasPDF"].fillna(False).astype(bool).sum())
    if "inPMC" in df.columns:
        breakdown["pmc"] = int(df["inPMC"].fillna(False).astype(bool).sum())
    if "inEPMC" in df.columns:
        breakdown["epmc"] = int(df["inEPMC"].fillna(False).astype(bool).sum())
    breakdown["none"] = total - has_fulltext_api_count
    return breakdown


def access_distribution(
    papers: list[dict[str, Any]] | pd.DataFrame,
    top_n_licenses: int = 10,
) -> dict[str, Any]:
    """
    Analyze access and license distribution of papers.

    Parameters
    ----------
    papers : list[dict[str, Any]] | pd.DataFrame
        List of papers or DataFrame with paper data.
    top_n_licenses : int, default=10
        Number of top licenses to return.

    Returns
    -------
    dict[str, Any]
        Dictionary containing access and license distribution:
        - total_papers: Total number of papers
        - open_access_count / open_access_percentage: OA stats
        - closed_access_count / closed_access_percentage: Closed access stats
        - has_fulltext_api_count / has_fulltext_api_percentage: Fulltext availability
        - no_fulltext_api_count / no_fulltext_api_percentage: No fulltext
        - license_distribution: All licenses with counts
        - license_top_n: Top N licenses as pd.Series
        - fulltext_availability_breakdown: PDF, HTML, PMC, none

    Examples
    --------
    >>> from pyeuropepmc.features.analytics.analytics import access_distribution
    >>> stats = access_distribution(papers)
    >>> print(f"Open access: {stats['open_access_percentage']:.1f}%")
    """
    import pandas as pd

    df = to_dataframe(papers) if isinstance(papers, list) else papers

    if df.empty:
        return {
            "total_papers": 0,
            "open_access_count": 0,
            "open_access_percentage": 0.0,
            "closed_access_count": 0,
            "closed_access_percentage": 0.0,
            "has_fulltext_api_count": 0,
            "has_fulltext_api_percentage": 0.0,
            "no_fulltext_api_count": 0,
            "no_fulltext_api_percentage": 0.0,
            "license_distribution": {},
            "license_top_n": pd.Series(dtype=int),
            "fulltext_availability_breakdown": {},
        }

    total = len(df)
    open_access_count, closed_access_count = _count_access_types(df, total)
    has_fulltext_api_count = _count_fulltext_availability(df, papers, total)
    no_fulltext_api_count = total - has_fulltext_api_count
    license_dist = _count_license_distribution(df, papers)
    license_top_n = pd.Series(license_dist).sort_values(ascending=False).head(top_n_licenses)
    fulltext_breakdown = _count_fulltext_breakdown(df, has_fulltext_api_count, total)

    return {
        "total_papers": total,
        "open_access_count": open_access_count,
        "open_access_percentage": round((open_access_count / total * 100), 2)
        if total > 0
        else 0.0,
        "closed_access_count": closed_access_count,
        "closed_access_percentage": round((closed_access_count / total * 100), 2)
        if total > 0
        else 0.0,
        "has_fulltext_api_count": has_fulltext_api_count,
        "has_fulltext_api_percentage": round((has_fulltext_api_count / total * 100), 2)
        if total > 0
        else 0.0,
        "no_fulltext_api_count": no_fulltext_api_count,
        "no_fulltext_api_percentage": round((no_fulltext_api_count / total * 100), 2)
        if total > 0
        else 0.0,
        "license_distribution": license_dist,
        "license_top_n": license_top_n,
        "fulltext_availability_breakdown": fulltext_breakdown,
    }


def _normalize_license(license_str: str) -> str:
    """Normalize license string to common categories."""
    lic_lower = license_str.lower().strip()

    # Map common license variations to standard categories
    if "cc-by" in lic_lower and "nc" not in lic_lower and "nd" not in lic_lower:
        return "CC-BY"
    elif "cc-by-nc" in lic_lower and "nd" not in lic_lower:
        return "CC-BY-NC"
    elif "cc-by-nc-nd" in lic_lower:
        return "CC-BY-NC-ND"
    elif "cc-by-nd" in lic_lower:
        return "CC-BY-ND"
    elif "cc0" in lic_lower:
        return "CC0"
    elif "cc-by-sa" in lic_lower:
        return "CC-BY-SA"
    elif "public domain" in lic_lower or lic_lower == "pd":
        return "Public Domain"
    elif "publisher" in lic_lower or "copyright" in lic_lower:
        return "Publisher"
    elif "open access" in lic_lower:
        return "Open Access"
    elif "creative commons" in lic_lower:
        return "Creative Commons (other)"
    else:
        return license_str.strip() if license_str.strip() else "Unknown"


def citation_by_access_type(
    papers: list[dict[str, Any]] | pd.DataFrame,
) -> dict[str, Any]:
    """
    Compare citation impact between open access and closed access papers.

    Parameters
    ----------
    papers : list[dict[str, Any]] | pd.DataFrame
        List of papers or DataFrame with paper data.

    Returns
    -------
    dict[str, Any]
        Dictionary containing citation comparison by access type:
        - open_access / closed_access: Stats per group
          (count, mean, median, std, total, distribution)
        - effect_size: Cohen's d effect size
        - is_significant: Whether difference is statistically significant (p < 0.05)
        - citation_impact_score: OA advantage as percentage

    Examples
    --------
    >>> from pyeuropepmc.features.analytics.analytics import citation_by_access_type
    >>> result = citation_by_access_type(papers)
    >>> print(f"OA advantage: {result['citation_impact_score']:.1f}%")
    """
    df = to_dataframe(papers) if isinstance(papers, list) else papers

    empty_group = {
        "count": 0,
        "mean_citations": 0.0,
        "median_citations": 0.0,
        "std_citations": 0.0,
        "total_citations": 0,
        "distribution": {},
    }

    if df.empty or "citedByCount" not in df.columns or "isOpenAccess" not in df.columns:
        return {
            "open_access": empty_group,
            "closed_access": empty_group,
            "effect_size": 0.0,
            "is_significant": False,
            "citation_impact_score": 0.0,
        }

    citations = df["citedByCount"].astype(int)
    oa_mask = df["isOpenAccess"] == "Y"

    oa_citations = citations[oa_mask]
    closed_citations = citations[~oa_mask]

    def _group_stats(cits: pd.Series) -> dict[str, Any]:
        if cits.empty:
            return dict(empty_group)
        return {
            "count": int(len(cits)),
            "mean_citations": float(cits.mean()),
            "median_citations": float(cits.median()),
            "std_citations": float(cits.std()) if len(cits) > 1 else 0.0,
            "total_citations": int(cits.sum()),
            "distribution": {
                "25th_percentile": float(cits.quantile(0.25)),
                "50th_percentile": float(cits.quantile(0.50)),
                "75th_percentile": float(cits.quantile(0.75)),
                "90th_percentile": float(cits.quantile(0.90)),
            },
        }

    oa_stats = _group_stats(oa_citations)
    closed_stats = _group_stats(closed_citations)

    # Cohen's d effect size
    effect_size = 0.0
    is_significant = False
    if oa_stats["count"] > 1 and closed_stats["count"] > 1:
        pooled_std = (
            (
                oa_stats["std_citations"] ** 2 * (oa_stats["count"] - 1)
                + closed_stats["std_citations"] ** 2 * (closed_stats["count"] - 1)
            )
            / (oa_stats["count"] + closed_stats["count"] - 2)
        ) ** 0.5
        if pooled_std > 0:
            effect_size = (
                oa_stats["mean_citations"] - closed_stats["mean_citations"]
            ) / pooled_std

        # Welch's t-test
        try:
            import scipy.stats as stats

            t_stat, p_value = stats.ttest_ind(
                oa_citations.values, closed_citations.values, equal_var=False
            )
            is_significant = p_value < 0.05
        except ImportError:
            # Fallback: rough significance check based on effect size
            is_significant = abs(effect_size) > 0.5

    # Citation impact score (OA advantage percentage)
    citation_impact_score = 0.0
    if closed_stats["mean_citations"] > 0:
        citation_impact_score = round(
            (
                (oa_stats["mean_citations"] - closed_stats["mean_citations"])
                / closed_stats["mean_citations"]
                * 100
            ),
            2,
        )

    return {
        "open_access": oa_stats,
        "closed_access": closed_stats,
        "effect_size": round(effect_size, 4),
        "is_significant": is_significant,
        "citation_impact_score": citation_impact_score,
    }


def disease_comparison_trends(
    papers: list[dict[str, Any]] | pd.DataFrame,
    disease_terms: dict[str, list[str]],
) -> dict[str, Any]:
    """
    Compare publication trends across different diseases/conditions.

    Parameters
    ----------
    papers : list[dict[str, Any]] | pd.DataFrame
        List of papers or DataFrame with paper data.
    disease_terms : dict[str, list[str]]
        Dictionary mapping disease keys to lists of search terms.
        Example: {"ME/CFS": ["ME/CFS", "myalgic encephalomyelitis"], "Long-COVID": ["long COVID"]}

    Returns
    -------
    dict[str, Any]
        Dictionary containing trend comparison per disease and combined:
        - Each disease key: publications_by_year, total_publications, growth_rate
        - comparison: when_disease_b_overtook_a, ratio_at_crossover, combined_trend

    Examples
    --------
    >>> from pyeuropepmc.features.analytics.analytics import disease_comparison_trends
    >>> result = disease_comparison_trends(papers, {
    ...     "ME/CFS": ["ME/CFS", "chronic fatigue syndrome"],
    ...     "Long-COVID": ["long COVID", "post-acute sequelae"]
    ... })
    """
    import pandas as pd

    df = to_dataframe(papers) if isinstance(papers, list) else papers

    empty_disease = {
        "publications_by_year": {},
        "total_publications": 0,
        "growth_rate": 0.0,
    }

    if df.empty or "title" not in df.columns:
        return {
            **{k: dict(empty_disease) for k in disease_terms},
            "comparison": {
                "when_disease_b_overtook_a": None,
                "ratio_at_crossover": 0.0,
                "combined_trend": {},
            },
        }

    # Prepare text for matching: combine title + abstract
    df_text = df[["title", "pubYear"]].copy()
    if "abstractText" in df.columns:
        df_text["abstractText"] = df["abstractText"]
    else:
        df_text["abstractText"] = ""
    df_text["combined_text"] = (
        df_text["title"].fillna("").str.lower()
        + " "
        + df_text["abstractText"].fillna("").str.lower()
    )
    df_text["pubYear"] = pd.to_numeric(df_text["pubYear"], errors="coerce")

    disease_results: dict[str, dict[str, Any]] = {}
    combined_trend: dict[int, int] = {}

    for disease_key, terms in disease_terms.items():
        # Create regex pattern for matching
        # An empty pattern matches every text, so a disease without terms matches nothing.
        usable_terms = [term for term in terms if term and term.strip()]
        if usable_terms:
            pattern = "|".join(re.escape(term.lower()) for term in usable_terms)
            mask = df_text["combined_text"].str.contains(pattern, regex=True, na=False)
        else:
            mask = pd.Series(False, index=df_text.index)

        matched = df_text[mask].dropna(subset=["pubYear"])
        total = len(matched)

        # Publications by year
        pubs_by_year: dict[int, int] = {}
        if not matched.empty:
            year_counts = matched["pubYear"].astype(int).value_counts()
            pubs_by_year = {int(y): int(c) for y, c in year_counts.items()}
            # Update combined trend
            for year, count in pubs_by_year.items():
                combined_trend[year] = combined_trend.get(year, 0) + count

        # Calculate YoY growth rate
        growth_rate = 0.0
        sorted_years = sorted(pubs_by_year.keys())
        if len(sorted_years) >= 2:
            first_year_count = pubs_by_year[sorted_years[0]]
            last_year_count = pubs_by_year[sorted_years[-1]]
            num_years = sorted_years[-1] - sorted_years[0]
            if first_year_count > 0 and num_years > 0:
                growth_rate = round(
                    ((last_year_count / first_year_count) ** (1.0 / num_years) - 1) * 100, 2
                )

        disease_results[disease_key] = {
            "publications_by_year": pubs_by_year,
            "total_publications": total,
            "growth_rate": growth_rate,
        }

    # Comparison: check if disease_b overtook disease_a
    disease_keys = list(disease_terms.keys())
    overtaken_year: int | None = None
    ratio_at_crossover = 0.0

    if len(disease_keys) >= 2:
        a_key, b_key = disease_keys[0], disease_keys[1]
        a_years = disease_results[a_key]["publications_by_year"]
        b_years = disease_results[b_key]["publications_by_year"]

        all_years = sorted(set(a_years.keys()) | set(b_years.keys()))
        prev_ratio = 0.0
        for year in all_years:
            a_count = a_years.get(year, 0)
            b_count = b_years.get(year, 0)
            ratio = b_count / a_count if a_count > 0 else float("inf") if b_count > 0 else 0.0

            # Detect crossover: b goes from below a to above a
            if prev_ratio < 1.0 and ratio >= 1.0 and overtaken_year is None:
                overtaken_year = year
                ratio_at_crossover = round(ratio, 4)
            prev_ratio = ratio

    return {
        **disease_results,
        "comparison": {
            "when_disease_b_overtook_a": overtaken_year,
            "ratio_at_crossover": ratio_at_crossover,
            "combined_trend": combined_trend,
        },
    }


def author_collaboration_network(
    papers: list[dict[str, Any]] | pd.DataFrame,
    top_n: int = 10,
) -> dict[str, Any]:
    """
    Analyze author collaboration networks from co-authorship patterns.

    Parameters
    ----------
    papers : list[dict[str, Any]] | pd.DataFrame
        List of papers or DataFrame with paper data.
    top_n : int, default=10
        Number of top authors and network nodes to analyze.

    Returns
    -------
    dict[str, Any]
        Dictionary containing collaboration network analysis:
        - network_stats: total_authors, total_collaborations, avg_authors_per_paper, etc.
        - top_authors: pd.Series of most prolific authors
        - collaboration_matrix: pd.DataFrame of co-authorship counts
        - centrality_metrics: dict of degree centrality per author
        - core_researchers: list of highly connected authors
        - research_groups: list of author clusters

    Examples
    --------
    >>> from pyeuropepmc.features.analytics.analytics import author_collaboration_network
    >>> net = author_collaboration_network(papers)
    >>> print(f"Core researchers: {net['core_researchers']}")
    """
    import pandas as pd

    df = to_dataframe(papers) if isinstance(papers, list) else papers

    empty_result = {
        "network_stats": {
            "total_authors": 0,
            "total_collaborations": 0,
            "avg_authors_per_paper": 0.0,
            "single_author_papers": 0,
            "multi_author_papers": 0,
        },
        "top_authors": pd.Series(dtype=int),
        "collaboration_matrix": pd.DataFrame(),
        "centrality_metrics": {},
        "core_researchers": [],
        "research_groups": [],
    }

    if df.empty or "authorString" not in df.columns:
        return empty_result

    # Parse authors per paper
    all_author_mentions: list[str] = []
    author_counts_per_paper: list[int] = []
    paper_authors: list[list[str]] = []

    for author_str in df["authorString"].dropna():
        if author_str and str(author_str).strip():
            authors = [a.strip() for a in str(author_str).split(",") if a.strip()]
            all_author_mentions.extend(authors)
            author_counts_per_paper.append(len(authors))
            paper_authors.append(authors)
        else:
            author_counts_per_paper.append(0)
            paper_authors.append([])

    if not all_author_mentions:
        return empty_result

    total_authors = len(set(all_author_mentions))
    single_author = sum(1 for c in author_counts_per_paper if c <= 1)
    multi_author = sum(1 for c in author_counts_per_paper if c > 1)
    avg_authors = len(all_author_mentions) / len(df) if len(df) > 0 else 0.0

    # Top authors
    author_freq = pd.Series(Counter(all_author_mentions)).sort_values(ascending=False)
    top_authors = author_freq.head(top_n)

    # Build collaboration pairs
    collaboration_pairs: Counter[tuple[str, str]] = Counter()
    for authors in paper_authors:
        if len(authors) >= 2:
            # Sort pair to avoid duplicates (A,B) == (B,A)
            for a1, a2 in combinations(sorted(set(authors)), 2):
                collaboration_pairs[(a1, a2)] += 1

    total_collaborations = sum(collaboration_pairs.values())

    # Build collaboration matrix for top authors only
    top_author_names = list(top_authors.index)
    collab_matrix = pd.DataFrame(0, index=top_author_names, columns=top_author_names)
    for (a1, a2), count in collaboration_pairs.items():
        if a1 in top_author_names and a2 in top_author_names:
            collab_matrix.loc[a1, a2] = count
            collab_matrix.loc[a2, a1] = count

    # Centrality metrics (degree-based, simple)
    degree_counts: dict[str, int] = Counter()
    for a1, a2 in collaboration_pairs:
        degree_counts[a1] += 1
        degree_counts[a2] += 1

    max_degree = max(degree_counts.values()) if degree_counts else 1
    centrality_metrics = {
        author: round(degree_counts.get(author, 0) / max_degree, 4) for author in top_author_names
    }

    # Core researchers: authors with degree > median degree
    if degree_counts:
        median_degree = sorted(degree_counts.values())[len(degree_counts) // 2]
        core_threshold = max(median_degree, 2)
        core_researchers = [
            author
            for author, deg in degree_counts.items()
            if deg >= core_threshold and author in top_author_names
        ]
    else:
        core_researchers = []

    # Research groups: connected components from top authors (simple greedy clustering)
    research_groups = _find_research_groups(collaboration_pairs, top_author_names)

    return {
        "network_stats": {
            "total_authors": total_authors,
            "total_collaborations": total_collaborations,
            "avg_authors_per_paper": round(avg_authors, 2),
            "single_author_papers": single_author,
            "multi_author_papers": multi_author,
        },
        "top_authors": top_authors,
        "collaboration_matrix": collab_matrix,
        "centrality_metrics": centrality_metrics,
        "core_researchers": core_researchers,
        "research_groups": research_groups,
    }


def _find_research_groups(
    collaboration_pairs: Counter[tuple[str, str]],
    top_author_names: list[str],
) -> list[list[str]]:
    """Find research groups using union-find on collaboration pairs."""
    parent: dict[str, str] = {a: a for a in top_author_names}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x: str, y: str) -> None:
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[rx] = ry

    for a1, a2 in collaboration_pairs:
        if a1 in parent and a2 in parent:
            union(a1, a2)

    groups: dict[str, list[str]] = {}
    for author in top_author_names:
        root = find(author)
        groups.setdefault(root, []).append(author)

    return [group for group in groups.values() if len(group) > 1]


def _extract_agencies_from_grants_str(grants_str: str) -> list[str]:
    """Parse semicolon-separated grant agencies from a string."""
    return [
        a.strip()
        for a in str(grants_str).split(";")
        if a.strip() and a.strip().lower() not in ("", "none", "n/a")
    ]


def _parse_funding_from_df(
    df: pd.DataFrame,
) -> tuple[Counter[str], int, int, dict[int, Counter[str]]]:
    """Extract funding info from a DataFrame's grants column.

    Returns (funder_counter, funded_count, multi_funder_count, funding_by_year).
    """
    funder_counter: Counter[str] = Counter()
    funded_count = 0
    multi_funder_count = 0
    funding_by_year: dict[int, Counter[str]] = {}

    for _, row in df.iterrows():
        grants_str = row.get("grants", "")
        if not grants_str or str(grants_str).strip() == "":
            continue

        agencies = _extract_agencies_from_grants_str(grants_str)
        if not agencies:
            continue

        funded_count += 1
        if len(agencies) > 1:
            multi_funder_count += 1
        _update_funder_counts(
            agencies,
            funder_counter,
            funding_by_year,
            row.get("pubYear"),
        )

    return funder_counter, funded_count, multi_funder_count, funding_by_year


def _parse_funding_from_papers(
    papers: list[dict[str, Any]],
) -> tuple[Counter[str], int, int, dict[int, Counter[str]]]:
    """Extract funding info from raw paper dicts via grantsList.

    Returns (funder_counter, funded_count, multi_funder_count, funding_by_year).
    """
    funder_counter: Counter[str] = Counter()
    funded_count = 0
    multi_funder_count = 0
    funding_by_year: dict[int, Counter[str]] = {}

    for paper in papers:
        grant_list = paper.get("grantsList", {}).get("grant", [])
        if not isinstance(grant_list, list):
            continue
        agencies = [
            g["agency"]
            for g in grant_list
            if isinstance(g, dict) and "agency" in g and g["agency"]
        ]
        if not agencies:
            continue

        funded_count += 1
        if len(agencies) > 1:
            multi_funder_count += 1
        _update_funder_counts(
            agencies,
            funder_counter,
            funding_by_year,
            paper.get("pubYear"),
        )

    return funder_counter, funded_count, multi_funder_count, funding_by_year


def _update_funder_counts(
    agencies: list[str],
    funder_counter: Counter[str],
    funding_by_year: dict[int, Counter[str]],
    pub_year: Any,
) -> None:
    """Update funder counts and yearly breakdown for a list of agencies."""
    for agency in agencies:
        funder_counter[agency] += 1
        if pub_year and str(pub_year).strip():
            try:
                year = int(float(pub_year))
                if year not in funding_by_year:
                    funding_by_year[year] = Counter()
                funding_by_year[year][agency] += 1
            except (ValueError, TypeError):
                pass


def funding_source_analysis(
    papers: list[dict[str, Any]] | pd.DataFrame,
    top_n: int = 10,
) -> dict[str, Any]:
    """
    Analyze funding source distribution and concentration.

    Parameters
    ----------
    papers : list[dict[str, Any]] | pd.DataFrame
        List of papers or DataFrame with paper data.
    top_n : int, default=10
        Number of top funders to return.

    Returns
    -------
    dict[str, Any]
        Dictionary containing funding analysis:
        - total_funded_papers: Number of papers with funding
        - funding_source_distribution: Agency -> count
        - top_funders: pd.Series of top N funders
        - concentration_index: Herfindahl-Hirschman Index (0-1)
        - multi_funder_papers: Papers with multiple funders
        - funding_by_year: Year -> funder -> count

    Examples
    --------
    >>> from pyeuropepmc.features.analytics.analytics import funding_source_analysis
    >>> result = funding_source_analysis(papers)
    >>> print(f"Top funder: {result['top_funders'].index[0]}")
    """
    import pandas as pd

    df = to_dataframe(papers) if isinstance(papers, list) else papers

    if df.empty:
        return {
            "total_funded_papers": 0,
            "funding_source_distribution": {},
            "top_funders": pd.Series(dtype=int),
            "concentration_index": 0.0,
            "multi_funder_papers": 0,
            "funding_by_year": {},
        }

    funder_counter, funded_count, multi_funder_count, funding_by_year = _parse_funding_from_df(df)

    # For raw papers, try grantsList if grants column is empty
    if isinstance(papers, list) and not funder_counter:
        funder_counter, funded_count, multi_funder_count, funding_by_year = (
            _parse_funding_from_papers(papers)
        )

    top_funders = pd.Series(funder_counter).sort_values(ascending=False).head(top_n)

    # Herfindahl-Hirschman Index (concentration)
    total_mentions = sum(funder_counter.values())
    concentration_index = 0.0
    if total_mentions > 0:
        shares = [count / total_mentions for count in funder_counter.values()]
        concentration_index = round(sum(s**2 for s in shares), 6)

    # Convert funding_by_year Counter dicts to regular dicts
    funding_by_year_clean: dict[int, dict[str, int]] = {
        year: dict(counter) for year, counter in sorted(funding_by_year.items())
    }

    return {
        "total_funded_papers": funded_count,
        "funding_source_distribution": dict(funder_counter),
        "top_funders": top_funders,
        "concentration_index": concentration_index,
        "multi_funder_papers": multi_funder_count,
        "funding_by_year": funding_by_year_clean,
    }


__all__ = [
    "to_dataframe",
    "publication_year_distribution",
    "citation_statistics",
    "detect_duplicates",
    "remove_duplicates",
    "quality_metrics",
    "publication_type_distribution",
    "journal_distribution",
    "author_statistics",
    "geographic_analysis",
    "access_distribution",
    "citation_by_access_type",
    "disease_comparison_trends",
    "author_collaboration_network",
    "funding_source_analysis",
]
