"""
Builder functions to convert FullTextXMLParser outputs to entity models.
"""

import re
from typing import TYPE_CHECKING, Any

from pyeuropepmc.models import (
    AuthorEntity,
    FigureEntity,
    GrantEntity,
    JournalEntity,
    PaperEntity,
    ReferenceEntity,
    SectionEntity,
    TableEntity,
    TableRowEntity,
)

if TYPE_CHECKING:
    from pyeuropepmc.features.fulltext.fulltext_parser import FullTextXMLParser

__all__ = ["build_paper_entities"]


def _to_year(value: Any) -> int | None:
    """The leading digits of a year such as ``2020a``; ``None`` for ``in press``."""
    match = re.match(r"\s*(\d+)", str(value))
    return int(match.group(1)) if match else None


def _create_grant_entities(funding_data: list[dict[str, Any]] | None) -> list[GrantEntity] | None:
    """Create GrantEntity objects from funding data."""
    if not funding_data:
        return None

    grant_entities = []
    for funder in funding_data:
        if isinstance(funder, dict):
            try:
                # Create AuthorEntity objects for recipients
                recipient_entities = None
                if funder.get("recipients"):
                    recipient_entities = []
                    for recipient_data in funder["recipients"]:
                        if isinstance(recipient_data, dict):
                            recipient_entity = AuthorEntity(
                                full_name=recipient_data.get("full_name", ""),
                                first_name=recipient_data.get("given_names"),
                                last_name=recipient_data.get("surname"),
                            )
                            recipient_entities.append(recipient_entity)

                grant_entity = GrantEntity(
                    fundref_doi=funder.get("fundref_doi"),
                    funding_source=funder.get("source"),
                    award_id=funder.get("award_id"),
                    recipients=recipient_entities,
                    recipient=funder.get("recipient_full")
                    or funder.get("recipient_name"),  # Deprecated
                )
                grant_entities.append(grant_entity)
            except Exception as e:
                print(f"Error creating grant entity: {e}")
                continue

    return grant_entities if grant_entities else None


def _build_author_entity(
    author_data: str | dict[str, Any], affiliations: list[dict[str, Any]]
) -> AuthorEntity:
    """Build a single AuthorEntity from author data and affiliations."""
    from pyeuropepmc.models.institution import InstitutionEntity

    if isinstance(author_data, str):
        # Backward compatibility: handle string names
        return AuthorEntity(full_name=author_data)

    # New format: detailed author data
    full_name = author_data.get("full_name", "")
    if not full_name:
        raise ValueError("Author data must contain full_name")

    # Get affiliation text from referenced affiliations
    affiliation_text = None
    institution_entities = []
    affiliation_refs = author_data.get("affiliation_refs", [])

    if affiliation_refs:
        # Create a lookup dict for affiliations by ID
        aff_lookup = {aff["id"]: aff for aff in affiliations if aff.get("id")}

        # Combine text from all referenced affiliations
        aff_texts = []
        for ref_id in affiliation_refs:
            if ref_id in aff_lookup:
                aff_data = aff_lookup[ref_id]
                # Prefer clean institution text, fallback to full text
                text = aff_data.get("institution_text") or aff_data.get("text") or ""
                if text:
                    aff_texts.append(text.strip())

                # Create InstitutionEntity from affiliation data
                institution = InstitutionEntity(
                    display_name=aff_data.get("institution")
                    or aff_data.get("institution_text")
                    or aff_data.get("text", ""),
                    city=aff_data.get("city"),
                    country=aff_data.get("country"),
                    source_uri=f"urn:pmc-affiliation:{ref_id}",
                )
                # Normalize the institution data, including country
                institution.normalize()
                institution_entities.append(institution)

        if aff_texts:
            affiliation_text = "; ".join(aff_texts)

    return AuthorEntity(
        full_name=full_name,
        first_name=author_data.get("given_names", ""),
        last_name=author_data.get("surname", ""),
        orcid=author_data.get("orcid"),
        affiliation_text=affiliation_text,
        institutions=institution_entities if institution_entities else None,
    )


def build_paper_entities(
    parser: "FullTextXMLParser",
    search_data: dict[str, Any] | None = None,
) -> tuple[
    PaperEntity,
    list[AuthorEntity],
    list[SectionEntity],
    list[TableEntity],
    list[FigureEntity],
    list[ReferenceEntity],
]:
    """
    Build entity models from a FullTextXMLParser instance.

    This function extracts data from the parser and constructs typed entity models
    for the paper, authors, sections, tables, figures, and references.

    Parameters
    ----------
    parser : FullTextXMLParser
        Parser instance with loaded XML content
    search_data : dict, optional
        One Europe PMC search result record, merged into the paper.

    Returns
    -------
    tuple
        A tuple of six values:
        - PaperEntity: The main paper entity
        - list[AuthorEntity]: List of author entities
        - list[SectionEntity]: List of section entities
        - list[TableEntity]: List of table entities
        - list[FigureEntity]: List of figure entities
        - list[ReferenceEntity]: List of reference entities

    Examples
    --------
    >>> from pyeuropepmc.features.fulltext.fulltext_parser import FullTextXMLParser
    >>> parser = FullTextXMLParser(xml_content)
    >>> paper, authors, sections, tables, figures, refs = build_paper_entities(parser)
    >>> print(paper.title)
    Sample Article Title
    """
    # Extract metadata
    meta = parser.extract_metadata()

    # Build PaperEntity
    journal_entity = None
    journal_data = meta.get("journal")
    # Volume and issue are now nested in journal data but belong to the Paper, not Journal
    volume = None
    issue = None

    if journal_data:
        # Journal data is now a dict with nested structure
        if isinstance(journal_data, dict):
            # Create comprehensive JournalEntity with all available metadata
            journal_entity = JournalEntity(
                title=journal_data.get("title", ""),
                medline_abbreviation=journal_data.get("nlm_ta"),
                iso_abbreviation=journal_data.get("iso_abbrev"),
                nlmid=journal_data.get("nlmid"),
                issn=journal_data.get("issn_print"),
                essn=journal_data.get("issn_electronic"),
                publisher=journal_data.get("publisher_name"),
                country=journal_data.get("publisher_location"),
                journal_ids=journal_data.get("journal_ids"),
            )
            # Extract volume/issue from journal dict (they belong to Paper, not Journal)
            volume = journal_data.get("volume")
            issue = journal_data.get("issue")
        else:
            # Fallback for simple string format (backward compatibility)
            journal_entity = JournalEntity(title=str(journal_data))

    # Allow top-level metadata to override (backward compatibility)
    volume = meta.get("volume") or volume
    issue = meta.get("issue") or issue

    paper = PaperEntity(
        id=meta.get("pmcid") or meta.get("doi"),
        label=meta.get("title"),
        source_uri=f"urn:pmc:{meta.get('pmcid', '')}" if meta.get("pmcid") else None,
        pmcid=meta.get("pmcid"),
        doi=meta.get("doi"),
        title=meta.get("title"),
        journal=journal_entity,
        volume=volume,
        issue=issue,
        pages=meta.get("pages"),
        pub_date=meta.get("pub_date"),
        keywords=meta.get("keywords") or [],
        grants=_create_grant_entities(meta.get("funding")),
    )

    # Merge search API data if provided
    if search_data:
        search_paper_data = {
            "pmid": search_data.get("pmid"),
            "cited_by_count": search_data.get("citedByCount"),
            "pub_type": search_data.get("pubType"),
            "issn": search_data.get("journalIssn"),  # Map journalIssn to issn field
            "page_info": search_data.get("pageInfo"),
            "is_oa": search_data.get("isOpenAccess") == "Y",
            "in_epmc": search_data.get("inEPMC") == "Y",
            "in_pmc": search_data.get("inPMC") == "Y",
            "has_pdf": search_data.get("hasPDF") == "Y",
            "has_supplementary": search_data.get("hasSuppl") == "Y",
            "has_references": search_data.get("hasReferences") == "Y",
            "has_text_mined_terms": search_data.get("hasTextMinedTerms") == "Y",
            "has_db_cross_references": search_data.get("hasDbCrossReferences") == "Y",
            "has_labs_links": search_data.get("hasLabsLinks") == "Y",
            "has_tm_accession_numbers": search_data.get("hasTMAccessionNumbers") == "Y",
            "first_index_date": search_data.get("firstIndexDate"),
            "first_publication_date": search_data.get("firstPublicationDate"),
            "publication_year": _to_year(search_data.get("pubYear")),
        }
        paper.merge_from_source(search_paper_data, "europe_pmc_search")

    # Build AuthorEntity list
    authors = []
    author_details = parser.extract_authors_detailed()
    affiliations = parser.extract_affiliations()

    for author_data in author_details:
        try:
            author = _build_author_entity(author_data, affiliations)
            authors.append(author)
        except ValueError:
            # Skip invalid author data
            continue

    # Build SectionEntity list
    sections = []
    for sec_data in parser.get_full_text_sections():
        section = SectionEntity(
            label=sec_data.get("title"),
            title=sec_data.get("title"),
            content=sec_data.get("content"),
        )
        sections.append(section)

    # Build TableEntity list
    tables = []
    for table_data in parser.extract_tables():
        # Convert raw row data to TableRowEntity instances
        rows = [TableRowEntity(cells=row_data) for row_data in (table_data.get("rows") or [])]
        table = TableEntity(
            label=table_data.get("label"),
            caption=table_data.get("caption"),
            table_label=table_data.get("label"),
            headers=table_data.get("headers") or [],
            rows=rows,
        )
        tables.append(table)

    # Build FigureEntity list
    figures: list[FigureEntity] = []
    for figure_data in parser.extract_figures():
        figure = FigureEntity(
            label=figure_data.get("label"),
            caption=figure_data.get("caption"),
            figure_label=figure_data.get("label"),
            # The xlink:href of <graphic>: a file name within the article
            # package, e.g. "pone.0012345.g001", not a full URL.
            graphic_uri=figure_data.get("graphic_uri"),
        )
        figures.append(figure)

    # Build ReferenceEntity list
    references = []
    for ref_data in parser.extract_references():
        reference = ReferenceEntity(
            title=ref_data.get("title"),
            journal=ref_data.get("source"),
            publication_year=_to_year(ref_data.get("year")),
            volume=ref_data.get("volume"),
            pages=ref_data.get("pages"),
            doi=ref_data.get("doi"),
            pmid=ref_data.get("pmid"),
            pmcid=ref_data.get("pmcid"),
            authors=ref_data.get("authors"),
        )
        references.append(reference)

    return paper, authors, sections, tables, figures, references
