"""Importing the MCP server must not load the LLM libraries."""

from __future__ import annotations

import subprocess
import sys

import pytest

from pyeuropepmc.agentic import llm_client


def test_server_import_does_not_load_llm_libraries() -> None:
    code = (
        "import sys\n"
        "import pyeuropepmc.mcp.server\n"
        "heavy = ('langchain_openai', 'openai', 'langchain_core', 'langsmith')\n"
        "leaked = [name for name in heavy if name in sys.modules]\n"
        "sys.exit('loaded on import: ' + ', '.join(leaked) if leaked else 0)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=False, timeout=110
    )
    assert result.returncode == 0, result.stderr


def test_langchain_names_stay_importable() -> None:
    pytest.importorskip("langchain_openai")
    from langchain_core.messages import HumanMessage, SystemMessage
    from langchain_core.prompts import PromptTemplate
    from langchain_openai import ChatOpenAI

    assert llm_client.ChatOpenAI is ChatOpenAI
    assert llm_client.HumanMessage is HumanMessage
    assert llm_client.SystemMessage is SystemMessage
    assert llm_client.PromptTemplate is PromptTemplate


def test_missing_library_resolves_to_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "langchain_openai", None)
    assert llm_client.ChatOpenAI is None


def test_unknown_name_raises_attribute_error() -> None:
    with pytest.raises(AttributeError, match="NoSuchName"):
        llm_client.NoSuchName  # noqa: B018


def test_client_builds_model_and_sends_message(tmp_path) -> None:
    pytest.importorskip("langchain_openai")
    client = llm_client.LLMClient(api_key="test-key", model="test-model", cache_dir=tmp_path)
    assert type(client.llm).__name__ == "ChatOpenAI"

    class _Model:
        def invoke(self, messages):
            return type("Reply", (), {"content": f"{type(messages[0]).__name__}:ok"})()

    client.llm = _Model()
    assert client.generate("hello") == "HumanMessage:ok"
