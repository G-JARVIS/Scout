"""Starting at login, without administrator rights (F16, T2.40, T2.55).

Every test here asserts what `schtasks` is given rather than registering a
task, for two reasons: a test suite must not change the machine it runs on, and
what it is given *is* the behaviour -- the run level and the named user are what
keep Scout off the administrator path, and nothing else in the code says so.
"""

from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree

import pytest

from scout.autostart import TASK_NAME, Autostart, AutostartError, State

SHELL = Path(r"C:\Users\Someone\AppData\Local\Scout\scout-desktop.exe")
NAMESPACE = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"


def the_file_in(arguments: tuple[str, ...]) -> Path:
    """The definition `schtasks /Create` was pointed at."""
    return Path(arguments[arguments.index("/XML") + 1])


class FakeSchtasks:
    """Answers like `schtasks`, and remembers what it was asked.

    The definition is read while the call is running, because that is the only
    time the file exists -- which is also what the real one does.
    """

    def __init__(self, *, registered: str | None = None, refuse: str | None = None) -> None:
        self.registered = registered
        self.refuse = refuse
        self.calls: list[tuple[str, ...]] = []

    async def __call__(self, arguments: tuple[str, ...]) -> tuple[int, str, str]:
        self.calls.append(arguments)
        if self.refuse is not None:
            return 1, "", self.refuse
        if arguments[0] == "/Query":
            return (1, "", "cannot find") if self.registered is None else (0, self.registered, "")
        if arguments[0] == "/Create":
            self.registered = the_file_in(arguments).read_text(encoding="utf-16")
            return 0, "SUCCESS", ""
        if arguments[0] == "/Delete":
            if self.registered is None:
                return 1, "", "cannot find the task"
            self.registered = None
            return 0, "SUCCESS", ""
        raise AssertionError(f"unexpected schtasks call: {arguments}")

    @property
    def verbs(self) -> list[str]:
        return [call[0] for call in self.calls]

    def said(self, tag: str) -> list[str]:
        """The text of every element of that name in what was registered."""
        assert self.registered is not None, "nothing was registered"
        # The declaration names UTF-16, which a string no longer is.
        body = self.registered.split("?>", maxsplit=1)[1]
        root = ElementTree.fromstring(body)  # noqa: S314 - written by the code under test
        return [element.text or "" for element in root.iter(f"{NAMESPACE}{tag}")]


def an_entry_for(command: Path | str) -> str:
    """What `schtasks /Query /XML` prints, as far as this module reads it."""
    return f"<Task><Actions><Exec>\n<Command>{command}</Command>\n</Exec></Actions></Task>"


def an_autostart(run: FakeSchtasks, *, executable: Path | None = SHELL) -> Autostart:
    return Autostart(executable=executable, name="ScoutTest", run=run)


@pytest.fixture(autouse=True)
def on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    """The module answers "unsupported" off Windows; most tests are about the
    Windows path, so they say so rather than skipping on a developer's Mac."""
    monkeypatch.setattr("scout.autostart.sys.platform", "win32")
    monkeypatch.setattr(
        "scout.autostart.shutil.which", lambda _: r"C:\Windows\System32\schtasks.exe"
    )
    monkeypatch.setenv("USERDOMAIN", "LAPTOP")
    monkeypatch.setenv("USERNAME", "Someone")


async def test_enabling_registers_a_logon_entry_for_this_user_alone() -> None:
    """Windows lets an ordinary user register a trigger for their own sign-in
    and nobody else's; one that names no user is refused as an administrator's
    business, which is how this never worked without elevation."""
    run = FakeSchtasks()

    state = await an_autostart(run).enable()

    assert state is State.REGISTERED
    arguments = run.calls[0]
    assert arguments[0] == "/Create"
    assert arguments[arguments.index("/TN") + 1] == "ScoutTest"
    assert len(run.said("LogonTrigger")) == 1
    assert run.said("UserId") == [r"LAPTOP\Someone", r"LAPTOP\Someone"], "trigger and principal"


async def test_it_never_asks_for_administrator_rights() -> None:
    """`04-security-privacy.md`: "Scout never runs as administrator"."""
    run = FakeSchtasks()

    await an_autostart(run).enable()

    assert run.said("RunLevel") == ["LeastPrivilege"]
    assert run.said("LogonType") == ["InteractiveToken"], "no password is stored"
    assert "/RU" not in run.calls[0]
    assert "/RP" not in run.calls[0]


async def test_it_starts_the_shell_with_nothing_after_it() -> None:
    run = FakeSchtasks()

    await an_autostart(run).enable()

    assert run.said("Command") == [str(SHELL)]
    assert run.said("Arguments") == []


async def test_a_path_with_markup_in_it_survives() -> None:
    """`&` is legal in a Windows user name and is not legal in XML."""
    shell = Path(r"C:\Users\Tom & Jerry\AppData\Local\Scout\scout-desktop.exe")
    run = FakeSchtasks()

    await an_autostart(run, executable=shell).enable()

    assert run.said("Command") == [str(shell)]
    assert await an_autostart(run, executable=shell).apply(wanted=True) is State.REGISTERED
    assert run.verbs == ["/Create", "/Query"], "and is recognised when it is read back"


async def test_a_laptop_on_battery_still_starts_it_and_keeps_it() -> None:
    """Task Scheduler's defaults are for maintenance jobs: not on battery, and
    stopped after three days."""
    run = FakeSchtasks()

    await an_autostart(run).enable()

    assert run.said("DisallowStartIfOnBatteries") == ["false"]
    assert run.said("StopIfGoingOnBatteries") == ["false"]
    assert run.said("ExecutionTimeLimit") == ["PT0S"]


async def test_the_definition_is_not_left_behind() -> None:
    run = FakeSchtasks()

    await an_autostart(run).enable()

    assert not the_file_in(run.calls[0]).exists()


async def test_enabling_replaces_an_entry_of_the_same_name() -> None:
    """Without `/F` a second install asks a question nobody can answer."""
    run = FakeSchtasks(registered=an_entry_for(SHELL))

    await an_autostart(run).enable()

    assert "/F" in run.calls[0]


async def test_with_no_user_to_name_it_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("USERNAME")
    run = FakeSchtasks()

    with pytest.raises(AutostartError, match="signed in"):
        await an_autostart(run).enable()
    assert run.calls == []


async def test_the_state_is_what_windows_says() -> None:
    there = FakeSchtasks(registered=an_entry_for(SHELL))
    assert await an_autostart(there).state() is State.REGISTERED
    assert await an_autostart(FakeSchtasks()).state() is State.ABSENT


async def test_disabling_removes_it() -> None:
    run = FakeSchtasks(registered=an_entry_for(SHELL))

    state = await an_autostart(run).disable()

    assert state is State.ABSENT
    assert run.verbs[0] == "/Delete"


async def test_removing_what_is_not_there_is_not_an_error() -> None:
    assert await an_autostart(FakeSchtasks()).disable() is State.ABSENT


async def test_a_refusal_is_reported_with_windows_own_words() -> None:
    run = FakeSchtasks(refuse="ERROR: Access is denied.")

    with pytest.raises(AutostartError, match="Access is denied"):
        await an_autostart(run).enable()


async def test_apply_registers_when_the_setting_says_so_and_it_is_missing() -> None:
    run = FakeSchtasks()

    assert await an_autostart(run).apply(wanted=True) is State.REGISTERED
    assert run.verbs == ["/Query", "/Create"]


async def test_apply_removes_the_entry_when_the_setting_is_off() -> None:
    run = FakeSchtasks(registered=an_entry_for(SHELL))

    assert await an_autostart(run).apply(wanted=False) is State.ABSENT
    assert run.verbs == ["/Query", "/Delete"]


async def test_apply_does_nothing_when_the_two_already_agree() -> None:
    """The ordinary start: one query, no writes."""
    run = FakeSchtasks(registered=an_entry_for(SHELL))

    assert await an_autostart(run).apply(wanted=True) is State.REGISTERED
    assert run.verbs == ["/Query"]


async def test_apply_repairs_an_entry_that_starts_something_else() -> None:
    """One written by an earlier build, or by an install that has since moved:
    registered, and starting nothing."""
    run = FakeSchtasks(registered=an_entry_for(SHELL.parent / "core" / "scout-core.exe"))

    assert await an_autostart(run).apply(wanted=True) is State.REGISTERED
    assert run.verbs == ["/Query", "/Create"]
    assert run.said("Command") == [str(SHELL)]


async def test_off_windows_nothing_is_registered(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("scout.autostart.sys.platform", "linux")
    run = FakeSchtasks()
    entry = an_autostart(run)

    assert entry.supported is False
    assert await entry.state() is State.UNSUPPORTED
    assert await entry.apply(wanted=True) is State.UNSUPPORTED
    assert run.calls == []

    with pytest.raises(AutostartError, match="installed"):
        await entry.enable()


async def test_without_schtasks_nothing_is_registered(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stripped Windows image, which is rare and not Scout's to fix."""
    monkeypatch.setattr("scout.autostart.shutil.which", lambda _: None)

    assert an_autostart(FakeSchtasks()).supported is False


async def test_with_no_shell_installed_an_existing_entry_is_left_alone() -> None:
    """A core run from a checkout shares its name with the installed one, and
    must not remove or rewrite what that one registered."""
    run = FakeSchtasks(registered=an_entry_for(SHELL))
    entry = an_autostart(run, executable=None)

    assert await entry.apply(wanted=False) is State.UNSUPPORTED
    assert await entry.apply(wanted=True) is State.UNSUPPORTED
    assert run.calls == []


def test_the_entry_has_the_name_the_user_will_look_for() -> None:
    assert TASK_NAME == "Scout"
