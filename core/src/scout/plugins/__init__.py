"""The plugin host: loads plugins and is the only path to their tools.

`02-architecture.md` §2 — "Only Plugins touch the PC, and only after the Guard."
"""

from __future__ import annotations

from scout.plugins.host import LoadedPlugin, PluginHost, PluginLoadError
from scout.plugins.manifest import (
    MANIFEST_NAME,
    Manifest,
    ManifestError,
    ToolDeclaration,
    read_manifest,
)
from scout.plugins.registry import PluginRegistry, PluginState

__all__ = [
    "MANIFEST_NAME",
    "LoadedPlugin",
    "Manifest",
    "ManifestError",
    "PluginHost",
    "PluginLoadError",
    "PluginRegistry",
    "PluginState",
    "ToolDeclaration",
    "read_manifest",
]
