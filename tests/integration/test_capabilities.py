"""What the Windows capabilities can be checked for on this machine (T1.21-24).

The honest scope of this file. Launching an application, setting the volume and
typing into a window all change the machine the test runs on, so none of them
is called here: a test that opened Chrome on a developer's desktop, or muted
their laptop mid-call, would be a test people turn off.

What **is** checked is everything up to the side effect — the Start-menu index
finding real shortcuts, the alias table resolving to names that exist, the
refusals — plus that each capability satisfies the Protocol the SDK declares,
which is what a plugin is typed against. The side effects themselves are the
Phase 1 gate's daily use (T1.30).
"""

from __future__ import annotations

import os
import sys
from _ctypes import COMError
from pathlib import Path

import comtypes
import pytest
from pycaw.pycaw import AudioUtilities

from scout.capabilities import system
from scout.capabilities.apps import (
    ALIASES,
    AppEntry,
    AppIndex,
    WindowsApps,
    _shortcut_apps,
)
from scout.capabilities.keyboard import MAX_TEXT, WindowsKeyboard
from scout.capabilities.system import (
    MEDIA_KEYS,
    CapabilityError,
    WindowsAudio,
    WindowsDisplay,
    WindowsMedia,
    WindowsPower,
    clamp,
)
from scout.capabilities.web import SEARCH_URLS, UnsafeUrlError, WindowsBrowser, search_url
from scout.sdk import Apps, Audio, Browser, Display, Keyboard, Media, Power

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows capabilities")


def test_each_capability_satisfies_the_protocol_a_plugin_is_typed_against() -> None:
    """The runtime check behind `ctx.audio`: a capability that drifted from its
    Protocol would fail at the first call, in a plugin, in front of a user."""
    assert isinstance(WindowsApps(), Apps)
    assert isinstance(WindowsBrowser(), Browser)
    assert isinstance(WindowsAudio(), Audio)
    assert isinstance(WindowsDisplay(), Display)
    assert isinstance(WindowsMedia(), Media)
    assert isinstance(WindowsPower(), Power)
    assert isinstance(WindowsKeyboard(), Keyboard)


# The Start-menu index, against this machine's own Start menu


def test_the_index_finds_applications() -> None:
    index = AppIndex.scan()

    assert index.entries, "no applications found; the index would never match anything"


@pytest.mark.parametrize("spoken", ["notepad", "calculator", "settings"])
def test_an_application_every_windows_machine_has_is_found(spoken: str) -> None:
    """These three ship with Windows 11 as **packaged** applications, with no
    shortcut file anywhere. A `.lnk`-only index found none of them, which is
    why the index reads the shell's Applications folder instead."""
    found = WindowsApps().resolve(spoken)

    assert found is not None, f"{spoken} was not found; a user would be told it is not installed"
    assert (
        spoken.replace("calc", "calc") in found.name.casefold() or spoken in found.name.casefold()
    )


def test_a_packaged_application_is_recognised_as_packaged() -> None:
    """It needs Explorer to launch it rather than a path, so the distinction
    has to survive into the entry."""
    found = WindowsApps().resolve("notepad")

    assert found is not None
    assert found.packaged, f"{found.identifier} was read as a path"


def test_a_name_no_machine_has_is_not_resolved_to_something_else() -> None:
    """F6 §4.2, and the failure this is written to prevent: a user who says
    "open teams" and gets Visual Studio has been given something else."""
    assert WindowsApps().resolve("zzzqqq not a real application") is None


def test_the_index_holds_only_things_that_can_be_launched() -> None:
    """The shell's list is not all applications.

    Measured here: 13 of 202 entries are documentation links —
    "PostgreSQL documentation" is a `file://` address, "Git FAQs" an `https://`
    one. They are filtered out when the index is built, which matters beyond
    tidiness: an `open_app` that launched a `file://` entry would open a
    `file:` URL through the one capability with no scheme rule, around the one
    that has it (`04-security-privacy.md` §4).
    """
    index = AppIndex.scan()

    unsafe = [entry.name for entry in index.entries.values() if not entry.launchable]

    assert not unsafe, f"not applications, and not filtered out: {unsafe[:5]}"


def test_a_documentation_link_is_not_reachable_as_an_application() -> None:
    """The same rule from the other side: asking for one of those by name
    finds nothing rather than opening a browser at a `file://` address."""
    index = AppIndex.of(
        [
            AppEntry("Notepad", "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App", packaged=True),
            AppEntry("PostgreSQL documentation", "file://C:/pg/doc/index.html"),
        ]
    )

    found = index.find("postgresql documentation")

    assert found is not None, "this index was built by hand, so the entry is there"
    assert not found.launchable, "and the capability refuses it rather than opening it"


def test_every_alias_points_at_a_plausible_name() -> None:
    """The alias table maps what people say to what shortcuts are called. An
    alias pointing at nothing is dead weight; one pointing at the wrong thing
    opens the wrong program."""
    for spoken, listed in ALIASES.items():
        assert listed.strip(), f"{spoken} maps to nothing"
        assert listed[0].isupper() or listed[0].isdigit(), (
            f"{spoken} maps to {listed!r}, which is not how a shortcut is named"
        )


def test_the_shortcut_fallback_prefers_the_user_s_own(tmp_path: Path) -> None:
    """Per-user before machine-wide, which is what the user's own Start menu
    does with a name that exists in both. Only reached on a machine whose
    shell folder cannot be read."""
    mine = tmp_path / "mine"
    everyone = tmp_path / "everyone"
    mine.mkdir()
    everyone.mkdir()
    (mine / "Thing.lnk").write_bytes(b"")
    (everyone / "Thing.lnk").write_bytes(b"")

    entries = _shortcut_apps((mine, everyone))

    assert Path(entries["thing"].identifier).parent == mine


# URLs


def test_a_search_url_encodes_the_query() -> None:
    url = search_url("web", "c++ & rust")

    assert "c%2B%2B" in url
    assert " " not in url


def test_every_search_url_is_https() -> None:
    for kind, template in SEARCH_URLS.items():
        assert template.startswith("https://"), f"{kind} is not https"


def test_a_search_needs_something_to_search_for() -> None:
    with pytest.raises(UnsafeUrlError, match="needs something"):
        search_url("web", "   ")


def test_an_unknown_search_kind_is_refused() -> None:
    with pytest.raises(UnsafeUrlError, match="no search URL"):
        search_url("bing", "anything")


# Bounds the capabilities keep


@pytest.mark.parametrize(
    ("value", "expected"), [(-50, 0), (0, 0), (30, 30), (100, 100), (500, 100)]
)
def test_clamping(value: int, expected: int) -> None:
    """F7 §4.5: out of range means "as far as it goes"."""
    assert clamp(value) == expected


def test_the_media_keys_are_the_four_the_spec_names() -> None:
    assert set(MEDIA_KEYS) == {"play_pause", "next", "previous", "stop"}


async def test_an_unknown_media_key_is_refused() -> None:
    with pytest.raises(CapabilityError, match="not a media key"):
        await WindowsMedia().press("eject")


async def test_typing_nothing_does_nothing() -> None:
    """No SendInput call at all, so this is safe to run anywhere."""
    await WindowsKeyboard().type_text("")


async def test_a_passage_longer_than_dictation_allows_is_refused() -> None:
    """Checked before any key is sent, so this never types into a window."""
    with pytest.raises(ValueError, match="more than one passage"):
        await WindowsKeyboard().type_text("x" * (MAX_TEXT + 1))


def test_the_start_menu_folders_exist_on_this_machine() -> None:
    """If neither folder exists the index silently finds nothing, which would
    look like "no applications installed" rather than a bad path."""
    folders = [
        Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs",
        Path(os.environ["PROGRAMDATA"]) / "Microsoft/Windows/Start Menu/Programs",
    ]

    assert any(folder.is_dir() for folder in folders)


# COM on the thread the work runs on (T2.34)


def test_com_is_initialised_and_released_around_the_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """COM is per-thread, and `asyncio.to_thread` uses a fresh worker.

    Without this the audio API and WMI fail with "CoInitialize has not been
    called" on a real machine, which no fake device can show.
    """
    calls: list[str] = []
    monkeypatch.setattr(comtypes, "CoInitialize", lambda: calls.append("in"))
    monkeypatch.setattr(comtypes, "CoUninitialize", lambda: calls.append("out"))

    with system._com():
        calls.append("work")

    assert calls == ["in", "work", "out"]


def test_com_is_released_even_when_the_work_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """A thread left in an apartment it never leaves is a leak per command."""
    calls: list[str] = []
    monkeypatch.setattr(comtypes, "CoInitialize", lambda: calls.append("in"))
    monkeypatch.setattr(comtypes, "CoUninitialize", lambda: calls.append("out"))

    with pytest.raises(CapabilityError), system._com():
        raise CapabilityError("no audio device")

    assert calls == ["in", "out"]


async def test_the_volume_can_be_read_where_there_is_an_output_device() -> None:
    """The one assertion a fake audio device cannot make.

    `AudioUtilities.GetSpeakers()` returns the library's device wrapper rather
    than the raw COM device, so the interface has to be asked for by name; the
    previous call raised `AttributeError` here and the volume command reported
    "set_volume did not work".

    Skipped where the machine has no output device, which is every build
    runner -- and which the test below covers instead.
    """
    try:
        level = await WindowsAudio().volume()
    except CapabilityError as error:
        pytest.skip(f"this machine has no audio output device: {error}")

    assert 0 <= level <= 100


async def test_a_machine_with_no_output_device_hears_a_sentence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A build runner found this: the device object is handed back either way.

    `GetSpeakers()` does not answer with None when there is nothing to play
    through; the volume interface raises instead, and the raw COM status code
    reached the user as "set_volume did not work: COMError".
    """

    class Deaf:
        @property
        def EndpointVolume(self) -> object:  # noqa: N802 - the library's own name
            raise COMError(-2147023728, "Element not found.", (None,) * 5)

    monkeypatch.setattr(AudioUtilities, "GetSpeakers", staticmethod(Deaf))

    with pytest.raises(CapabilityError, match="no audio output device"):
        await WindowsAudio().volume()
