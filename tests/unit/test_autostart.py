"""Starting at login, without administrator rights (F16, T2.40).

Every test here asserts the exact `schtasks` arguments rather than registering
a task, for two reasons: a test suite must not change the machine it runs on,
and the arguments *are* the behaviour -- `/RL LIMITED` is what keeps Scout off
the administrator path, and nothing else in the code says so.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scout.autostart import TASK_NAME, Autostart, AutostartError, State


class FakeSchtasks:
    """Answers like `schtasks`, and remembers what it was asked."""

    def __init__(self, *, registered: bool = False, refuse: str | None = None) -> None:
        self.registered = registered
        self.refuse = refuse
        self.calls: list[tuple[str, ...]] = []

    async def __call__(self, arguments: tuple[str, ...]) -> tuple[int, str, str]:
        self.calls.append(arguments)
        if self.refuse is not None:
            return 1, "", self.refuse
        if arguments[0] == "/Query":
            return (0, f"{TASK_NAME} Ready", "") if self.registered else (1, "", "cannot find")
        if arguments[0] == "/Create":
            self.registered = True
            return 0, "SUCCESS", ""
        if arguments[0] == "/Delete":
            if not self.registered:
                return 1, "", "cannot find the task"
            self.registered = False
            return 0, "SUCCESS", ""
        raise AssertionError(f"unexpected schtasks call: {arguments}")

    @property
    def verbs(self) -> list[str]:
        return [call[0] for call in self.calls]


def an_autostart(run: FakeSchtasks, *, arguments: str = "") -> Autostart:
    return Autostart(
        executable=Path(r"C:\Program Files\Scout\scout.exe"),
        arguments=arguments,
        name="ScoutTest",
        run=run,
    )


@pytest.fixture(autouse=True)
def on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    """The module answers "unsupported" off Windows; most tests are about the
    Windows path, so they say so rather than skipping on a developer's Mac."""
    monkeypatch.setattr("scout.autostart.sys.platform", "win32")
    monkeypatch.setattr(
        "scout.autostart.shutil.which", lambda _: r"C:\Windows\System32\schtasks.exe"
    )


async def test_enabling_registers_a_per_user_logon_task() -> None:
    run = FakeSchtasks()

    state = await an_autostart(run).enable()

    assert state is State.REGISTERED
    arguments = run.calls[0]
    assert arguments[0] == "/Create"
    assert "/SC" in arguments
    assert arguments[arguments.index("/SC") + 1] == "ONLOGON"
    assert "/TN" in arguments
    assert arguments[arguments.index("/TN") + 1] == "ScoutTest"


async def test_it_never_asks_for_administrator_rights() -> None:
    """`04-security-privacy.md`: "Scout never runs as administrator"."""
    run = FakeSchtasks()

    await an_autostart(run).enable()

    arguments = run.calls[0]
    assert arguments[arguments.index("/RL") + 1] == "LIMITED"
    assert "HIGHEST" not in arguments
    assert "/RU" not in arguments, "no account is named, so it is the user's own"


async def test_the_command_is_quoted_so_program_files_survives() -> None:
    run = FakeSchtasks()

    await an_autostart(run, arguments="-m scout").enable()

    arguments = run.calls[0]
    assert arguments[arguments.index("/TR") + 1] == r'"C:\Program Files\Scout\scout.exe" -m scout'


async def test_enabling_replaces_an_entry_of_the_same_name() -> None:
    """Without `/F` a second install asks a question nobody can answer."""
    run = FakeSchtasks(registered=True)

    await an_autostart(run).enable()

    assert "/F" in run.calls[0]


async def test_the_state_is_what_windows_says() -> None:
    assert await an_autostart(FakeSchtasks(registered=True)).state() is State.REGISTERED
    assert await an_autostart(FakeSchtasks(registered=False)).state() is State.ABSENT


async def test_disabling_removes_it() -> None:
    run = FakeSchtasks(registered=True)

    state = await an_autostart(run).disable()

    assert state is State.ABSENT
    assert run.verbs[0] == "/Delete"


async def test_removing_what_is_not_there_is_not_an_error() -> None:
    run = FakeSchtasks(registered=False)

    assert await an_autostart(run).disable() is State.ABSENT


async def test_a_refusal_is_reported_with_windows_own_words() -> None:
    run = FakeSchtasks(refuse="ERROR: Access is denied.")

    with pytest.raises(AutostartError, match="Access is denied"):
        await an_autostart(run).enable()


async def test_apply_registers_when_the_setting_says_so_and_it_is_missing() -> None:
    run = FakeSchtasks(registered=False)

    assert await an_autostart(run).apply(wanted=True) is State.REGISTERED
    assert run.verbs == ["/Query", "/Create"]


async def test_apply_removes_the_entry_when_the_setting_is_off() -> None:
    run = FakeSchtasks(registered=True)

    assert await an_autostart(run).apply(wanted=False) is State.ABSENT
    assert run.verbs == ["/Query", "/Delete"]


async def test_apply_does_nothing_when_the_two_already_agree() -> None:
    """The ordinary start: one query, no writes."""
    run = FakeSchtasks(registered=True)

    assert await an_autostart(run).apply(wanted=True) is State.REGISTERED
    assert run.verbs == ["/Query"]


async def test_off_windows_nothing_is_registered(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("scout.autostart.sys.platform", "linux")
    run = FakeSchtasks()
    entry = an_autostart(run)

    assert entry.supported is False
    assert await entry.state() is State.UNSUPPORTED
    assert await entry.apply(wanted=True) is State.UNSUPPORTED
    assert run.calls == []

    with pytest.raises(AutostartError, match="task scheduler"):
        await entry.enable()


async def test_without_schtasks_nothing_is_registered(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stripped Windows image, which is rare and not Scout's to fix."""
    monkeypatch.setattr("scout.autostart.shutil.which", lambda _: None)

    assert an_autostart(FakeSchtasks()).supported is False


async def test_the_entry_says_what_it_would_run_before_it_is_written() -> None:
    """The settings screen shows this, so the user can see it beforehand."""
    entry = an_autostart(FakeSchtasks(), arguments="-m scout").entry

    assert entry.runs == r"C:\Program Files\Scout\scout.exe -m scout"
    assert entry.name == "ScoutTest"
