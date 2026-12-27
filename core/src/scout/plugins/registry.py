"""Which plugins are installed, and which of them may run (T2.4, T2.6).

`F10-plugin-system.md` §4 is a lifecycle: discover the folder, validate the
manifest, show the permissions, take the user's approval, load it. The host
(`host.py`) does the loading; this module is everything around it -- the state
each folder is in, the row that records an approval, and the checksum that
notices a plugin which edited itself afterwards.

The rule that shapes the whole module is §6: **no tool may install, approve,
enable or remove a plugin.** So nothing here is reachable from a tool or from
the brain. It is driven by the settings screen, over IPC, and by start-up.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, Literal

from scout.log import get_logger
from scout.plugins.host import PluginHost, PluginLoadError
from scout.plugins.manifest import (
    MANIFEST_NAME,
    Manifest,
    ManifestError,
    ToolDeclaration,
    read_manifest,
    tier_problems,
)
from scout.plugins.wording import in_plain_words
from scout.store import Connection
from scout.store.models import Plugin
from scout.store.repositories import Store

__all__ = ["PluginRegistry", "PluginState", "State"]

log = get_logger(__name__)

State = Literal["loaded", "pending", "disabled", "error"]

COMPILED: Final = frozenset({".pyc", ".pyo"})

MOST_NAMED: Final = 3
"""How many changed files a message names before it counts the rest."""


@dataclass(frozen=True, slots=True)
class PluginState:
    """One plugin as the settings screen sees it (§5, `plugins.listed`)."""

    id: str
    name: str
    version: str
    source: Literal["builtin", "local", "registry"]
    state: State
    permissions: list[str]
    words: list[str]
    """`permissions`, in the words of the approval screen (T2.3)."""
    tools: int
    declared: tuple[ToolDeclaration, ...] = ()
    """What the tools are, for the approval screen (`plugin.permission.requested`)."""
    problem: str | None = None
    """Why it is not loaded, in words meant for the user."""


class PluginRegistry:
    """Discovery, approval and the `plugins` table.

    Args:
        host: The loader. Loading and unloading happen through it, so the
            Guard's grants and the host's tools can never disagree.
        connection: The open store. The approval lives in the encrypted
            database; the code stays in its folder (§7).
        shipped: The folder of plugins Scout ships with. Approved at install --
            the user approved Scout, and a first run asking for six approvals
            teaches people to click through them (§12).
        user: `%LOCALAPPDATA%\\Scout\\plugins`. Pending until approved (T2.6).
        changed: Called after anything here changes which tools are loaded, so
            the router can be rebuilt. A newly approved plugin whose phrases
            never reach the router is a plugin that looks broken.
        built_with: The digest of each plugin this build was made with. An update
            changes them, and one that matches is Scout's own next version rather
            than something that edited itself (T2.57). Empty in a checkout.
    """

    def __init__(
        self,
        host: PluginHost,
        connection: Connection,
        *,
        shipped: Path,
        user: Path,
        changed: Callable[[], None] | None = None,
        built_with: Mapping[str, str] | None = None,
    ) -> None:
        self._host = host
        self._built_with = dict(built_with or {})
        self._blocked: dict[str, tuple[str, ...] | None] = {}
        self._store = Store(connection)
        self._roots: tuple[tuple[Path, Literal["builtin", "local"]], ...] = (
            (shipped, "builtin"),
            (user, "local"),
        )
        if shipped.resolve() == user.resolve():
            # Being shipped is what approves a plugin, so a folder the user can
            # add to must never count as one. Read as the user's, everything in
            # it waits to be approved, which is the safe way to be wrong.
            log.error("plugins.shipped_folder_is_the_users")
            self._roots = ((user, "local"),)
        self._changed = changed
        self._listed: list[PluginState] = []
        self._folders: dict[str, tuple[Path, Literal["builtin", "local"]]] = {}

    # --- Reading -----------------------------------------------------------

    @staticmethod
    def folder_checksum(folder: Path, *, without: frozenset[str] = frozenset()) -> str:
        """One SHA-256 over every file in the folder, but for the folders in `without`.

        Over the contents *and* the paths: a plugin that moves its code to a
        file with another name has changed, even if every byte is still there.
        """
        digest = hashlib.sha256()
        for name, file_digest in sorted(PluginRegistry.file_checksums(folder).items()):
            if without.intersection(name.split("/")[:-1]):
                continue
            digest.update(name.encode("utf-8"))
            digest.update(file_digest.encode("ascii"))
        return digest.hexdigest()

    @staticmethod
    def file_checksums(folder: Path) -> dict[str, str]:
        """Every file under the folder, by path relative to it, and its digest.

        Compiled code is left out, and that is safe only because it cannot
        run: the host compiles `tools.py` from its source, and a folder of the
        user's that holds any is refused before this is asked. What is left is
        a developer's own cache beside a shipped plugin.
        """
        found: dict[str, str] = {}
        for path in sorted(folder.rglob("*")):
            if path.is_file() and not _is_compiled(path.relative_to(folder)):
                found[path.relative_to(folder).as_posix()] = hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
        return found

    def checksum(self, folder: Path) -> str:
        """The folder's checksum, as it would be recorded."""
        return self.folder_checksum(folder)

    @property
    def listed(self) -> list[PluginState]:
        """The last discovery, for anyone who needs the list without rescanning."""
        return list(self._listed)

    def discover(self) -> list[PluginState]:
        """Look at every plugin folder and decide what each one may do.

        One broken plugin never stops the others (§4.6, AC4): every folder is
        read on its own and a bad one becomes an `error` row in the list.
        """
        rows = {row.id: row for row in self._store.plugins.all()}
        found: list[PluginState] = []
        self._folders = {}
        for root, source in self._roots:
            if not root.is_dir():
                continue
            for folder in sorted(path for path in root.iterdir() if path.is_dir()):
                if folder.name in self._folders:
                    # Shipped plugins are read first, so this is a user folder
                    # claiming a built-in's id. Refused rather than merged: the
                    # approval, the Guard's grants and the audit log are all
                    # keyed by id (F10 §12's open question, answered here).
                    found.append(
                        _unreadable(
                            folder,
                            source,
                            f"{folder.name} is already the id of an installed plugin",
                        )
                    )
                    continue
                self._folders[folder.name] = (folder, source)
                found.append(self._state_of(folder, source, rows.get(folder.name)))
        self._listed = found
        log.info(
            "plugins.discovered",
            loaded=sum(row.state == "loaded" for row in found),
            pending=sum(row.state == "pending" for row in found),
            disabled=sum(row.state == "disabled" for row in found),
            errors=sum(row.state == "error" for row in found),
        )
        return found

    # --- Changing ------------------------------------------------------------

    def block(self, blocked: Mapping[str, tuple[str, ...] | None]) -> bool:
        """Keep these plugins off, and let go of any that are no longer named (T3.19).

        Args:
            blocked: Which versions of each, or None for every one. What the user
                approved or turned off is not touched, so a plugin that is let go
                is as they left it.

        Returns:
            Whether anything changed.
        """
        was, self._blocked = self._blocked, dict(blocked)
        changed = [
            plugin_id
            for plugin_id in was.keys() | self._blocked.keys()
            if plugin_id in self._folders
            and was.get(plugin_id, ()) != self._blocked.get(plugin_id, ())
        ]
        for plugin_id in changed:
            self._reload(plugin_id)
        return bool(changed)

    def approve(self, plugin_id: str, permissions: list[str]) -> PluginState | None:
        """Record the user's approval and load the plugin (§4.3, AC2).

        Args:
            plugin_id: Which plugin.
            permissions: The exact set the approval screen showed. Checked
                against the manifest rather than trusted: if the two disagree,
                the manifest changed between the screen and the click, and the
                user would be approving something they never read.

        Raises:
            ValueError: The permissions are not the ones this plugin asks for.
        """
        known = self._folders.get(plugin_id)
        if known is None:
            return None
        folder, source = known
        try:
            manifest = _readable(folder, source)
        except ManifestError as error:
            return _unreadable(folder, source, str(error))

        if sorted(set(permissions)) != sorted(set(manifest.permissions)):
            raise ValueError(
                f"those are not the permissions {plugin_id} asks for: "
                f"it declares {list(manifest.permissions)}"
            )

        self._record(manifest, source, granted=sorted(set(permissions)), enabled=True)
        log.info("plugins.approved", plugin=plugin_id, permissions=len(permissions))
        return self._reload(plugin_id)

    def set_enabled(self, plugin_id: str, *, enabled: bool) -> PluginState | None:
        """Turn one off without forgetting the approval, or back on (§4.5, AC5)."""
        if self._store.plugins.get(plugin_id) is None:
            return None
        self._store.plugins.update(plugin_id, enabled=enabled)
        log.info("plugins.enabled" if enabled else "plugins.disabled", plugin=plugin_id)
        return self._reload(plugin_id)

    def remove(self, plugin_id: str) -> PluginState | None:
        """Forget the approval and the checksum. The folder is the user's (§4.5)."""
        self._store.plugins.delete(plugin_id)
        self._unload(plugin_id)
        log.info("plugins.removed", plugin=plugin_id)
        return self._reload(plugin_id)

    # --- Internals -----------------------------------------------------------

    def _state_of(
        self,
        folder: Path,
        source: Literal["builtin", "local"],
        row: Plugin | None,
    ) -> PluginState:
        try:
            manifest = _readable(folder, source)
        except ManifestError as error:
            self._unload(folder.name)
            return _unreadable(folder, source, str(error))

        files = self.file_checksums(folder)
        digest = self.folder_checksum(folder)

        if row is not None and row.source == "builtin" and source == "local":
            # That row was written at install, for a plugin Scout shipped. The
            # user never saw a screen for it, so it approves nothing here.
            row = None

        if row is None:
            if source == "builtin":
                self._record(
                    manifest, source, granted=list(manifest.permissions), enabled=True, files=files
                )
                return self._loaded(manifest, source, frozenset(manifest.permissions), files)
            self._unload(manifest.id)
            return _state(manifest, source, "pending", list(manifest.permissions))

        row, problem = self._after_an_update(manifest, source, row, files, digest)
        if row.sha256 != digest:
            self._unload(manifest.id)
            return _state(
                manifest,
                source,
                "pending",
                list(manifest.permissions),
                problem=problem or _what_changed(row.files_json, files),
            )

        if not row.enabled:
            self._unload(manifest.id)
            return _state(
                manifest,
                source,
                "disabled",
                row.granted_permissions_json,
                problem="You turned this plugin off.",
            )

        return self._loaded(manifest, source, frozenset(row.granted_permissions_json), files)

    def _after_an_update(
        self,
        manifest: Manifest,
        source: Literal["builtin", "local"],
        row: Plugin,
        files: dict[str, str],
        digest: str,
    ) -> tuple[Plugin, str | None]:
        """Carry the approval of a shipped plugin over to its next version (T2.57).

        Only to the one this build was made with, and only when it asks for nothing
        the user has not already given it.

        Returns:
            The row to go by, and why the approval was not carried over, if the
            reason is one to tell the user.
        """
        if row.sha256 == digest or source != "builtin":
            return row, None
        if self._built_with.get(manifest.id) != digest:
            return row, None
        wanted = set(manifest.permissions)
        if not wanted <= set(row.granted_permissions_json):
            return row, "The new version of this plugin asks for a new permission."
        self._record(manifest, source, granted=sorted(wanted), enabled=row.enabled, files=files)
        log.info("plugins.updated", plugin=manifest.id, version=manifest.version)
        return self._store.plugins.get(manifest.id) or row, None

    def _loaded(
        self,
        manifest: Manifest,
        source: Literal["builtin", "local"],
        granted: frozenset[str],
        files: dict[str, str],
    ) -> PluginState:
        folder = manifest.folder
        versions = self._blocked.get(manifest.id, ())
        if versions is None or manifest.version in versions:
            self._unload(manifest.id)
            log.warning("plugins.blocked", plugin=manifest.id, version=manifest.version)
            return _state(
                manifest,
                source,
                "disabled",
                sorted(granted),
                problem="This plugin has a known problem, so Scout is keeping it off for now.",
            )
        try:
            self._host.load(folder, approved=True, granted=granted, checksums=files)
        except PluginLoadError as error:
            self._unload(folder.name)
            return _unreadable(folder, source, str(error))
        self._announce()
        return _state(manifest, source, "loaded", sorted(granted))

    def _reload(self, plugin_id: str) -> PluginState | None:
        """Work the state out again, for one plugin, after something changed."""
        known = self._folders.get(plugin_id)
        if known is None:
            return None
        folder, source = known
        state = self._state_of(folder, source, self._store.plugins.get(plugin_id))
        self._listed = [state if row.id == plugin_id else row for row in self._listed]
        self._announce()
        return state

    def _unload(self, plugin_id: str) -> None:
        self._host.unload(plugin_id)

    def _record(
        self,
        manifest: Manifest,
        source: Literal["builtin", "local"],
        *,
        granted: list[str],
        enabled: bool,
        files: dict[str, str] | None = None,
    ) -> None:
        """Write the approval row: manifest, granted subset, checksum (T2.4)."""
        folder = manifest.folder
        checksums = self.file_checksums(folder) if files is None else files
        self._store.plugins.put(
            Plugin(
                id=manifest.id,
                name=manifest.name,
                version=manifest.version,
                source=source,
                manifest_json=_manifest_json(manifest),
                granted_permissions_json=granted,
                enabled=enabled,
                sha256=self.folder_checksum(folder),
                files_json=checksums,
                installed_at=datetime.now(UTC),
            )
        )

    def _announce(self) -> None:
        if self._changed is not None:
            self._changed()


def _manifest_json(manifest: Manifest) -> dict[str, object]:
    """What is kept of the manifest: enough to show the screen without the folder."""
    return {
        "id": manifest.id,
        "name": manifest.name,
        "version": manifest.version,
        "description": manifest.description,
        "permissions": list(manifest.permissions),
        "tools": [
            {"name": tool.name, "description": tool.description, "risk_tier": int(tool.tier)}
            for tool in manifest.tools
        ],
    }


def _state(
    manifest: Manifest,
    source: Literal["builtin", "local"],
    state: State,
    permissions: list[str],
    *,
    problem: str | None = None,
) -> PluginState:
    return PluginState(
        id=manifest.id,
        name=manifest.name,
        version=manifest.version,
        source=source,
        state=state,
        permissions=list(permissions),
        words=[in_plain_words(scope) for scope in permissions],
        tools=len(manifest.tools),
        declared=manifest.tools,
        problem=problem,
    )


def _unreadable(folder: Path, source: Literal["builtin", "local"], problem: str) -> PluginState:
    """A folder whose manifest will not load: listed, named, and not running."""
    return PluginState(
        id=folder.name,
        name=folder.name,
        version="",
        source=source,
        state="error",
        permissions=[],
        words=[],
        tools=0,
        problem=problem,
    )


def _is_compiled(path: Path) -> bool:
    """Whether Python might run this file in place of the source beside it.

    Any case, because the file system Scout runs on does not tell them apart.
    """
    return path.suffix.casefold() in COMPILED or any(
        part.casefold() == "__pycache__" for part in path.parts
    )


def _readable(folder: Path, source: Literal["builtin", "local"]) -> Manifest:
    """The manifest of a folder a person could check before approving it.

    Approving a plugin is approving what can be read in it, and nobody can read
    this (F10 §4.4). A shipped plugin is not asked: a cache beside one is left
    by a developer's tools, and the host never looks at it.

    Raises:
        ManifestError: The manifest is wrong, the folder holds compiled code, or
            a tool claims less risk than the plugin's permissions carry.
    """
    if source == "local":
        for path in sorted(folder.rglob("*")):
            name = path.relative_to(folder)
            if _is_compiled(name):
                raise ManifestError(
                    f"It contains compiled Python ({name.as_posix()}), which nobody can check. "
                    "Delete that and scan again."
                )
    manifest = read_manifest(folder)
    if source == "local" and (problems := tier_problems(manifest)):
        raise ManifestError("; ".join(problems))
    return manifest


def _what_changed(before: dict[str, str], now: dict[str, str]) -> str:
    """Which files are not what they were at approval (§4.4, AC3)."""
    edited = sorted(name for name, digest in now.items() if before.get(name) not in (None, digest))
    added = sorted(set(now) - set(before))
    gone = sorted(set(before) - set(now))
    parts = [
        *(f"{name} changed" for name in edited[:MOST_NAMED]),
        *(f"{name} was added" for name in added[:MOST_NAMED]),
        *(f"{name} is gone" for name in gone[:MOST_NAMED]),
    ]
    if not parts:
        return f"{MANIFEST_NAME} or the code changed after you approved this plugin."
    rest = max(len(edited) - MOST_NAMED, 0) + max(len(added) - MOST_NAMED, 0)
    more = f", and {rest} more" if rest else ""
    return f"Since you approved this plugin: {', '.join(parts)}{more}."
