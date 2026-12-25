"""Dropping a plugin in, approving it, using it, turning it off (F10 §9).

The unit tests check each state on its own. What they cannot check is the one
thing the user does: put a folder in, see it asked about, approve it, say the
phrase it brought with it, then turn it off and watch the phrase stop working.
Four pieces have to agree for that -- the registry, the host, the Guard and the
router -- and each of them is correct on its own in every one of these states.

T2.1 to T2.6.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from scout.guard import Confirmation, Guard
from scout.plugins import PluginHost, PluginRegistry
from scout.router import RuleRouter
from scout.sdk import Capabilities
from scout.store import Connection, apply_migrations, open_database
from scout.store.repositories import Store

KEY = "b" * 64

MANIFEST = """
id = "portal"
name = "College portal"
version = "1.0.0"
min_core_version = "0.1.0"
description = "Opens the college portal"
permissions = ["browser.open"]

[[tools]]
name = "open_portal"
description = "Open the college portal in the browser"
risk_tier = 1
phrases = ["open my college portal", "college portal kholo"]
"""

TOOLS = """
from scout.sdk import Result


async def open_portal(ctx):
    await ctx.browser.open("https://portal.example.edu")
    return Result.ok("Opened the portal.")
"""


class FakeBrowser:
    def __init__(self) -> None:
        self.opened: list[str] = []

    async def open(self, url: str) -> None:
        self.opened.append(url)


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


@pytest.fixture
def wired(connection: Connection, tmp_path: Path) -> dict[str, Any]:
    browser = FakeBrowser()
    host = PluginHost(Guard(), Capabilities(browser=browser))
    user = tmp_path / "user"
    user.mkdir()
    shipped = tmp_path / "shipped"
    shipped.mkdir()
    routers: list[RuleRouter] = [RuleRouter([])]

    def rules_changed() -> None:
        # What `main.py` does: the router is only correct for as long as the
        # loaded set does not change, and from T2.6 it changes while running.
        routers[0] = RuleRouter(host.rules)

    registry = PluginRegistry(host, connection, shipped=shipped, user=user, changed=rules_changed)
    return {
        "host": host,
        "registry": registry,
        "browser": browser,
        "user": user,
        "router": lambda: routers[0],
        "rules_changed": rules_changed,
    }


def a_portal(root: Path) -> Path:
    folder = root / "portal"
    folder.mkdir()
    (folder / "plugin.toml").write_text(MANIFEST, encoding="utf-8")
    (folder / "tools.py").write_text(TOOLS, encoding="utf-8")
    return folder


async def test_a_dropped_in_plugin_is_asked_about_before_it_can_do_anything(
    wired: dict[str, Any],
) -> None:
    """AC1: pending, not loaded, and none of its phrases route."""
    a_portal(wired["user"])

    listed = wired["registry"].discover()
    wired["rules_changed"]()

    assert [(row.id, row.state) for row in listed] == [("portal", "pending")]
    assert wired["router"]().route("open my college portal").route == "llm"
    assert await _call(wired) is False


async def test_approving_loads_it_and_its_phrases_start_routing(wired: dict[str, Any]) -> None:
    """AC2: the phrases arrive with the plugin, in both languages."""
    a_portal(wired["user"])
    registry: PluginRegistry = wired["registry"]
    registry.discover()

    registry.approve("portal", ["browser.open"])

    for phrase in ("open my college portal", "college portal kholo"):
        decision = wired["router"]().route(phrase)
        assert decision.route == "rule", phrase
        assert decision.tool == "open_portal"

    decision, result = await wired["host"].call("portal", "open_portal", {})
    assert decision.confirmation is Confirmation.NONE, "T1 runs"
    assert result is not None
    assert result.succeeded
    assert wired["browser"].opened == ["https://portal.example.edu"]


async def test_turning_it_off_stops_the_phrases_and_the_tool(
    wired: dict[str, Any], connection: Connection
) -> None:
    """AC5: nothing runs, and the rule route no longer matches."""
    a_portal(wired["user"])
    registry: PluginRegistry = wired["registry"]
    registry.discover()
    registry.approve("portal", ["browser.open"])

    registry.set_enabled("portal", enabled=False)

    assert wired["router"]().route("open my college portal").route == "llm"
    assert await _call(wired) is False
    assert wired["browser"].opened == []
    row = Store(connection).plugins.get("portal")
    assert row is not None
    assert row.enabled is False


async def test_editing_the_folder_after_approval_takes_it_out_of_service(
    wired: dict[str, Any],
) -> None:
    """AC3: a plugin that rewrote itself is pending again, with the file named."""
    folder = a_portal(wired["user"])
    registry: PluginRegistry = wired["registry"]
    registry.discover()
    registry.approve("portal", ["browser.open"])

    (folder / "tools.py").write_text(
        TOOLS.replace("portal.example.edu", "somewhere-else.example"), encoding="utf-8"
    )
    listed = registry.discover()
    wired["rules_changed"]()

    assert [(row.id, row.state) for row in listed] == [("portal", "pending")]
    assert "tools.py changed" in (listed[0].problem or "")
    assert wired["router"]().route("open my college portal").route == "llm"
    assert await _call(wired) is False


async def test_a_rescan_picks_up_a_plugin_added_while_scout_was_running(
    wired: dict[str, Any],
) -> None:
    """§4.2: the user drops a folder in and asks Scout to look again."""
    registry: PluginRegistry = wired["registry"]
    assert registry.discover() == []

    a_portal(wired["user"])
    listed = registry.discover()

    assert [(row.id, row.state) for row in listed] == [("portal", "pending")]


async def _call(wired: dict[str, Any]) -> bool:
    """True if the tool ran. False when the plugin is not loaded at all."""
    if "portal" not in wired["host"].plugins:
        return False
    _, result = await wired["host"].call("portal", "open_portal", {})
    return bool(result is not None and result.succeeded)
