"""Installing a plugin: what is loaded, what is pending, and on whose say-so.

`F10-plugin-system.md` §4 and AC1 to AC5. The lifecycle this covers is the
user's side of the loader: a folder that appears is **pending** until the user
approves the permissions it asks for, a folder that changed after approval goes
back to pending, and a disabled plugin keeps its approval but stops loading.

T2.1, T2.4 and T2.6.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from scout.guard import Guard
from scout.plugins import PluginHost, PluginRegistry
from scout.plugins.manifest import MINIMUM_TIERS, ManifestError, read_manifest
from scout.plugins.wording import in_plain_words
from scout.sdk import Capabilities
from scout.sdk.context import SCOPES
from scout.store import Connection, apply_migrations, open_database
from scout.store.repositories import Store
from scout.version import as_numbers, core_version

KEY = "f" * 64

MANIFEST = """
id = "{plugin_id}"
name = "{name}"
version = "1.0.0"
min_core_version = "{needs}"
description = "A plugin for the tests"
permissions = {permissions}

[[tools]]
name = "do_something"
description = "Does something harmless"
risk_tier = 0
"""

TOOLS = """
from scout.sdk import Result


async def do_something(ctx):
    return Result.ok("done")
"""


def a_plugin(
    root: Path,
    plugin_id: str = "portal",
    *,
    name: str = "College portal",
    needs: str = "0.1.0",
    permissions: str = '["apps.launch"]',
) -> Path:
    folder = root / plugin_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "plugin.toml").write_text(
        MANIFEST.format(plugin_id=plugin_id, name=name, needs=needs, permissions=permissions),
        encoding="utf-8",
    )
    (folder / "tools.py").write_text(TOOLS, encoding="utf-8")
    return folder


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


@pytest.fixture
def host() -> PluginHost:
    return PluginHost(Guard(), Capabilities())


def a_registry(host: PluginHost, connection: Connection, tmp_path: Path) -> PluginRegistry:
    shipped = tmp_path / "shipped"
    shipped.mkdir(exist_ok=True)
    user = tmp_path / "user"
    user.mkdir(exist_ok=True)
    return PluginRegistry(host, connection, shipped=shipped, user=user)


# --- The manifest says which core it needs (T2.1) ---------------------------


def test_a_plugin_that_needs_a_newer_core_is_a_manifest_error(tmp_path: Path) -> None:
    """Said plainly, because the author is the one who can fix it."""
    folder = a_plugin(tmp_path, needs="9.0.0")

    with pytest.raises(ManifestError, match=r"needs core 9\.0\.0"):
        read_manifest(folder, core="0.2.0")


def test_a_plugin_that_needs_an_older_core_loads(tmp_path: Path) -> None:
    assert read_manifest(a_plugin(tmp_path, needs="0.1.0"), core="0.2.0").min_core_version == (
        0,
        1,
        0,
    )


def test_a_version_that_is_not_a_version_is_a_manifest_error(tmp_path: Path) -> None:
    with pytest.raises(ManifestError, match="min_core_version"):
        read_manifest(a_plugin(tmp_path, needs="soon"), core="0.2.0")


def test_the_core_knows_its_own_version() -> None:
    assert as_numbers(core_version()) >= (0, 2, 0)


def test_every_shipped_plugin_loads_on_this_core() -> None:
    """The check is worthless if the plugins Scout ships fail it."""
    shipped = Path(__file__).resolve().parents[2] / "plugins"
    for folder in sorted(path for path in shipped.iterdir() if path.is_dir()):
        read_manifest(folder)


# --- Permissions in words (T2.3) --------------------------------------------


def test_every_scope_has_words_for_the_approval_screen() -> None:
    """§4.3: the screen shows what a plugin may touch, not its scope strings."""
    for scope in SCOPES:
        words = in_plain_words(scope)
        assert words != scope, f"{scope} is shown as itself"
        # A sentence, not a label: the screen asks a question of the user.
        assert words[0].isupper(), f"{scope}: {words!r}"
        assert " " in words, f"{scope}: {words!r}"


def test_a_scope_with_a_target_names_the_target() -> None:
    assert "example.com" in in_plain_words("net:example.com")
    assert "Documents" in in_plain_words("fs.read:~/Documents")


# --- Discovery and approval (T2.4, T2.6) ------------------------------------


def test_a_new_plugin_is_pending_and_not_loaded(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    """AC1, and T2.6: a third-party plugin is off until the user says so."""
    registry = a_registry(host, connection, tmp_path)
    a_plugin(tmp_path / "user")

    listed = registry.discover()

    assert [(row.id, row.state) for row in listed] == [("portal", "pending")]
    assert host.plugins == {}
    assert host.rules == []
    assert Store(connection).plugins.all() == [], "nothing is recorded until approval"


def test_a_shipped_plugin_is_approved_at_install(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    """§12: the user approved Scout; six approvals on first run teach clicking."""
    registry = a_registry(host, connection, tmp_path)
    a_plugin(tmp_path / "shipped", "apps")

    listed = registry.discover()

    assert [(row.id, row.state, row.source) for row in listed] == [("apps", "loaded", "builtin")]
    assert "apps" in host.plugins


def test_approving_records_the_grant_and_the_checksum(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    """AC2, and T2.4: the row is the approval -- manifest, scopes, SHA-256."""
    registry = a_registry(host, connection, tmp_path)
    folder = a_plugin(tmp_path / "user")
    registry.discover()

    state = registry.approve("portal", ["apps.launch"])

    assert state is not None
    assert state.state == "loaded"
    row = Store(connection).plugins.get("portal")
    assert row is not None
    assert row.granted_permissions_json == ["apps.launch"]
    assert row.source == "local"
    assert row.sha256 == registry.checksum(folder)
    assert row.manifest_json["id"] == "portal"
    assert "portal" in host.plugins


def test_half_the_permissions_is_not_an_approval(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    """§4.3: the user approves the whole set or none of it."""
    registry = a_registry(host, connection, tmp_path)
    a_plugin(tmp_path / "user", permissions='["apps.launch", "clipboard.write"]')
    registry.discover()

    with pytest.raises(ValueError, match="not the permissions"):
        registry.approve("portal", ["apps.launch"])

    assert host.plugins == {}


def test_a_plugin_that_changed_after_approval_is_pending_again(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    """AC3: a plugin that edits itself after approval is LLM03's shape."""
    registry = a_registry(host, connection, tmp_path)
    folder = a_plugin(tmp_path / "user")
    registry.discover()
    registry.approve("portal", ["apps.launch"])

    (folder / "tools.py").write_text(TOOLS + "\n# and something else\n", encoding="utf-8")
    listed = registry.discover()

    assert [(row.id, row.state) for row in listed] == [("portal", "pending")]
    assert "changed" in (listed[0].problem or "")
    assert host.plugins == {}


def test_a_disabled_plugin_keeps_its_approval_and_stops_loading(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    """AC5, §4.5: turning one off is how a user finds out what broke."""
    registry = a_registry(host, connection, tmp_path)
    a_plugin(tmp_path / "user")
    registry.discover()
    registry.approve("portal", ["apps.launch"])

    registry.set_enabled("portal", enabled=False)

    assert host.plugins == {}
    row = Store(connection).plugins.get("portal")
    assert row is not None
    assert row.enabled is False
    assert row.granted_permissions_json == ["apps.launch"], "the approval is kept"
    assert [row.state for row in registry.discover()] == ["disabled"]

    registry.set_enabled("portal", enabled=True)
    assert "portal" in host.plugins


def test_removing_takes_away_the_approval_but_not_the_folder(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    """§4.5: the folder is the user's to delete."""
    registry = a_registry(host, connection, tmp_path)
    folder = a_plugin(tmp_path / "user")
    registry.discover()
    registry.approve("portal", ["apps.launch"])

    registry.remove("portal")

    assert Store(connection).plugins.get("portal") is None
    assert host.plugins == {}
    assert folder.is_dir()
    assert [row.state for row in registry.discover()] == ["pending"]


def test_one_bad_manifest_does_not_stop_the_others(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    """AC4: the error names the file and the field."""
    registry = a_registry(host, connection, tmp_path)
    a_plugin(tmp_path / "shipped", "apps")
    broken = tmp_path / "shipped" / "broken"
    broken.mkdir()
    (broken / "plugin.toml").write_text('id = "broken"\n', encoding="utf-8")

    listed = {row.id: row for row in registry.discover()}

    assert listed["apps"].state == "loaded"
    assert listed["broken"].state == "error"
    assert "plugin.toml" in (listed["broken"].problem or "")
    assert "no tools" in (listed["broken"].problem or "")


def test_the_checksum_covers_every_file_in_the_folder(tmp_path: Path) -> None:
    """A checksum over the manifest alone would miss the code (§4.4)."""
    folder = a_plugin(tmp_path)
    registry_checksum = PluginRegistry.folder_checksum(folder)

    (folder / "extra.py").write_text("x = 1\n", encoding="utf-8")

    assert PluginRegistry.folder_checksum(folder) != registry_checksum
    assert len(registry_checksum) == len(hashlib.sha256(b"").hexdigest())


def test_what_the_approval_screen_is_shown(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    """The list carries the words, so the shell cannot show scope strings."""
    registry = a_registry(host, connection, tmp_path)
    a_plugin(tmp_path / "user", permissions='["apps.launch", "clipboard.write"]')

    listed = registry.discover()

    assert listed[0].name == "College portal"
    assert listed[0].tools == 1
    assert listed[0].permissions == ["apps.launch", "clipboard.write"]
    assert listed[0].words == [in_plain_words("apps.launch"), in_plain_words("clipboard.write")]


def test_a_first_run_loads_every_shipped_plugin_and_no_user_one(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    """A first run has no user plugins, which is not a reason to load none.

    The real shipped folder, because that is the thing that broke once: the
    user's plugin folder is created on every start, and a loader that stopped
    at the first folder that existed found an empty directory and loaded
    nothing at all (T2.34).
    """
    registry = PluginRegistry(
        host,
        connection,
        shipped=Path(__file__).resolve().parents[2] / "plugins",
        user=tmp_path / "never-created",
    )

    listed = registry.discover()

    assert {row.id for row in listed} >= {"apps", "dictation", "system", "web"}
    assert {row.state for row in listed} == {"loaded"}
    assert {row.source for row in listed} == {"builtin"}
    assert host.rules, "the shipped phrases reach the router"


# --- What a tool may say about its own risk (T2.66) -------------------------


@pytest.mark.parametrize(
    ("scope", "least"),
    [("system.power", 3), ("keyboard.type", 2), ("clipboard.read", 2), ("screen.capture", 2)],
)
def test_a_users_plugin_cannot_call_a_dangerous_scope_harmless(
    scope: str, least: int, host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    """The tier is the author's word, and the scope is what the tool can do."""
    registry = a_registry(host, connection, tmp_path)
    folder = a_plugin(tmp_path / "user", permissions=f'["{scope}"]')

    [row] = registry.discover()
    assert row.state == "error"
    assert "do_something" in str(row.problem)
    assert f"T{least}" in str(row.problem)

    toml = folder / "plugin.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8").replace("risk_tier = 0", f"risk_tier = {least}"),
        encoding="utf-8",
    )
    [row] = registry.discover()
    assert row.state == "pending", "at the minimum it is a plugin like any other"


def test_every_minimum_is_for_a_scope_that_exists() -> None:
    assert set(MINIMUM_TIERS) <= set(SCOPES) | {"fs.write"}


def test_a_shipped_plugin_keeps_the_tier_its_spec_gives_it(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    """`lock_screen` holds `system.power` and is T1 in F7. The shipped set is
    reviewed here; the minimum is for a manifest nobody but its author read."""
    shipped = Path(__file__).resolve().parents[2] / "plugins"
    registry = PluginRegistry(host, connection, shipped=shipped, user=tmp_path / "user")

    states = {row.id: row.state for row in registry.discover()}

    assert states["system"] == "loaded"


# --- What an update does to a shipped plugin (T2.57) -------------------------


def an_updated_registry(
    host: PluginHost, connection: Connection, tmp_path: Path, *, came_with: Path | None
) -> PluginRegistry:
    """The registry of a build that knows the digest of each plugin made with it."""
    digests = (
        {} if came_with is None else {came_with.name: PluginRegistry.folder_checksum(came_with)}
    )
    return PluginRegistry(
        host,
        connection,
        shipped=tmp_path / "shipped",
        user=tmp_path / "user",
        built_with=digests,
    )


def test_a_shipped_plugin_an_update_changed_still_runs(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    """Asking for Scout's own plugins again on every update teaches clicking."""
    folder = a_plugin(tmp_path / "shipped", "apps")
    a_registry(host, connection, tmp_path).discover()

    (folder / "tools.py").write_text(TOOLS + "\n# the next version\n", encoding="utf-8")
    listed = an_updated_registry(host, connection, tmp_path, came_with=folder).discover()

    assert [row.state for row in listed] == ["loaded"]
    row = Store(connection).plugins.get("apps")
    assert row is not None
    assert row.sha256 == PluginRegistry.folder_checksum(folder), "and the new one is on record"


def test_a_shipped_plugin_nobody_built_waits_for_the_user(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    folder = a_plugin(tmp_path / "shipped", "apps")
    a_registry(host, connection, tmp_path).discover()
    updated = an_updated_registry(host, connection, tmp_path, came_with=folder)

    (folder / "tools.py").write_text(TOOLS + "\n# not in the build\n", encoding="utf-8")

    assert [row.state for row in updated.discover()] == ["pending"]
    assert host.plugins == {}


def test_an_update_that_wants_more_asks(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    a_plugin(tmp_path / "shipped", "apps")
    a_registry(host, connection, tmp_path).discover()

    folder = a_plugin(
        tmp_path / "shipped", "apps", permissions='["apps.launch", "clipboard.write"]'
    )
    listed = an_updated_registry(host, connection, tmp_path, came_with=folder).discover()

    assert [row.state for row in listed] == ["pending"]
    assert "new permission" in (listed[0].problem or "")
    assert host.plugins == {}


def test_an_update_leaves_off_what_the_user_turned_off(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    folder = a_plugin(tmp_path / "shipped", "apps")
    before = a_registry(host, connection, tmp_path)
    before.discover()
    before.set_enabled("apps", enabled=False)

    (folder / "tools.py").write_text(TOOLS + "\n# the next version\n", encoding="utf-8")
    listed = an_updated_registry(host, connection, tmp_path, came_with=folder).discover()

    assert [row.state for row in listed] == ["disabled"]


def test_an_update_approves_nothing_of_the_users(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    """Even a folder with the same bytes as one that shipped."""
    folder = a_plugin(tmp_path / "user", "apps")
    (tmp_path / "shipped").mkdir()

    listed = an_updated_registry(host, connection, tmp_path, came_with=folder).discover()

    assert [row.state for row in listed] == ["pending"]


# --- Plugins Scout has been told to keep off (T3.19) --------------------------


def test_a_blocked_plugin_does_not_load_and_says_why(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    registry = a_registry(host, connection, tmp_path)
    a_plugin(tmp_path / "shipped", "apps")
    a_plugin(tmp_path / "shipped", "web")
    registry.discover()

    registry.block({"apps": None})

    assert [(row.id, row.state) for row in registry.listed] == [
        ("apps", "disabled"),
        ("web", "loaded"),
    ]
    assert "known problem" in (registry.listed[0].problem or "")
    assert set(host.plugins) == {"web"}


def test_a_blocked_plugin_cannot_be_turned_on_and_comes_back_by_itself(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    registry = a_registry(host, connection, tmp_path)
    a_plugin(tmp_path / "shipped", "apps")
    registry.block({"apps": None})
    registry.discover()

    registry.set_enabled("apps", enabled=True)
    assert host.plugins == {}

    registry.block({})
    assert set(host.plugins) == {"apps"}


def test_only_the_broken_version_is_blocked(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    registry = a_registry(host, connection, tmp_path)
    a_plugin(tmp_path / "shipped", "apps")
    registry.block({"apps": ("0.9.0",)})

    assert [row.state for row in registry.discover()] == ["loaded"]

    registry.block({"apps": ("0.9.0", "1.0.0")})
    assert host.plugins == {}


def test_unblocking_leaves_off_what_the_user_turned_off(
    host: PluginHost, connection: Connection, tmp_path: Path
) -> None:
    registry = a_registry(host, connection, tmp_path)
    a_plugin(tmp_path / "shipped", "apps")
    registry.discover()
    registry.set_enabled("apps", enabled=False)

    registry.block({"apps": None})
    registry.block({})

    assert host.plugins == {}
