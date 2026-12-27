"""No tool can undo an action or read the log (F17 AC9, `04-security-privacy.md` §3).

A model that could take back an action could hide one, and a model that could
read the log would read it out to the page that asked. Both are clicks in the
panel, and this holds the plugins that ship to it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from scout.plugins import read_manifest
from scout.sdk import Context
from scout.sdk.context import SCOPE_ATTRIBUTES, SCOPES

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"
SHIPPED = sorted(path.parent.name for path in PLUGINS.glob("*/plugin.toml"))

REACHES_THE_LOG = re.compile(r"undo|audit|action_log|history")


@pytest.mark.parametrize("name", SHIPPED)
def test_ac9_no_shipped_tool_undoes_or_reads_the_log(name: str) -> None:
    named = [tool.name for tool in read_manifest(PLUGINS / name).tools]

    assert not [tool for tool in named if REACHES_THE_LOG.search(tool)]


def test_ac9_no_scope_gives_a_plugin_the_log() -> None:
    reachable = {*SCOPES, *(name for names in SCOPE_ATTRIBUTES.values() for name in names)}
    reachable |= set(dir(Context))

    assert not [name for name in reachable if REACHES_THE_LOG.search(name)]


def test_ac9_no_plugin_imports_the_store() -> None:
    """The one way round the two rules above, for a plugin that ships."""
    reaching = [
        str(path.relative_to(PLUGINS))
        for path in PLUGINS.rglob("*.py")
        if re.search(r"^\s*(from|import) scout\.store", path.read_text("utf-8"), re.MULTILINE)
    ]

    assert reaching == []
