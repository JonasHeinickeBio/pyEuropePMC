"""Contract tests for every registered MCP tool (hermetic).

``data/tool_schemas.json`` records each tool's input schema without the prose, so a renamed
tool, a changed default or a dropped parameter fails here. After an intended change,
regenerate it and commit the result::

    UPDATE_MCP_SNAPSHOT=1 pytest tests/mcp/unit/test_mcp_contracts.py

``CONTRACTS`` holds one successful and one failing call per tool, made through an MCP
client session with the backends mocked, and pins what the client receives.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from mcp_wire import _server_session, is_error, schema_of, structured
import pytest

from pyeuropepmc.core.error_codes import ErrorCodes
from pyeuropepmc.core.exceptions import APIClientError
from pyeuropepmc.mcp import server as srv

SNAPSHOT = Path(__file__).parent / "data" / "tool_schemas.json"
UPDATE_VAR = "UPDATE_MCP_SNAPSHOT"
REGENERATE = f"{UPDATE_VAR}=1 pytest tests/mcp/unit/test_mcp_contracts.py"


def _input_contract(tool: Any) -> dict[str, Any]:
    schema = schema_of(tool)
    return {
        "required": sorted(schema.get("required", [])),
        "properties": {
            name: {k: v for k, v in prop.items() if k not in ("title", "description")}
            for name, prop in schema.get("properties", {}).items()
        },
    }


def _live_contracts() -> dict[str, Any]:
    tools = asyncio.run(srv.mcp.list_tools())
    return {tool.name: _input_contract(tool) for tool in sorted(tools, key=lambda t: t.name)}


def _drift(expected: dict[str, Any], live: dict[str, Any]) -> list[str]:
    lines = [f"tool removed: {n}" for n in sorted(expected.keys() - live.keys())]
    lines += [f"tool added: {n}" for n in sorted(live.keys() - expected.keys())]
    for name in sorted(expected.keys() & live.keys()):
        old, new = expected[name], live[name]
        if old["required"] != new["required"]:
            lines.append(f"{name}: required {old['required']} -> {new['required']}")
        before, after = old["properties"], new["properties"]
        for prop in sorted(before.keys() | after.keys()):
            if before.get(prop) != after.get(prop):
                lines.append(f"{name}.{prop}: {before.get(prop)} -> {after.get(prop)}")
    return lines


def test_input_schemas_match_the_snapshot():
    live = _live_contracts()
    if os.environ.get(UPDATE_VAR):
        SNAPSHOT.parent.mkdir(exist_ok=True)
        SNAPSHOT.write_text(json.dumps(live, indent=2) + "\n", encoding="utf-8")
    drift = _drift(json.loads(SNAPSHOT.read_text(encoding="utf-8")), live)
    assert not drift, (
        "MCP tool input schemas differ from the snapshot:\n  "
        + "\n  ".join(drift)
        + f"\nIf the change is intended, regenerate with: {REGENERATE}"
    )


# --- payloads ----------------------------------------------------------------

JATS = (
    '<article><front><article-meta><article-id pub-id-type="pmcid">PMC42</article-id>'
    "<title-group><article-title>T</article-title></title-group></article-meta></front>"
    '<body><sec id="s1"><title>Methods</title><p>We measured the samples.</p></sec></body>'
    "</article>"
)
RECORD = {
    "id": "1",
    "pmid": "1",
    "pmcid": "PMC42",
    "doi": "10.1234/x",
    "source": "MED",
    "isOpenAccess": "Y",
    "title": "T",
}


def _client(monkeypatch) -> MagicMock:
    client = MagicMock()
    client.search_all.return_value = [RECORD]
    client.get_hit_count.return_value = 1
    client.get_cache_stats.return_value = {}
    srv._client_cache.set(client)
    # analyze_search counts through clients of its own, not the cached one. A real one would
    # reach Europe PMC: allow_hosts guards connect(), and core/network.py uses connect_ex().
    monkeypatch.setattr(srv, "_new_counting_client", lambda: client)
    return client


def _articles(monkeypatch) -> MagicMock:
    client = MagicMock()
    client.get_citations.return_value = {"citationList": {"citation": [{"id": "2"}]}}
    client.get_references.return_value = {"referenceList": {"reference": []}}
    client.get_data_links.return_value = {}
    client.get_lab_links.return_value = {}
    srv._article_client_cache.set(client)
    return client


def _fulltext(monkeypatch) -> None:
    _client(monkeypatch)
    client = MagicMock()
    client.get_fulltext_content.return_value = JATS
    client.download_pdf_by_pmcid.return_value = None
    srv._fulltext_client_cache.set(client)


# Its message is the one for HTTP 429, which tools that report upstream errors pass on.
UPSTREAM = APIClientError(ErrorCodes.RATE429)


def _search_fails(monkeypatch) -> None:
    client = _client(monkeypatch)
    client.search_all.side_effect = UPSTREAM
    client.get_hit_count.side_effect = UPSTREAM


def _no_record(monkeypatch) -> None:
    _client(monkeypatch).search_all.return_value = []


def _articles_fail(monkeypatch) -> None:
    _articles(monkeypatch).get_references.side_effect = UPSTREAM


def _unified(monkeypatch) -> None:
    unified = MagicMock()
    report = MagicMock(total_input=1, total_output=1, duplicates_removed=0)
    unified.search.return_value = ([{"title": "T"}], report)
    monkeypatch.setattr(srv, "UNIFIED_AVAILABLE", True)
    srv._unified_cache.set(unified)


def _walker(monkeypatch) -> None:
    walker = MagicMock()
    report = MagicMock(total_input=1, total_output=1, duplicates_removed=0)
    walker.snowball.return_value = ([{"title": "T"}], report)
    monkeypatch.setattr(srv, "CITATION_WALKER_AVAILABLE", True)
    srv._citation_walker_cache.set(walker)


def _trials(monkeypatch) -> None:
    trials = MagicMock()
    trials.search.return_value = []
    monkeypatch.setattr(srv, "CLINICAL_TRIALS_AVAILABLE", True)
    srv._clinical_trials_cache.set(trials)


def _fts(monkeypatch) -> None:
    index = MagicMock()
    index.return_value.search.return_value = []
    index.return_value.stats.return_value = {}
    monkeypatch.setattr(srv, "FTS_AVAILABLE", True)
    monkeypatch.setattr(srv, "FullTextIndex", index, raising=False)


def _figures(monkeypatch) -> None:
    _fulltext(monkeypatch)
    extractor = MagicMock()
    extractor.extract_from_xml.return_value = [{"figure_type": "figure"}]
    monkeypatch.setattr(srv, "FIGURE_EXTRACTOR_AVAILABLE", True)
    srv._figure_extractor_cache.set(extractor)


def _status(monkeypatch) -> None:
    monkeypatch.setattr(srv.st, "probe", lambda get: {})
    monkeypatch.setattr(srv.st, "build_result", lambda results, now: {"status": "ok"})


def _status_fails(monkeypatch) -> None:
    monkeypatch.setattr(srv, "_status_snapshot", MagicMock(side_effect=OSError("probe")))


def _cache_stats_fail(monkeypatch) -> None:
    monkeypatch.setattr(srv, "_client_cache_stats", MagicMock(side_effect=OSError("stats")))


def _annotations(monkeypatch) -> None:
    client = MagicMock()
    client.get_annotations_by_article_ids.return_value = {"raw": [{"annotations": []}]}
    client.get_annotations_by_entity.return_value = {"raw": {"articles": []}}
    srv._annotations_client_cache.set(client)


def _unpaywall(monkeypatch) -> None:
    _client(monkeypatch)
    client = MagicMock()
    client.lookup_by_doi.return_value = None
    srv._unpaywall_client_cache.set(client)


def _enricher(monkeypatch) -> None:
    enricher = MagicMock()
    enricher.clients = {"europepmc": object()}
    enricher.enrich_paper.return_value = {}
    srv._enricher_cache.set(enricher)


def _llm(monkeypatch) -> None:
    _client(monkeypatch)
    agent = MagicMock()
    for method in (
        "analyze_citation_context",
        "compare_citations",
        "summarize_citations",
        "screen_papers",
        "analyze_research_question",
        "analyze_preprint",
        "generate_literature_review",
        "build_knowledge_graph",
    ):
        getattr(agent, method).return_value = {"summary": "s"}
    monkeypatch.setattr(srv, "_require_llm", lambda: agent)


def _no_llm(monkeypatch) -> None:
    monkeypatch.setattr(srv, "LLM_AVAILABLE", False)


def _bibliography(monkeypatch) -> None:
    entry = MagicMock(citation_key="k", entry_type="article", fields={"title": "T"})
    library = MagicMock(entries=[entry])
    library.__len__.return_value = 1
    manager, converter = MagicMock(), MagicMock()
    manager.parse_string.return_value = library
    manager.merge.return_value = library
    manager.validate.return_value = []
    converter.to_ris.return_value = "TY  - JOUR"
    converter.to_csl_json.return_value = {"id": "k"}
    monkeypatch.setattr(srv, "_require_bibliography", lambda: (manager, converter, None))


def _resolver(found: bool):
    def setup(monkeypatch) -> None:
        resolver = MagicMock()
        ref = MagicMock()
        ref.to_dict.return_value = {"title": "T"}
        resolver.resolve_doi.return_value = resolver.resolve_pmid.return_value = (
            ref if found else None
        )
        monkeypatch.setattr(srv, "_require_resolver", lambda: resolver)

    return setup


def _off(flag: str):
    return lambda monkeypatch: monkeypatch.setattr(srv, flag, False)


def _nothing(monkeypatch) -> None:
    pass


@dataclass
class Call:
    args: dict[str, Any]
    setup: Any = _nothing
    # success: the exact keys of structuredContent; failure: text in the error message
    keys: set[str] = field(default_factory=set)
    message: str = ""


def ok(args: dict[str, Any], keys: str, setup: Any = _nothing) -> Call:
    return Call(args, setup, keys=set(keys.split()))


def fails(args: dict[str, Any], message: str, setup: Any = _nothing) -> Call:
    return Call(args, setup, message=message)


# Tools whose Python return type is not a dict are wrapped by the SDK in {"result": ...}.
CONTRACTS: dict[str, tuple[Call, Call]] = {
    "unified_search": (
        ok({"query": "q"}, "results dedup", _unified),
        fails({"query": "q"}, "not available", _off("UNIFIED_AVAILABLE")),
    ),
    "search_papers": (
        ok({"query": "q"}, "result", _client),
        fails({"query": "q"}, "Error executing tool search_papers", _search_fails),
    ),
    "count_papers": (
        ok({"query": "q"}, "query hit_count", _client),
        fails({"query": "q"}, str(UPSTREAM), _search_fails),
    ),
    "analyze_search": (
        ok(
            {"query": "q", "metrics": ["open_access"]},
            "query hit_count limit records_read metrics",
            _client,
        ),
        fails({"query": "q", "metrics": ["open_access"]}, str(UPSTREAM), _search_fails),
    ),
    "get_paper_details": (
        ok({"pmid": "1"}, "id pmid pmcid doi source isOpenAccess title", _client),
        fails({}, "At least one ID"),
    ),
    "search_authors": (
        ok({"query": "q"}, "result", _client),
        fails({"query": "q"}, "Error executing tool search_authors", _search_fails),
    ),
    "get_paper_citations": (
        ok({"pmid": "1"}, "result", _articles),
        fails({"pmid": "1", "source": "??"}, "short code"),
    ),
    "get_paper_references": (
        ok({"article_id": "1"}, "referenceList", _articles),
        fails({"article_id": "1"}, str(UPSTREAM), _articles_fail),
    ),
    "citation_snowball": (
        ok({"identifier": "PMID:1"}, "paper_count dedup papers", _walker),
        fails({"identifier": "PMID:1", "strategy": "sideways"}, "strategy"),
    ),
    "clinical_trial_search": (
        ok({"query": "q"}, "trial_count trials", _trials),
        fails({"query": "q"}, "not available", _off("CLINICAL_TRIALS_AVAILABLE")),
    ),
    "fulltext_index_query": (
        ok({"query": "q"}, "results stats", _fts),
        fails({"query": "q"}, "not available", _off("FTS_AVAILABLE")),
    ),
    "get_paper_fulltext": (
        ok(
            {"pmcid": "PMC42"},
            "pmcid pmid doi title journal pub_date license sections_available format content "
            "total_chars returned_chars truncated reference_count",
            _fulltext,
        ),
        fails({"pmcid": "PMC42"}, "No Europe PMC record", _no_record),
    ),
    "paper_figures": (
        ok({"pmcid": "PMC42"}, "figure_count counts_by_type figures", _figures),
        fails({}, "One of pmcid, pmid, or doi"),
    ),
    "epmc_status": (
        ok({}, "status cached age_seconds", _status),
        fails({}, "Error executing tool epmc_status", _status_fails),
    ),
    "cache_status": (
        ok({}, "search article annotations xml service_status"),
        fails({}, "Error executing tool cache_status", _cache_stats_fail),
    ),
    "clear_cache": (
        ok({"scope": "all"}, "scope results"),
        fails({"scope": "bogus"}, "scope"),
    ),
    "validate_query": (
        ok({"query": "a"}, "valid problems warnings normalized"),
        fails({}, "query"),
    ),
    "build_query": (
        ok({"all_of": ["a"]}, "query explanation warnings"),
        fails({}, "Error executing tool build_query"),
    ),
    "translate_query": (
        ok({"query": "a"}, "target query exact warnings dropped"),
        fails({"query": "a AND"}, "Fix the query first"),
    ),
    "evaluate_query": (
        ok(
            {"query": "a", "included_pmids": ["1"]},
            "total_hits included excluded precision_on_seeds f1_on_seeds warnings",
            _client,
        ),
        fails({"query": "a AND", "included_pmids": ["1"]}, "Fix the query first"),
    ),
    "export_papers": (
        ok(
            {"query": "a", "format": "json"},
            "format content exported found truncated returned_chars skipped notes "
            "total_hits next_skip",
            _client,
        ),
        fails({}, "either query or ids"),
    ),
    "get_papers_batch": (
        ok({"ids": ["1"]}, "requested distinct by_status results", _client),
        fails({"ids": ["1"], "fields": ["nope"]}, "nope"),
    ),
    "get_papers_fulltext_batch": (
        ok(
            {"ids": ["1"]},
            "requested by_status total_chars_returned budget_exhausted results",
            _fulltext,
        ),
        fails({"ids": ["1"]}, "not available", _off("FULLTEXT_AVAILABLE")),
    ),
    "find_open_access": (
        ok(
            {"doi": "10.1234/x"},
            "doi pmcid europepmc_fulltext found is_oa oa_status best_location alternatives "
            "location_count note",
            _unpaywall,
        ),
        fails({"doi": "abc"}, "doi must look like"),
    ),
    "download_papers_pdf": (
        ok({"ids": ["1"]}, "requested directory manifest by_status results", _fulltext),
        fails({"ids": ["1"]}, "not available", _off("FULLTEXT_AVAILABLE")),
    ),
    "get_paper_annotations": (
        ok(
            {"pmcid": "PMC42"},
            "article found annotation_count entity_count by_type available_types entities "
            "truncated",
            _annotations,
        ),
        fails({}, "One of pmcid, pmid, or doi"),
    ),
    "find_papers_by_entity": (
        ok(
            {"entity": "BRCA1"},
            "entity article_count articles_filtered_out articles next_cursor",
            _annotations,
        ),
        fails({"entity": " "}, "entity must not be empty"),
    ),
    "get_paper_data_links": (
        ok(
            {"pmid": "1"},
            "article total matching categories schemes links truncated",
            _articles,
        ),
        fails({}, "One of pmcid, pmid, or doi"),
    ),
    "get_paper_lab_links": (
        ok({"pmid": "1"}, "article available_providers link_count providers", _articles),
        fails({}, "One of pmcid, pmid, or doi"),
    ),
    "enrich_paper": (
        ok(
            {"pmid": "1", "include": ["impact"]},
            "found article impact sources complete time_budget_seconds",
            _enricher,
        ),
        fails({}, "One of pmcid, pmid, or doi"),
    ),
    "pico_decompose": (
        ok(
            {"question": "Does aspirin reduce stroke in adults?"},
            "framework complete elements missing optional_missing relation notes query "
            "query_built_from query_check method",
        ),
        fails({"question": "aspirin", "query_elements": ["bogus"]}, "unknown element"),
    ),
    "tag_paper_sentences": (
        ok(
            {"pmcid": "PMC42"},
            "pmcid pmid doi title roles statistics sentences_matching sentences_returned "
            "total_chars returned_chars truncated method",
            _fulltext,
        ),
        fails({"pmcid": "PMC42", "roles": ["nope"]}, "nope"),
    ),
    "mesh_expand": (
        ok({"terms": ["asthma"]}, "source terms unmatched query query_check snapshot"),
        fails({"terms": [" "]}, "at least one non-empty term"),
    ),
    "analyze_citations": (
        ok({"pmid": "1", "context": "c"}, "summary", _llm),
        fails({"pmid": "1", "context": "c"}, "LLM tools not available", _no_llm),
    ),
    "compare_citations": (
        ok({"pmid1": "1", "pmid2": "2"}, "summary", _llm),
        fails({"pmid1": "1", "pmid2": "2"}, "LLM tools not available", _no_llm),
    ),
    "summarize_citations": (
        ok({"pmid": "1"}, "summary", _llm),
        fails({"pmid": "1"}, "LLM tools not available", _no_llm),
    ),
    "paper_screening": (
        ok(
            {"query": "q", "inclusion_criteria": ["a"], "exclusion_criteria": ["b"]},
            "summary",
            _llm,
        ),
        fails(
            {"query": "q", "inclusion_criteria": ["a"], "exclusion_criteria": ["b"]},
            "LLM tools not available",
            _no_llm,
        ),
    ),
    "research_question_analysis": (
        ok({"research_question": "q"}, "summary", _llm),
        fails({"research_question": "q"}, "LLM tools not available", _no_llm),
    ),
    "preprint_analysis": (
        ok({"pmid": "1"}, "summary", _llm),
        fails({"pmid": "1"}, "LLM tools not available", _no_llm),
    ),
    "literature_review": (
        ok({"research_topic": "t", "key_concepts": ["a"]}, "summary", _llm),
        fails({"research_topic": "t", "key_concepts": ["a"]}, "LLM tools not available", _no_llm),
    ),
    "knowledge_graph": (
        ok({"research_domain": "d"}, "summary", _llm),
        fails({"research_domain": "d"}, "LLM tools not available", _no_llm),
    ),
    "bib_parse_string": (
        ok({"content": "x"}, "entries_count keys entries", _bibliography),
        fails({"content": "x"}, "not available", _off("BIBTEXPARSER_AVAILABLE")),
    ),
    "bib_validate": (
        ok({"content": "x"}, "entries issues_count issues", _bibliography),
        fails({"content": "x"}, "not available", _off("BIBTEXPARSER_AVAILABLE")),
    ),
    "bib_to_ris": (
        ok({"content": "x"}, "result", _bibliography),
        fails({"content": "x"}, "not available", _off("BIBTEXPARSER_AVAILABLE")),
    ),
    "bib_to_csl": (
        ok({"content": "x"}, "result", _bibliography),
        fails({"content": "x"}, "not available", _off("BIBTEXPARSER_AVAILABLE")),
    ),
    "bib_merge": (
        ok(
            {"libraries": ["x", "y"]},
            "input_libraries total_entries_before merged_entries deduplicated keys",
            _bibliography,
        ),
        fails({"libraries": ["x"]}, "not available", _off("BIBTEXPARSER_AVAILABLE")),
    ),
    "ref_resolve_doi": (
        ok({"doi": "10.1234/x"}, "title", _resolver(found=True)),
        fails({"doi": "10.1234/x"}, "No metadata found", _resolver(found=False)),
    ),
    "ref_resolve_pmid": (
        ok({"pmid": "1"}, "title", _resolver(found=True)),
        fails({"pmid": "1"}, "No metadata found", _resolver(found=False)),
    ),
}


def _reset_singletons() -> None:
    for value in vars(srv).values():
        if isinstance(value, srv._Lazy):
            value.reset()
    srv._fulltext_xml_cache.reset()
    srv._status_cache.reset()


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    monkeypatch.setenv(srv.pdf.ENV_DIR, str(tmp_path))
    _reset_singletons()
    yield
    _reset_singletons()


@asynccontextmanager
async def _memory_session():
    """A client session connected to ``srv.mcp`` in this process, so mocks apply."""
    if srv._MCP_SDK_2:
        from mcp import Client

        async with Client(srv.mcp) as client:
            yield client
    else:
        from mcp.shared.memory import create_connected_server_and_client_session

        async with create_connected_server_and_client_session(srv.mcp._mcp_server) as session:
            yield session


def _call(name: str, args: dict[str, Any]) -> Any:
    async def run() -> Any:
        async with _memory_session() as session:
            return await session.call_tool(name, args)

    return asyncio.run(run())


def test_every_tool_has_a_payload_contract():
    assert set(CONTRACTS) == set(json.loads(SNAPSHOT.read_text(encoding="utf-8")))


@pytest.mark.parametrize("name", CONTRACTS)
def test_success_payload(name, monkeypatch):
    call = CONTRACTS[name][0]
    call.setup(monkeypatch)

    result = _call(name, call.args)

    assert not is_error(result), result.content[0].text
    assert set(structured(result)) == call.keys


@pytest.mark.parametrize("name", CONTRACTS)
def test_error_payload(name, monkeypatch):
    call = CONTRACTS[name][1]
    call.setup(monkeypatch)

    result = _call(name, call.args)

    assert is_error(result)
    assert structured(result) is None
    assert [block.type for block in result.content] == ["text"]
    assert call.message in result.content[0].text


async def test_stdio_round_trip_of_the_query_tools():
    async with _server_session() as (session, _init_result):
        tools = {t.name: t for t in (await session.list_tools()).tools}
        assert {n: _input_contract(t) for n, t in tools.items()} == json.loads(
            SNAPSHOT.read_text(encoding="utf-8")
        )
        translate = schema_of(tools["translate_query"])
        assert translate["required"] == ["query"]
        assert translate["properties"]["target"]["default"] == "pubmed"

        checked = await session.call_tool("validate_query", {"query": "lumilark AND"})
        assert not is_error(checked)
        assert structured(checked)["valid"] is False
        assert structured(checked)["normalized"] is None
        assert [p["code"] for p in structured(checked)["problems"]] == ["TRAILING_OPERATOR"]

        refused = await session.call_tool("translate_query", {"query": "lumilark AND"})
        assert is_error(refused)
        assert "Fix the query first" in refused.content[0].text

        translated = await session.call_tool("translate_query", {"query": "TITLE:lumilark"})
        assert not is_error(translated)
        assert structured(translated)["target"] == "pubmed"
        assert structured(translated)["query"] == "lumilark[ti]"
