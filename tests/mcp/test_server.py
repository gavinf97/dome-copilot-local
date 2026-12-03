"""The MCP server as a client sees it, in this process. No transport and no network."""

import asyncio

import pytest

from dome_copilot.core.fields import NULL_TEXT, PATHS
from dome_copilot.mcp import server

pytest.importorskip("mcp")

TOOLS = {
    "resolve_publication",
    "fetch_open_text",
    "read_pdf",
    "check_quotes",
    "validate_entry",
    "build_entry",
    "save_draft",
    "list_providers",
    "draft_with_model",
}


@pytest.fixture(scope="module")
def built():
    return server.build()


def listed(built):
    return {tool.name: tool for tool in asyncio.run(built.list_tools())}


def test_offers_every_tool_with_a_description(built):
    found = listed(built)
    assert set(found) == TOOLS == set(server.DESCRIPTIONS)
    for tool in found.values():
        assert tool.description == server.DESCRIPTIONS[tool.name]
        assert tool.title


def test_save_draft_says_a_person_agrees_first_and_the_token_cannot_submit(built):
    tool = listed(built)["save_draft"]
    assert "only after the person says yes" in tool.description
    assert "cannot submit" in tool.description
    assert tool.input_schema["properties"]["dry_run"]["default"] is True
    assert tool.annotations.read_only_hint is False
    assert tool.annotations.destructive_hint is False


def test_draft_with_model_warns_about_sending_the_paper_and_cost(built):
    tool = listed(built)["draft_with_model"]
    assert "sends the paper's text to that model provider" in tool.description
    assert "may cost money" in tool.description
    assert tool.annotations.read_only_hint is False


def test_reading_tools_are_marked_read_only(built):
    found = listed(built)
    for name in ("read_pdf", "check_quotes", "validate_entry", "build_entry", "list_providers"):
        assert found[name].annotations.read_only_hint is True
        assert found[name].annotations.open_world_hint is False


def test_a_tool_runs_through_the_server(built):
    answers = [{"path": p, "value": NULL_TEXT} for p in PATHS]
    result = asyncio.run(
        built.call_tool("build_entry", {"answers": answers, "publication": {"title": "T"}})
    )
    assert not result.is_error
    assert result.structured_content["entry"]["isAiGenerated"] is True


def test_a_tool_fault_reaches_the_model_as_a_sentence(built):
    from mcp.server.mcpserver.exceptions import ToolError

    with pytest.raises(ToolError, match="full path"):
        asyncio.run(built.call_tool("read_pdf", {"path": "paper.pdf"}))


def test_main_says_what_to_install_without_the_sdk(monkeypatch, capsys):
    import sys

    monkeypatch.setitem(sys.modules, "mcp.server", None)
    assert server.main() == 1
    assert "pip install" in capsys.readouterr().err
