"""Regression tests for defects found in the source review of the agentic package."""

from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit


def test_human_in_the_loop_pause_is_not_turned_into_an_error():
    pytest.importorskip("langgraph.errors")
    from langgraph.errors import GraphInterrupt

    from pyeuropepmc.agentic.langgraph.graph import SupervisorClaimWorkflow

    workflow = SupervisorClaimWorkflow(MagicMock(), MagicMock(), MagicMock(), MagicMock())
    workflow._human_decisions = MagicMock(side_effect=GraphInterrupt())

    with pytest.raises(GraphInterrupt):
        workflow._decisions_node({"auto_accept": False})


def test_prompt_templates_do_not_html_escape_paper_data(tmp_path):
    pytest.importorskip("jinja2")
    from pyeuropepmc.prompts import PromptTemplates

    (tmp_path / "title.md").write_text("Title: {{ title }}")

    text = PromptTemplates(templates_dir=tmp_path).render(
        "title.md", title="Diagnosis & <b>Care</b>"
    )

    assert text == "Title: Diagnosis & <b>Care</b>"
