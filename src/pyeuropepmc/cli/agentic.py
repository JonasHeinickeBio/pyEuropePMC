"""
CLI commands for enhanced agentic workflows.

This module provides command-line interfaces for:
- Smart citation analysis
- Automated paper screening
- Research question analysis
- Preprint analysis
- Literature review automation
- Knowledge graph building
- Clinical trial integration

Usage::

    pyeuropepmc agentic cite-analyze 10.1038/s41586-020-2649-2
    pyeuropepmc agentic screen-papers -q "long covid" -i "adults" -x "case reports"
"""

from __future__ import annotations

import json
import os
from typing import Annotated, Any, Literal

from pyeuropepmc._optional_imports import OptionalDependencyError

try:
    import typer
except ImportError:
    raise OptionalDependencyError(
        "typer", "CLI interface", "pip install pyeuropepmc[standard]"
    ) from None

from pyeuropepmc.agentic.agents import SmartCitationAnalysis
from pyeuropepmc.agentic.llm_client import create_llm_client
from pyeuropepmc.core.exceptions import EuropePMCError
from pyeuropepmc.features.literature.search import SearchClient

# Number of search hits given to screen-papers and literature-review.
MAX_PAPERS = 25

agentic_app = typer.Typer(
    name="agentic",
    help="Enhanced agentic workflows for literature research",
    no_args_is_help=True,
)

UseLLM = Annotated[bool, typer.Option("--use-llm/--no-use-llm", help="Use LLM for analysis")]
OutputFormat = Annotated[Literal["json", "text"], typer.Option("--format", help="Output format")]


def _fail(message: str) -> typer.Exit:
    typer.echo(f"Error: {message}", err=True)
    return typer.Exit(1)


def _get_agent(use_llm: bool) -> SmartCitationAnalysis:
    """Get a SmartCitationAnalysis agent."""
    enabled = use_llm and os.environ.get("LLM_ENABLED", "true").lower() == "true"
    llm_client = None
    if enabled:
        if not os.environ.get("OPENAI_API_KEY"):
            raise _fail("OPENAI_API_KEY environment variable not set")
        llm_client = create_llm_client()
    return SmartCitationAnalysis(llm_client=llm_client, llm_enabled=enabled)


def _paper_from_record(record: dict[str, Any]) -> dict[str, Any]:
    """Map a Europe PMC core record to the paper dict the prompt templates read."""
    authors = (record.get("authorList") or {}).get("author", [])
    journal = (record.get("journalInfo") or {}).get("journal", {})
    return {
        "pmid": record.get("pmid", ""),
        "pmcid": record.get("pmcid", ""),
        "doi": record.get("doi", ""),
        "title": record.get("title", ""),
        "authors": [{"name": a.get("fullName", "")} for a in authors],
        "journal": journal.get("title", ""),
        "year": record.get("pubYear", ""),
        "publication_year": record.get("pubYear", ""),
        "abstract": record.get("abstractText", ""),
        "preprint_server": (record.get("bookOrReportDetails") or {}).get("publisher", ""),
        "date_posted": record.get("firstPublicationDate", ""),
    }


def _find_papers(query: str, max_results: int) -> list[dict[str, Any]]:
    try:
        with SearchClient() as client:
            records = client.search_all(
                query, page_size=max_results, max_results=max_results, resultType="core"
            )
    except EuropePMCError as e:
        raise _fail(f"Europe PMC search failed: {e}") from e
    if not records:
        raise _fail(f"No papers found for {query!r}")
    return [_paper_from_record(record) for record in records]


def _require_result(result: dict[str, Any] | None) -> dict[str, Any]:
    if not result:
        raise _fail(
            "the agent returned no result. It needs the LLM (not --no-use-llm or "
            "LLM_ENABLED=false) and the 'agentic' extra; see the log messages above."
        )
    return result


def _echo_json(result: dict[str, Any]) -> None:
    typer.echo(json.dumps(result, indent=2))


def _echo_list(heading: str, items: list[str]) -> None:
    typer.echo(f"{heading}:")
    for item in items:
        typer.echo(f"  - {item}")


@agentic_app.command()
def cite_analyze(
    doi: Annotated[str, typer.Argument(help="DOI of the paper")],
    use_llm: UseLLM = True,
    output_format: OutputFormat = "json",
) -> None:
    """Analyze citations for a paper."""
    agent = _get_agent(use_llm)
    paper = _find_papers(f'DOI:"{doi}"', 1)[0]
    result = _require_result(agent.analyze_citation_context(paper=paper))

    if output_format == "json":
        _echo_json(result)
    else:
        typer.echo(f"Citation Analysis for {doi}:")
        typer.echo(f"Title: {result.get('title', 'N/A')}")
        typer.echo(result.get("summary", "N/A"))
        _echo_list("Insights", result.get("insights", []))


@agentic_app.command()
def screen_papers(
    query: Annotated[str, typer.Option("--query", "-q", help="Search query")],
    include: Annotated[
        list[str] | None, typer.Option("--include", "-i", help="Inclusion criteria")
    ] = None,
    exclude: Annotated[
        list[str] | None, typer.Option("--exclude", "-x", help="Exclusion criteria")
    ] = None,
    use_llm: UseLLM = True,
    output_format: OutputFormat = "json",
) -> None:
    """Screen papers based on inclusion/exclusion criteria."""
    agent = _get_agent(use_llm)
    result = _require_result(
        agent.screen_papers(
            papers=_find_papers(query, MAX_PAPERS),
            inclusion_criteria=include or [],
            exclusion_criteria=exclude or [],
        )
    )

    if output_format == "json":
        _echo_json(result)
    else:
        typer.echo(f"Screened papers for query: {query}")
        typer.echo(f"Included: {len(result.get('included', []))}")
        typer.echo(f"Excluded: {len(result.get('excluded', []))}")
        typer.echo(f"Undecided: {len(result.get('undecided', []))}")


@agentic_app.command()
def analyze_question(
    question: Annotated[
        str, typer.Option("--question", "-q", help="Research question to analyze")
    ],
    expand: Annotated[
        bool, typer.Option("--expand/--no-expand", help="List expanded terms in text output")
    ] = False,
    use_llm: UseLLM = True,
    output_format: OutputFormat = "json",
) -> None:
    """Analyze and expand a research question."""
    agent = _get_agent(use_llm)
    result = _require_result(agent.analyze_research_question(research_question=question))

    if output_format == "json":
        _echo_json(result)
    else:
        typer.echo(f"Research Question Analysis for: {question}")
        typer.echo(result.get("analysis", "N/A"))
        if expand:
            _echo_list("Expanded Terms", result.get("expanded_terms", []))
        _echo_list("Identified Gaps", result.get("knowledge_gaps", []))


@agentic_app.command()
def analyze_preprint(
    pmcid: Annotated[str, typer.Argument(help="PMCID of the preprint")],
    use_llm: UseLLM = True,
    output_format: OutputFormat = "json",
) -> None:
    """Analyze a preprint for credibility and bias."""
    agent = _get_agent(use_llm)
    paper = _find_papers(f"PMCID:{pmcid}", 1)[0]
    result = _require_result(agent.analyze_preprint(paper=paper))

    if output_format == "json":
        _echo_json(result)
    else:
        typer.echo(f"Preprint Analysis for {pmcid}:")
        typer.echo(result.get("analysis", "N/A"))
        typer.echo(f"Recommendations: {result.get('recommendations', 'N/A')}")


@agentic_app.command()
def literature_review(
    question: Annotated[str, typer.Option("--question", "-q", help="Literature review question")],
    use_llm: UseLLM = True,
    output_format: OutputFormat = "json",
) -> None:
    """Generate a comprehensive literature review."""
    agent = _get_agent(use_llm)
    result = _require_result(
        agent.generate_literature_review(
            research_topic=question, papers=_find_papers(question, MAX_PAPERS)
        )
    )

    if output_format == "json":
        _echo_json(result)
    else:
        typer.echo(f"Literature Review for: {question}")
        typer.echo(f"Key Papers: {len(result.get('key_papers', []))}")
        typer.echo(result.get("literature_review", "N/A"))


@agentic_app.command()
def knowledge_graph(
    domain: Annotated[str, typer.Option("--domain", "-d", help="Research domain")],
    use_llm: UseLLM = True,
    output_format: OutputFormat = "json",
) -> None:
    """Build a knowledge graph for a research domain."""
    agent = _get_agent(use_llm)
    result = _require_result(agent.build_knowledge_graph(research_domain=domain))

    if output_format == "json":
        _echo_json(result)
    else:
        typer.echo(f"Knowledge Graph for {domain}:")
        typer.echo(f"Nodes: {len(result.get('nodes', []))}")
        typer.echo(f"Edges: {len(result.get('edges', []))}")
        typer.echo(result.get("knowledge_graph", "N/A"))


@agentic_app.command()
def clinical_trials(
    condition: Annotated[str, typer.Option("--condition", "-c", help="Medical condition")],
    intervention: Annotated[
        str, typer.Option("--intervention", "-i", help="Intervention or treatment")
    ],
    use_llm: UseLLM = True,
    output_format: OutputFormat = "json",
) -> None:
    """Integrate clinical trial data with research findings."""
    agent = _get_agent(use_llm)
    result = _require_result(
        agent.integrate_clinical_trials(condition=condition, intervention=intervention)
    )

    if output_format == "json":
        _echo_json(result)
    else:
        typer.echo(f"Clinical Trials Integration for {condition} / {intervention}:")
        typer.echo(result.get("integration", "N/A"))
        _echo_list("Practice Recommendations", result.get("practice_recommendations", []))
