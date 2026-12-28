"""Agent icons derived from the key name: known brands win, removed brands fall back."""
import json
import re
from pathlib import Path

import pytest

from backend.services import agents


@pytest.mark.parametrize("name,icon", [
    ("Claude Helper", "claude"),
    ("Codex Bot", "codex"),  # first keyword in the name wins, not the table order
    ("Neon Helper", "antigravity"),
    ("Gemini Helper", "antigravity"),
    ("hydrogen-2", "antigravity"),
    ("Carbon", "antigravity"),
    ("argon", "antigravity"),
    ("helium", "antigravity"),
    ("Kimi Helper", "key"),  # removed brand: plain key fallback
    ("MiniMax", "key"),
    ("Qwen", "key"),
    ("GLM", "key"),
    ("Copilot", "key"),
    ("krypton", "key"),  # not transferred to antigravity
    ("bard", "key"),
    ("T3Code Helper", "t3code"),
    ("agent smith", "none"),
    ("happy api", "key"),  # short words only count standalone
])
def test_icon_for_name(name, icon):
    assert agents.icon_for_name(name) == icon


@pytest.mark.parametrize("stored,icon", [
    ("gemini", "key"),  # a stored removed icon derives from the name again
    ("kimi", "claude"),
    ("github-copilot", "key"),
    ("t3code", "t3code"),
    ("none", "none"),
])
def test_effective_icon_falls_back_for_removed_ids(stored, icon):
    assert agents.effective_icon(stored, "Claude" if icon == "claude" else "plain name") == icon


def test_removed_icons_are_not_offered():
    offered = {icon for icon, _label, _keys in agents.AGENT_ICONS}
    assert offered.isdisjoint({"gemini", "glm", "kimi", "minimax", "qwen", "github-copilot"})
    assert [icon for icon, _label, _keys in agents.AGENT_ICONS].index("antigravity") < \
        [icon for icon, _label, _keys in agents.AGENT_ICONS].index("muse-code")


def test_frontend_icon_table_matches_backend():
    source = (Path(__file__).parents[1] / "web/js/70-comments-popovers.js").read_text(encoding="utf-8")
    rows = re.findall(r'^  \{ id: "([^"]+)", .*?keywords: (\[.*?\])', source, re.M)
    assert [(icon, tuple(json.loads(words))) for icon, words in rows] == \
        [(icon, words) for icon, _label, words in agents.AGENT_ICONS]
