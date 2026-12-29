"""The repo skill and the MCP server must name the same tools."""
import asyncio
import re
from pathlib import Path

from backend.mcp_server import mcp

SKILL = Path(__file__).resolve().parent.parent / "skills" / "typst-editor" / "SKILL.md"


def test_skill_names_the_registered_tools_and_their_parameters():
    tools = {t.name: set(t.parameters["properties"]) for t in asyncio.run(mcp.list_tools())}
    text = SKILL.read_text(encoding="utf-8")
    for name in tools:
        assert f"`{name}" in text, f"skill never mentions {name}"
    calls = re.findall(r"\b([a-z_]+)\(([^()\n]*)\)", text)
    assert len(calls) > 10
    for name, args in calls:
        assert name in tools, f"skill names an unknown tool: {name}"
        unknown = set(re.findall(r"(\w+)=", args)) - tools[name]
        assert not unknown, f"{name} has no {unknown}"


def test_skill_description_fits_the_limits_of_agent_skills():
    description = re.search(r"^description: (.*)$", SKILL.read_text(encoding="utf-8"), re.M).group(1)
    assert len(description) <= 1024 and "<" not in description and "Use when" in description
