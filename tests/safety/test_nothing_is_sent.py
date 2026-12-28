"""Scout cannot send a message, and that is checked rather than intended.

`F13-drafts.md` §6: "**No tool may send a message, in any plugin, at any
tier.** Sending is the one thing a mistaken draft cannot be taken back from."
§2 says the same in the strongest terms a spec has: no mail account, no SMTP,
no API token, "no 'send it for me' tool at any tier".

A rule like that is kept by nothing at all unless something reads the manifests
and says so. This is that something: it walks every shipped plugin, including
ones written after this file, and fails on the first tool that offers to send.

The check is the tool's *name* and what the model is told about it, because
those are what a model picks a tool by. A tool that sent a message under an
innocent name would pass here and would be caught in review -- which is the
honest limit of a test like this, and the reason the drafts plugin's
permissions are asserted too: a plugin with no network and no mail client
cannot send whatever it is called.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

import pytest

from scout.brain.prompt import tools_for
from scout.ipc.messages import DraftReadyPayload
from scout.pipeline import SHOWN_IN_FULL
from scout.plugins.manifest import Manifest, read_manifest
from scout.store.records import MASK, mask_arguments

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"

SENDING = ("send", "mail", "smtp", "post_", "publish", "submit")
"""Verbs that promise delivery. `reply` is not here: "write a reply thanking
them" is a draft, and F13 §11 expects it to reach `write_draft`."""

A_FORM: Final = "browser.submit_form"
"""The one exception, and only this far (F13 §6, F20 §12): a form on a web page,
sent after the user has seen every field's final value and clicked to allow it.
`test_the_browser_stays_in_bounds.py` holds it to that."""

FOLDERS = sorted(folder for folder in PLUGINS.iterdir() if (folder / "plugin.toml").is_file())


def _manifests() -> list[Manifest]:
    return [read_manifest(folder) for folder in FOLDERS]


def test_there_are_plugins_to_check() -> None:
    """A test that walks an empty list passes and proves nothing."""
    assert len(FOLDERS) >= 7


@pytest.mark.parametrize("folder", FOLDERS, ids=lambda folder: folder.name)
def test_no_plugin_offers_to_send_anything(folder: Path) -> None:
    """AC5: given any loaded model, when it tries to send a message, then no
    such tool exists in any plugin."""
    manifest = read_manifest(folder)

    for tool in manifest.tools:
        if f"{manifest.id}.{tool.name}" == A_FORM:
            assert tool.tier >= 2
            continue
        assert not any(verb in tool.name.lower() for verb in SENDING), (
            f"{manifest.id}.{tool.name} reads as a tool that sends something; "
            "F13 §6 forbids one in any plugin, at any tier"
        )


def test_the_model_is_never_offered_a_way_to_send() -> None:
    """The same rule from the model's side: the schemas it is handed."""
    offered = [schema.name for schema in tools_for(_manifests())]

    assert offered, "the model is offered no tools at all, so this proves nothing"
    for name in offered:
        if name == A_FORM:
            continue
        assert not any(verb in name.lower() for verb in SENDING), name


def test_the_drafts_plugin_cannot_reach_anything_that_sends() -> None:
    """Permissions, not naming: `clipboard.write` and `keyboard.type` put text
    on this machine. Neither opens a socket, and the plugin asks for nothing
    else -- so a draft cannot leave the laptop however the tool is called."""
    manifest = read_manifest(PLUGINS / "drafts")

    assert sorted(manifest.permissions) == ["clipboard.write", "keyboard.type"]


# What the panel is shown, and what is written down (T2.37, T2.38)


def test_every_sensitive_parameter_is_masked_wherever_it_is_written() -> None:
    """ADR 0009's rule, in the one function both writers call.

    The audit row and the confirmation panel are the two places a tool's
    arguments go, and until T2.37 only the row was masked -- the panel was
    handed the call's own arguments, so a dictated passage or a draft was read
    by whoever was in front of the screen. Both now go through
    `mask_arguments`, which is asserted here against the manifests as shipped
    rather than against a sample.
    """
    sensitive = [
        (manifest.id, tool.name, name)
        for manifest in _manifests()
        for tool in manifest.tools
        for name, declared in tool.params.items()
        if isinstance(declared, dict) and declared.get("sensitive")
    ]

    assert sensitive, "no parameter is marked sensitive, so this proves nothing"
    for plugin, tool, name in sensitive:
        masked = mask_arguments({name: "hunter2"}, _params(plugin, tool))
        assert masked[name] == MASK, f"{plugin}.{tool}.{name} is marked sensitive and is not masked"
        assert "hunter2" not in str(masked)


def test_the_draft_the_panel_is_shown_is_not_a_second_copy_to_keep() -> None:
    """F13 §7 and §6 at once. `draft.ready` is the one message that carries a
    draft, it names the confirmation it belongs to so the panel can drop it,
    and the payload has nowhere to put anything else -- no command id, no
    session, nothing the shell could file it under."""
    fields = set(DraftReadyPayload.model_fields)

    assert fields == {"confirmation_id", "text", "destination"}


def test_only_what_is_about_to_be_written_is_shown_in_full() -> None:
    """The exception to T2.37 is two tools wide, and the table that says so is
    the thing to check: anything else added to it would be a sensitive argument
    shown to the room. A draft (F13 §6), and what will be typed into a web page
    (F20 §7): a yes to text nobody can read is no yes."""
    assert set(SHOWN_IN_FULL) == {("drafts", "write_draft"), ("browser", "fill")}


def _params(plugin: str, tool: str) -> dict[str, object]:
    manifest = read_manifest(PLUGINS / plugin)
    declared = manifest.tool(tool)
    assert declared is not None
    return dict(declared.params)
