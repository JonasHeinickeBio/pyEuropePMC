# Agentic (LLM) layer

Status: as built (main d90f3da1)

Source paths (under `src/pyeuropepmc/`): `agentic/` (`llm_client.py`, `agents.py`, `base.py`, `registry.py`, `orchestrator.py`, `task_planner.py`, `pipeline.py`, `bibliography_tools.py`, `claims_tools.py`), `agentic/langgraph/`, `prompts/`

Back to [ARCHITECTURE.md](../ARCHITECTURE.md) and the [spec index](README.md). Claim components are in [bibliography-claims.md](bibliography-claims.md).

## Purpose

LLM-backed analysis of papers, a tool registry and task orchestration, and a LangGraph workflow for claim checking. The LLM analyses need the `agentic` extra and an API key. The claim workflow needs LangGraph; without a usable LLM it runs with rule-based fallbacks ([bibliography-claims.md](bibliography-claims.md)).

## Public interface

### LLM client (`llm_client.py:35`)

```python
class LLMClient:
    def __init__(self, api_key: str | None = None, model: str | None = None,
                 base_url: str | None = None, temperature: float = 0.7, max_tokens: int = 16384,
                 cache_dir: Path | None = None, enabled: bool = True, cache_ttl: int = 86400)
    def generate(self, prompt: str, model: str | None = None, use_llm: bool = True, **kwargs) -> str | None
    def generate_with_template(self, template_name: str, use_llm: bool = True, **context) -> str | None
    clear_cache() / get_cache_stats() / close()
def create_llm_client(...) -> LLMClient          # same parameters and defaults
```

Only an OpenAI-compatible provider (`langchain_openai.ChatOpenAI`), `timeout=60`, `max_retries=3`.

### Agents (`agents.py:104`)

`SmartCitationAnalysis(llm_client=None, literature_client=None, llm_enabled=True)`; each method returns `dict[str, Any] | None`:

```python
analyze_citation_context(paper, context="general", task="Provide a comprehensive analysis of the citation context for this paper.")
compare_citations(paper1, paper2, task="Compare these two papers and their citations.")
summarize_citations(paper, citation_count)
screen_papers(papers, inclusion_criteria, exclusion_criteria)
analyze_research_question(research_question, time_frame="all")
analyze_preprint(paper)
generate_literature_review(research_topic, papers, time_frame="all", key_concepts=None, excluded_topics=None)
build_knowledge_graph(research_domain, entities=None, relationships=None)
integrate_clinical_trials(condition, intervention)
```

### Registry and orchestration

```python
ToolRegistry(name=""): execute(name, **kwargs), register(name, description="", tool_type=ToolType.UTILITY, enabled=True),
    register_class, get, get_tool, enable, disable, get_by_type, list_enabled, list_all,
    get_summary, register_callback, unregister_callback, clear
AgentOrchestrator(llm_client=None, literature_client=None)
TaskPlanner(max_depth=4, max_subtasks_per_node=5, min_task_complexity=3)
ResearchPipeline(name="research_pipeline", description="")
```

Registered tool sets: `bibliography_tools.py` (`bib_parse_string`, `bib_parse_file`, `bib_write_string`, `bib_write_file`, `bib_validate`, `bib_merge`, `ref_resolve_doi/pmid/arxiv`, `convert_to_ris`, `convert_to_csl`, `zotero_list_collections`, `zotero_export_collection`, `bib_is_bibtex`) and `claims_tools.py` (`claim_extract`, `claim_verify`, `claim_review`, `claim_accept`, `claim_write`, `claim_summary`, `claim_get_evidence`, `claim_run_workflow`). The MCP server does not use this registry.

### Claim workflow (`langgraph/`)

```python
def build_supervisor_graph(llm_enabled: bool = True, use_checkpointer: bool = True,
                           parallel_workers: int = 0) -> SupervisorClaimWorkflow
def run_supervisor_graph(source_text, llm_enabled=True, auto_accept=False,
    bibliography_format="bibtex", use_checkpointer=False, parallel_workers=0, max_retries=2,
    progress_callback=None) -> dict[str, Any]
def stream_supervisor_graph(source_text, llm_enabled=True, auto_accept=False,
    bibliography_format="bibtex", parallel_workers=0, max_retries=2)
async def astream_supervisor_graph(...)          # same parameters as stream_supervisor_graph
```

The graph runs supervisor -> extract, verify, review, decisions, write, each returning to the supervisor. `decisions` calls `interrupt()` for user input (`graph.py:506`). State is `ClaimState` (`state.py:18`).

## Inputs and outputs

- Prompts: Jinja2 templates in `prompts/prompts/`: `citation_analysis, citation_comparison, citation_summary, clinical_trials, knowledge_graph, literature_review, paper_screening, preprint_analysis, research_question_analysis`. `PromptTemplates.get_template(name)` / `render(name, **context)`.
- Keys: `OPENAI_API_KEY`, `OPENAI_MODEL` (default `gpt-4o-mini`), `OPENAI_BASE_URL`.

## Invariants and error behaviour

- Without LangChain, or when `ChatOpenAI` cannot be built, the client sets `enabled=False`; `generate` then returns `None`, and also returns `None` on a request error.
- Responses are cached with `data_type=SEARCH` (`llm_client.py:212`).
- `ToolRegistry.execute` raises `ValueError` for an unknown tool and `RuntimeError` for a disabled one.
- The workflow raises `ImportError` without LangGraph.

## Limits and measured figures

No measured figure.

## Tests

`tests/agentic/`, `tests/unit/agentic/` (including `langgraph/`), `tests/unit/test_prompts.py`.

## Known gaps on main

- `AgentOrchestrator`, `TaskPlanner` and `ResearchPipeline` have no caller in the CLI, MCP server or UI.
- Two `BaseAgent` classes (`agentic/agents.py:19`, `agentic/base.py:15`).
- The `agentic` CLI module is not registered and calls agent methods with other arguments (see [cli.md](cli.md)).
- By the cache TTL rule, the 24 h `cache_ttl` is replaced by the 300 s SEARCH TTL. Read from code, not run.
- mypy errors are ignored for `agentic.*` and `prompts.*` (`pyproject.toml` override).

See ARCHITECTURE.md, section [2.8 Partial or broken on main](../ARCHITECTURE.md#28-partial-or-broken-on-main).
