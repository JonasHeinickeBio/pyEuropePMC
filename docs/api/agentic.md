# Agentic and MCP integrations

`pyeuropepmc.agentic` holds the LLM client, the citation analysis agent, a tool registry and the LangGraph claim verification workflow. The [MCP server](../features/mcp-server.md) exposes the library to AI agents as tools and has its own guide.

```bash
pip install "pyeuropepmc[agentic]"
```

The extra installs `jinja2`, `langchain`, `langchain-openai`, `langgraph` and `openai`. The tool registry works without it.

## LLMClient

`LLMClient(api_key=None, model=None, base_url=None, temperature=0.7, max_tokens=16384, cache_dir=None, enabled=True, cache_ttl=86400)`

`api_key`, `model` and `base_url` fall back to `OPENAI_API_KEY`, `OPENAI_MODEL` (then `"gpt-4o-mini"`) and `OPENAI_BASE_URL`. Any OpenAI-compatible endpoint can be set with `base_url`. `create_llm_client()` takes the same arguments.

| Method | Returns |
|---|---|
| `generate(prompt, model=None, use_llm=True)` | `str`, or `None` when disabled, opted out or failed |
| `generate_with_template(template_name, use_llm=True, **context)` | the same, from a packaged Jinja2 template |
| `clear_cache()`, `get_cache_stats()` | `bool`, `dict` |
| `close()` | Releases the model; also done on leaving a `with` block |

Each request has a 60 second timeout and up to three retries. Responses are cached. Errors, including rate limit errors left after the retries, are logged and give `None`. Without LangChain the client logs a warning and sets `enabled` to `False`.

## SmartCitationAnalysis

`SmartCitationAnalysis(llm_client=None, literature_client=None, llm_enabled=True)`

Papers are passed as dicts (`pmid`, `title`, `authors` and so on). Every method returns a `dict`, or `None` when the LLM is not enabled or gave no answer.

- `analyze_citation_context(paper, context="general", task=...)`
- `compare_citations(paper1, paper2, task=...)`
- `summarize_citations(paper, citation_count)`
- `screen_papers(papers, inclusion_criteria, exclusion_criteria)`
- `analyze_research_question(research_question, time_frame="all")`
- `analyze_preprint(paper)`
- `generate_literature_review(research_topic, papers, time_frame="all", key_concepts=None, excluded_topics=None)`
- `build_knowledge_graph(research_domain, entities=None, relationships=None)`
- `integrate_clinical_trials(condition, intervention)`
- `execute(task_type="analyze" | "compare" | "summarize", ...)`

```python
# Needs the agentic extra, an API key and network access.
from pyeuropepmc.agentic import SmartCitationAnalysis

agent = SmartCitationAnalysis()
summary = agent.summarize_citations({"pmid": "32939066", "title": "Array programming with NumPy"}, 1000)
if summary:
    print(summary["summary"])
```

LLM output can be wrong; check it against the papers.

## Tool registry

`ToolRegistry` holds named functions for agents. `register()` is a decorator, `execute(name, **kwargs)` calls a tool and raises `ValueError` for an unknown name and `RuntimeError` for a disabled one.

```python
from pyeuropepmc.agentic import ToolRegistry

registry = ToolRegistry()


@registry.register("word_count", description="Count the words of a text")
def word_count(text: str) -> int:
    return len(text.split())


print(registry.execute("word_count", text="one two three"))  # 3
```

`pyeuropepmc.agentic.bibliography_tools.register_all_bibliography_tools()` returns a registry with the [bibliography](bibliography.md) operations (`bib_parse_string`, `convert_to_ris`, `ref_resolve_doi` and others). The tools return `{"error": ...}` instead of raising.

```python
from pyeuropepmc.agentic.bibliography_tools import register_all_bibliography_tools

tools = register_all_bibliography_tools()
print(tools.execute("bib_is_bibtex", content="@article{key, title = {A}}"))
```

`AgentOrchestrator`, `ResearchPipeline` and `TaskPlanner`, also exported by `pyeuropepmc.agentic`, chain agents and tools. A `ResearchPipeline` step runs only when its `metadata["stage"]` names a stage added with `add_stage()`.

## Claim verification workflow

`run_supervisor_graph()` in `pyeuropepmc.agentic.langgraph.claims_graph` takes a text, extracts its claims, checks them against Europe PMC and writes a revised text with a bibliography.

`run_supervisor_graph(source_text, llm_enabled=True, auto_accept=False, bibliography_format="bibtex", use_checkpointer=False, parallel_workers=0, max_retries=2, progress_callback=None)`

It returns the final state as a `dict`, including `claims_raw`, `verified_claims`, `review`, `user_decisions`, `improved_text`, `bibliography`, `errors` and `warnings`. With `auto_accept=False` the graph pauses for a human decision, which needs a checkpointer and a caller that resumes it; see `build_supervisor_graph()`.

```mermaid
flowchart TD
    start([start]) --> supervisor
    supervisor --> extract
    supervisor --> verify
    supervisor --> review
    supervisor --> decisions
    supervisor --> write
    extract --> supervisor
    verify --> supervisor
    review --> supervisor
    decisions --> supervisor
    write --> supervisor
    supervisor -->|all done, or retries used up| stop([end])
```

The supervisor runs `extract`, `verify`, `review`, `decisions` and `write` in that order and retries a failed step up to `max_retries` times.

```python
# Needs the agentic extra, an API key and network access.
from pyeuropepmc.agentic.langgraph.claims_graph import run_supervisor_graph

state = run_supervisor_graph("Aspirin lowers the risk of colorectal cancer.", auto_accept=True)
print(state["improved_text"])
print(state["errors"])
```
