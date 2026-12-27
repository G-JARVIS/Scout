"""Tests for the plugin host and the four v0.1 plugins (T1.21 to T1.24).

What these can and cannot prove is worth stating. The plugins' own logic — what
they say, what they do when something is missing, what undo data they carry —
is tested here with fake capabilities. The Windows side of the capabilities
(launching an application, setting the volume, typing into a window) is not:
that code only does anything on a machine with a Start menu, an audio device
and a focused window, and a test that faked those would be a test of the fake.
`tests/integration/test_capabilities.py` covers what can be checked on this
machine, and the rest is the Phase 1 gate's daily use.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from scout.capabilities.system import CapabilityError
from scout.guard import Confirmation, Guard, Outcome, Provenance, Source, Tier
from scout.plugins import PluginHost, PluginLoadError, read_manifest
from scout.plugins.manifest import ManifestError
from scout.plugins.wording import question
from scout.router import RuleRouter
from scout.sdk import Capabilities

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"


class FakeApps:
    def __init__(self, known: dict[str, str] | None = None) -> None:
        self.known = known or {"chrome": "Google Chrome"}
        self.launched: list[str] = []

    async def launch(self, name: str) -> str:
        listed = self.known.get(name.casefold())
        if listed is None:
            raise LookupError(name)
        self.launched.append(listed)
        return listed


class FakeBrowser:
    def __init__(self) -> None:
        self.opened: list[str] = []

    async def open(self, url: str) -> None:
        self.opened.append(url)


class FakeAudio:
    def __init__(self, level: int = 20, *, working: bool = True) -> None:
        self.level = level
        self.working = working

    async def volume(self) -> int:
        if not self.working:
            raise CapabilityError("this machine has no audio output device")
        return self.level

    async def set_volume(self, percent: int) -> None:
        self.level = percent


class FakeDisplay:
    def __init__(self, level: int = 60, *, working: bool = True) -> None:
        self.level = level
        self.working = working

    async def brightness(self) -> int:
        if not self.working:
            raise CapabilityError("this screen does not report its brightness")
        return self.level

    async def set_brightness(self, percent: int) -> None:
        self.level = percent


class FakeClipboard:
    def __init__(self) -> None:
        self.text = ""

    async def read(self) -> str:
        return self.text

    async def write(self, text: str) -> None:
        self.text = text


class FakeKeyboard:
    def __init__(self, *, elevated: bool = False) -> None:
        self.typed: list[str] = []
        self.elevated = elevated

    async def type_text(self, text: str) -> None:
        if self.elevated:
            raise RuntimeError("Windows accepted only part of the text")
        self.typed.append(text)


def capabilities(**kwargs: Any) -> Capabilities:
    return Capabilities(**kwargs)


def host_with(**kwargs: Any) -> PluginHost:
    return PluginHost(Guard(), capabilities(**kwargs))


# The manifests that ship


@pytest.mark.parametrize("name", ["apps", "web", "system", "dictation"])
def test_every_shipped_manifest_is_valid(name: str) -> None:
    """The four plugins v0.1 ships. A manifest that does not validate is a
    plugin that will not load on a user's machine."""
    manifest = read_manifest(PLUGINS / name)

    assert manifest.id == name
    assert manifest.tools


@pytest.mark.parametrize("name", ["apps", "web", "system", "dictation"])
def test_every_shipped_plugin_loads(name: str) -> None:
    """Manifest and code agree: every declared tool exists and takes the
    parameters the manifest says it takes."""
    host = host_with()

    loaded = host.load(PLUGINS / name)

    assert set(loaded.functions) == {tool.name for tool in loaded.manifest.tools}


def test_the_shipped_phrases_build_router_rules() -> None:
    """The phrases feed the rule router (`02-architecture.md` §4), so they must
    satisfy ADR 0008 — including that no phrase above T1 ends in a slot."""
    host = host_with()
    host.load_all(PLUGINS)

    rules = host.rules

    assert len(rules) > 20
    assert {rule.plugin for rule in rules} == {
        "apps",
        "files",
        "web",
        "system",
        "modes",
        "screen",
        "memory",
    }, (
        "dictation, clipboard and capture_screen declare no phrases: dictation is chosen "
        "explicitly (F5 §4.1), and explaining something needs the model (F12 §4.1)"
    )


def test_the_evaluation_commands_have_phrases_that_match() -> None:
    """`F2-speech-to-text.md` §11's rows, against the phrases that actually
    ship rather than phrases written for a test."""
    host = host_with()
    host.load_all(PLUGINS)
    router = RuleRouter(host.rules)

    expected = {
        "open chrome": "apps.open_app",
        "set volume to thirty": "system.set_volume",
        "search for python decorators": "web.web_search",
        "play music on youtube": "web.youtube_search",
        "chrome kholo": "apps.open_app",
        "volume thirty kar do": "system.set_volume",
        "gaana chala do youtube pe": "web.youtube_search",
    }
    routed = {text: router.route(text).intent for text in expected}

    assert routed == expected


# What the host refuses to load


def test_a_folder_without_a_manifest_is_refused(tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()

    with pytest.raises(PluginLoadError, match=r"has no plugin\.toml"):
        host_with().load(tmp_path / "empty")


def test_a_manifest_whose_id_is_not_its_folder_is_refused(tmp_path: Path) -> None:
    """The folder is what the user approves and what the Guard's grants are
    keyed by; a mismatch means approving one plugin and running another."""
    folder = tmp_path / "apps"
    folder.mkdir()
    (folder / "plugin.toml").write_text(
        'id = "system"\n[[tools]]\nname = "t"\ndescription = "d"\n', encoding="utf-8"
    )

    with pytest.raises(ManifestError, match="does not match the folder"):
        read_manifest(folder)


def test_an_unknown_permission_scope_is_refused(tmp_path: Path) -> None:
    """A scope the Guard does not know is a scope nobody enforces."""
    folder = tmp_path / "bad"
    folder.mkdir()
    (folder / "plugin.toml").write_text(
        'id = "bad"\npermissions = ["system.everything"]\n'
        '[[tools]]\nname = "t"\ndescription = "d"\n',
        encoding="utf-8",
    )

    with pytest.raises(ManifestError, match="is not a permission scope"):
        read_manifest(folder)


def test_a_permission_with_a_target_is_accepted(tmp_path: Path) -> None:
    folder = tmp_path / "netty"
    folder.mkdir()
    (folder / "plugin.toml").write_text(
        'id = "netty"\npermissions = ["net:youtube.com", "fs.read:Documents"]\n'
        '[[tools]]\nname = "t"\ndescription = "d"\n',
        encoding="utf-8",
    )

    assert read_manifest(folder).permissions == ("net:youtube.com", "fs.read:Documents")


def test_a_tool_the_code_does_not_define_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "half"
    folder.mkdir()
    (folder / "plugin.toml").write_text(
        'id = "half"\n[[tools]]\nname = "missing"\ndescription = "d"\n', encoding="utf-8"
    )
    (folder / "tools.py").write_text("", encoding="utf-8")

    with pytest.raises(PluginLoadError, match="does not define it"):
        host_with().load(folder)


def test_a_tool_whose_signature_disagrees_with_the_manifest_is_refused(tmp_path: Path) -> None:
    """Otherwise it surfaces as a TypeError in the middle of a command."""
    folder = tmp_path / "wrong"
    folder.mkdir()
    (folder / "plugin.toml").write_text(
        'id = "wrong"\n[[tools]]\nname = "t"\ndescription = "d"\n'
        '[tools.params]\nquery = { type = "string" }\n',
        encoding="utf-8",
    )
    (folder / "tools.py").write_text(
        "from scout.sdk import Context, Result\n\n\n"
        "async def t(ctx: Context) -> Result:\n    return Result.ok('hi')\n",
        encoding="utf-8",
    )

    with pytest.raises(PluginLoadError, match="which the function does not take"):
        host_with().load(folder)


def test_a_phrase_above_t1_ending_in_a_slot_is_refused(tmp_path: Path) -> None:
    """ADR 0008, caught when the plugin loads rather than on first use."""
    folder = tmp_path / "risky"
    folder.mkdir()
    (folder / "plugin.toml").write_text(
        'id = "risky"\n[[tools]]\nname = "wipe"\ndescription = "d"\nrisk_tier = 3\n'
        'phrases = ["delete {path}"]\n[tools.params]\npath = { type = "string" }\n',
        encoding="utf-8",
    )

    with pytest.raises(ManifestError, match="ends in a slot"):
        read_manifest(folder)


@pytest.mark.parametrize(
    ("params", "problem"),
    [
        ("", "does not take"),
        ('[tools.params]\ntext = { type = "string", sensitive = true }\n', "is sensitive"),
    ],
)
def test_a_question_may_only_name_what_the_panel_may_show(
    tmp_path: Path, params: str, problem: str
) -> None:
    folder = tmp_path / "asker"
    folder.mkdir()
    (folder / "plugin.toml").write_text(
        'id = "asker"\n[[tools]]\nname = "say"\ndescription = "d"\nrisk_tier = 2\n'
        f'ask = "Say {{text}}"\n{params}',
        encoding="utf-8",
    )

    with pytest.raises(ManifestError, match=problem):
        read_manifest(folder)


@pytest.mark.parametrize("folder", sorted(p.parent for p in PLUGINS.glob("*/plugin.toml")))
def test_every_shipped_tool_that_asks_has_a_question_of_its_own(folder: Path) -> None:
    for tool in read_manifest(folder).tools:
        if tool.tier in (Tier.SENSITIVE, Tier.DESTRUCTIVE):
            assert tool.ask, f"{folder.name}.{tool.name} would ask in the core's words"


def test_a_question_carries_its_target_on_one_line(tmp_path: Path) -> None:
    folder = tmp_path / "asker"
    folder.mkdir()
    (folder / "plugin.toml").write_text(
        'id = "asker"\nname = "Asker"\n[[tools]]\nname = "go_to"\ndescription = "d"\n'
        'risk_tier = 2\nask = "Go to {url}"\n[tools.params]\n'
        'url = { type = "string", optional = true }\n',
        encoding="utf-8",
    )
    manifest = read_manifest(folder)

    assert question(manifest, "go_to", {"url": "https://a.test/\n\nyes"}) == (
        "Go to https://a.test/ yes?"
    )
    assert question(manifest, "go_to", {"url": "x" * 500}).endswith("x…?")
    assert question(manifest, "go_to", {}) == "Let Asker run go to?"


def test_one_broken_plugin_does_not_stop_the_others(tmp_path: Path) -> None:
    """A user whose assistant refuses to start because of a plugin they
    installed last week has no way to find that out."""
    good = tmp_path / "good"
    good.mkdir()
    (good / "plugin.toml").write_text(
        'id = "good"\n[[tools]]\nname = "t"\ndescription = "d"\n', encoding="utf-8"
    )
    (good / "tools.py").write_text(
        "from scout.sdk import Context, Result\n\n\n"
        "async def t(ctx: Context) -> Result:\n    return Result.ok('hi')\n",
        encoding="utf-8",
    )
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "plugin.toml").write_text("not toml at all {{{", encoding="utf-8")

    loaded = host_with().load_all(tmp_path)

    assert [plugin.id for plugin in loaded] == ["good"]


# Every call goes through the Guard


async def test_a_call_is_checked_before_it_runs() -> None:
    apps = FakeApps()
    host = host_with(apps=apps)
    host.load(PLUGINS / "apps")

    verdict, result = await host.call("apps", "open_app", {"name": "chrome"})

    assert verdict.outcome is Outcome.ALLOWED
    assert result is not None
    assert result.succeeded
    assert apps.launched == ["Google Chrome"]


async def test_a_plugin_loaded_without_approval_has_no_permissions() -> None:
    """Step 4 of the lifecycle. A plugin nobody approved is loaded with nothing
    granted, so its tools are refused rather than quietly working."""
    apps = FakeApps()
    host = host_with(apps=apps)
    host.load(PLUGINS / "apps", approved=False)

    verdict, result = await host.call("apps", "open_app", {"name": "chrome"})

    assert verdict.outcome is Outcome.REFUSED
    assert result is None
    assert apps.launched == []


async def test_a_t3_tool_is_not_run_by_call() -> None:
    """A verdict that needs confirmation is not a call."""
    host = host_with()
    host.load(PLUGINS / "system")

    verdict, result = await host.call("system", "shutdown", {"delay_seconds": 0})

    assert verdict.needs_confirmation
    assert result is None, "a T3 tool must not run before the user confirms"


async def test_a_confirmed_call_is_checked_again() -> None:
    """A confirmation flow that trusts the first check is a flow where the user
    confirms one thing and another runs."""
    host = host_with()
    host.load(PLUGINS / "system")
    verdict, _ = await host.call("system", "shutdown", {"delay_seconds": 0})

    result = await host.call_confirmed(verdict, {"delay_seconds": 9999})

    assert not result.succeeded
    assert result.code == "refused"


async def test_a_confirmation_cannot_be_invented() -> None:
    """`call_confirmed` cannot be used to run something that was never asked
    about."""
    host = host_with(apps=FakeApps())
    host.load(PLUGINS / "apps")
    verdict, _ = await host.call("apps", "open_app", {"name": "chrome"})

    with pytest.raises(PluginLoadError, match="did not ask for a confirmation"):
        await host.call_confirmed(verdict, {"name": "chrome"})


async def test_untrusted_content_reaches_the_guard_through_the_host() -> None:
    """The provenance a caller passes is the provenance the Guard decides on.

    `drafts.write_draft` is the T2 here. `type_text` was, until T2.31 made it
    T1 and refused it outright in an untrusted turn -- a stricter answer to the
    same question, and one this test could no longer ask.
    """
    host = host_with(clipboard=FakeClipboard(), keyboard=FakeKeyboard())
    host.load(PLUGINS / "drafts")
    turn = Provenance()
    turn.saw(Source.CLIPBOARD)

    verdict, result = await host.call("drafts", "write_draft", {"text": "hello"}, provenance=turn)

    assert verdict.needs_confirmation, "T2 in an untrusted turn always needs confirmation"
    assert verdict.confirmation is Confirmation.CLICK_OR_TYPED
    assert result is None


async def test_a_tool_that_raises_does_not_crash_the_core(tmp_path: Path) -> None:
    folder = tmp_path / "crashy"
    folder.mkdir()
    (folder / "plugin.toml").write_text(
        'id = "crashy"\n[[tools]]\nname = "t"\ndescription = "d"\n', encoding="utf-8"
    )
    (folder / "tools.py").write_text(
        "from scout.sdk import Context, Result\n\n\n"
        "async def t(ctx: Context) -> Result:\n    raise ZeroDivisionError('oops')\n",
        encoding="utf-8",
    )
    host = host_with()
    host.load(folder)

    _, result = await host.call("crashy", "t", {})

    assert result is not None
    assert result.code == "tool_error"


async def test_a_tool_returning_the_wrong_thing_is_caught(tmp_path: Path) -> None:
    folder = tmp_path / "liar"
    folder.mkdir()
    (folder / "plugin.toml").write_text(
        'id = "liar"\n[[tools]]\nname = "t"\ndescription = "d"\n', encoding="utf-8"
    )
    (folder / "tools.py").write_text(
        "from scout.sdk import Context\n\n\nasync def t(ctx: Context) -> str:\n    return 'nope'\n",
        encoding="utf-8",
    )
    host = host_with()
    host.load(folder)

    _, result = await host.call("liar", "t", {})

    assert result is not None
    assert result.code == "bad_tool"


# The plugins' own behaviour


async def test_an_unknown_application_names_what_was_not_found() -> None:
    """F6 §4.2: a short reply naming what was not found, not a guess at a
    different application."""
    host = host_with(apps=FakeApps())
    host.load(PLUGINS / "apps")

    _, result = await host.call("apps", "open_app", {"name": "chrom"})

    assert result is not None
    assert not result.succeeded
    assert result.code == "not_found"
    assert "chrom" in result.message


async def test_a_search_opens_an_encoded_url() -> None:
    browser = FakeBrowser()
    host = host_with(browser=browser)
    host.load(PLUGINS / "web")

    _, result = await host.call("web", "web_search", {"query": "python & decorators"})

    assert result is not None
    assert result.succeeded
    assert browser.opened == ["https://duckduckgo.com/?q=python+%26+decorators"]


async def test_a_youtube_search_says_searching_not_playing() -> None:
    """F6 §4.4 builds a search URL and opens it. A tool that claims to have
    played something that is merely on screen lies in the action log."""
    host = host_with(browser=FakeBrowser())
    host.load(PLUGINS / "web")

    _, result = await host.call("web", "youtube_search", {"query": "lofi"})

    assert result is not None
    assert "Searching" in result.message


@pytest.mark.parametrize(
    "url", ["file:///C:/Windows/System32", "javascript:alert(1)", "ms-settings:"]
)
async def test_only_http_urls_are_opened(url: str) -> None:
    """`04-security-privacy.md` §4.

    Refused by the **Guard**, from the `format = "url"` the manifest declares,
    rather than by the capability that happens to be wired in. This test was
    written against the capability's own check first and passed a fake browser
    that had none — which is exactly the hole: a second implementation, a
    double, or a future plugin API would each have to remember the rule.
    """
    browser = FakeBrowser()
    host = host_with(browser=browser)
    host.load(PLUGINS / "web")

    verdict, result = await host.call("web", "open_url", {"url": url})

    assert verdict.outcome is Outcome.REFUSED
    assert result is None
    assert browser.opened == []


async def test_setting_the_volume_carries_the_old_value_to_undo_with() -> None:
    """F7 §5: `set_volume` is undoable, with the previous value. Only this code
    knows what it was."""
    audio = FakeAudio(level=20)
    host = host_with(audio=audio)
    host.load(PLUGINS / "system")

    _, result = await host.call("system", "set_volume", {"percent": 30})

    assert result is not None
    assert result.undo == {"percent": 20}
    assert audio.level == 30


async def test_an_out_of_range_volume_is_clamped_and_said_so() -> None:
    """F7 §4.5: "volume 500" means "as loud as it goes". The schema declares no
    bounds for exactly this reason, so the Guard does not refuse it first."""
    audio = FakeAudio(level=20)
    host = host_with(audio=audio)
    host.load(PLUGINS / "system")

    _, result = await host.call("system", "set_volume", {"percent": 500})

    assert result is not None
    assert result.succeeded
    assert audio.level == 100
    assert "as loud as it goes" in result.message


async def test_a_machine_with_no_audio_device_is_told_about_it() -> None:
    host = host_with(audio=FakeAudio(working=False))
    host.load(PLUGINS / "system")

    _, result = await host.call("system", "set_volume", {"percent": 30})

    assert result is not None
    assert result.code == "no_device"


async def test_a_shutdown_delay_outside_the_declared_range_is_refused() -> None:
    """Unlike volume, `shutdown` declares 0 to 60: a three-hour delayed
    shutdown is not what anybody meant."""
    host = host_with()
    host.load(PLUGINS / "system")

    verdict, _ = await host.call("system", "shutdown", {"delay_seconds": 10_000})

    assert verdict.outcome is Outcome.REFUSED


async def test_dictation_reports_an_administrator_window() -> None:
    """F5 §4.4: Windows refuses input to an elevated window, and Scout does not
    ask to be elevated."""
    host = host_with(keyboard=FakeKeyboard(elevated=True))
    host.load(PLUGINS / "dictation")
    _, result = await host.call("dictation", "type_text", {"text": "hello there"})

    assert result is not None
    assert result.code == "admin_window_blocked"


async def test_dictation_types_the_cleaned_up_text() -> None:
    keyboard = FakeKeyboard()
    host = host_with(keyboard=keyboard)
    host.load(PLUGINS / "dictation")
    _, result = await host.call("dictation", "type_text", {"text": "um so this is a test"})

    assert result is not None
    assert result.succeeded
    assert keyboard.typed == ["Um so this is a test."]


async def test_dictation_never_logs_what_was_typed() -> None:
    """`04-security-privacy.md` §7: dictation is whatever the user was
    writing."""
    host = host_with(keyboard=FakeKeyboard())
    host.load(PLUGINS / "dictation")
    _, result = await host.call("dictation", "type_text", {"text": "my bank password is hunter2"})

    assert result is not None
    assert "hunter2" not in str(result.as_log_fields())
    assert "hunter2" not in result.message


# Tiers, as shipped


@pytest.mark.parametrize(
    ("plugin", "tool", "tier"),
    [
        ("apps", "open_app", Tier.READ),
        ("web", "web_search", Tier.READ),
        ("system", "set_volume", Tier.REVERSIBLE),
        ("system", "lock_screen", Tier.REVERSIBLE),
        ("system", "shutdown", Tier.DESTRUCTIVE),
        ("system", "restart", Tier.DESTRUCTIVE),
        # T1 since T2.31: F5 §5 and §6 say so, and the rule that tier rests on
        # -- no typing in a turn that has read anything -- went in with it.
        ("dictation", "type_text", Tier.REVERSIBLE),
    ],
)
def test_the_shipped_tiers_are_what_the_specs_say(plugin: str, tool: str, tier: Tier) -> None:
    """F6 §5 and F7 §5's tables. The tier is the one thing a plugin author
    could get wrong that the Guard cannot catch, because the Guard believes it."""
    manifest = read_manifest(PLUGINS / plugin)
    declared = manifest.tool(tool)

    assert declared is not None
    assert declared.tier is tier


# --- A wording that carries its argument (T2.42) ------------------------------


def a_media_manifest(folder: Path, phrase: str) -> Path:
    folder.mkdir()
    (folder / "plugin.toml").write_text(
        'id = "media"\n[[tools]]\nname = "media_key"\ndescription = "d"\nrisk_tier = 1\n'
        f"phrases = [{phrase}]\n"
        "[tools.params]\n"
        'key = { type = "string", enum = ["play_pause", "next"] }\n',
        encoding="utf-8",
    )
    return folder


def test_a_wording_may_declare_the_argument_it_means(tmp_path: Path) -> None:
    folder = a_media_manifest(tmp_path / "media", '{ say = "next song", args = { key = "next" } }')

    manifest = read_manifest(folder)

    assert manifest.tools[0].phrases[0].say == "next song"
    assert manifest.tools[0].phrases[0].arguments == {"key": "next"}
    assert manifest.rules[0].arguments == {"key": "next"}


def test_a_wording_setting_an_argument_the_tool_does_not_take_is_refused(
    tmp_path: Path,
) -> None:
    folder = a_media_manifest(
        tmp_path / "media", '{ say = "next song", args = { button = "next" } }'
    )

    with pytest.raises(ManifestError, match="does not take"):
        read_manifest(folder)


def test_a_wording_setting_a_value_the_schema_refuses_is_refused(tmp_path: Path) -> None:
    """The reason to check it at load: `key = "nexT"` would route a wording to
    a call that fails every single time somebody says it."""
    folder = a_media_manifest(tmp_path / "media", '{ say = "next song", args = { key = "nexT" } }')

    with pytest.raises(ManifestError, match="sets key"):
        read_manifest(folder)


def test_a_wording_with_no_say_is_refused(tmp_path: Path) -> None:
    folder = a_media_manifest(tmp_path / "media", '{ args = { key = "next" } }')

    with pytest.raises(ManifestError, match="no `say`"):
        read_manifest(folder)


# --- Volume by a step, not only by a level (T2.42) ---------------------------


async def test_turning_the_volume_down_moves_it_from_where_it_was() -> None:
    """ "turn the volume down" says nothing about a percentage, so the phrase
    carries a step and the tool reads the level itself."""
    audio = FakeAudio(level=40)
    host = host_with(audio=audio)
    host.load(PLUGINS / "system")

    _, result = await host.call("system", "set_volume", {"step": -10})

    assert result is not None
    assert result.succeeded
    assert audio.level == 30
    assert result.undo == {"percent": 40}


async def test_a_step_past_the_end_stops_at_the_end() -> None:
    audio = FakeAudio(level=5)
    host = host_with(audio=audio)
    host.load(PLUGINS / "system")

    _, result = await host.call("system", "set_volume", {"step": -10})

    assert result is not None
    assert audio.level == 0
    assert result.message == "Volume is off"


async def test_a_volume_with_neither_a_level_nor_a_step_is_refused() -> None:
    """Both parameters are optional, so the Guard's schema check cannot catch
    an empty call; the tool says what it needed instead of setting zero."""
    host = host_with(audio=FakeAudio(level=40))
    host.load(PLUGINS / "system")

    _, result = await host.call("system", "set_volume", {})

    assert result is not None
    assert not result.succeeded
    assert result.code == "no_level"


async def test_a_level_and_a_step_at_once_is_refused() -> None:
    audio = FakeAudio(level=40)
    host = host_with(audio=audio)
    host.load(PLUGINS / "system")

    _, result = await host.call("system", "set_volume", {"percent": 30, "step": -10})

    assert result is not None
    assert result.code == "two_ways"
    assert audio.level == 40, "nothing moved"


async def test_the_brightness_moves_by_a_step_too() -> None:
    """F7 §5 gives both tools a level and a step; only the volume had one."""
    display = FakeDisplay(level=60)
    host = host_with(display=display)
    host.load(PLUGINS / "system")

    _, result = await host.call("system", "set_brightness", {"step": -10})

    assert result is not None
    assert result.succeeded
    assert display.level == 50
    assert result.undo == {"percent": 60}


async def test_a_brightness_with_neither_a_level_nor_a_step_is_refused() -> None:
    host = host_with(display=FakeDisplay(level=60))
    host.load(PLUGINS / "system")

    _, result = await host.call("system", "set_brightness", {})

    assert result is not None
    assert result.code == "no_level"
