"""Finding, opening and changing files, inside the granted folders (F19).

Every test works in a temporary folder. The program that opens a file and the
Recycle Bin are replaced: `tests/machine.py` refuses the real ones.
"""

from __future__ import annotations

import _winapi
import os
from pathlib import Path

import pytest

from scout.capabilities.files import (
    FileProblemError,
    GrantedFolders,
    WindowsFileChanges,
    WindowsFiles,
    is_program,
)
from scout.capabilities.recycle import NotRecycledError, has_room, recycle
from tests.machine import MachineGuard, TouchedTheMachineError

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows paths")


class Desk:
    """A temporary laptop: two granted folders, one that is not, and Scout's own."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.documents = root / "Documents"
        self.downloads = root / "Downloads"
        self.outside = root / "Private"
        self.scouts_own = self.documents / "Scout"
        for folder in (self.documents, self.downloads, self.outside, self.scouts_own):
            folder.mkdir()
        self.opened: list[Path] = []
        self.recycled: list[Path] = []
        self.folders = GrantedFolders(
            (str(self.documents), str(self.downloads)), private=(self.scouts_own,)
        )
        self.files = WindowsFiles(self.folders, opener=self.opened.append)
        self.changes = WindowsFileChanges(self.folders, recycler=self._recycle)

    def _recycle(self, path: Path) -> None:
        self.recycled.append(path)
        path.unlink()

    def put(self, folder: Path, name: str, *, age: int = 0) -> Path:
        path = folder / name
        path.write_text(name, encoding="utf-8")
        os.utime(path, (1_700_000_000 - age, 1_700_000_000 - age))
        return path


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path.resolve())


# Finding, for the first criterion


async def test_ac1_words_match_names_newest_first_with_their_folder(desk: Desk) -> None:
    old = desk.put(desk.documents, "DBMS_Assignment_1.pdf", age=500)
    new = desk.put(desk.downloads, "assignment dbms final.docx", age=5)
    desk.put(desk.downloads, "dbms notes.txt")

    found = await desk.files.find("my dbms assignment")

    assert [(file.path, file.folder) for file in found.files] == [
        (new, "Downloads"),
        (old, "Documents"),
    ]
    assert found.finished


async def test_ac1_at_most_ten_come_back_and_the_rest_are_counted(desk: Desk) -> None:
    for number in range(13):
        desk.put(desk.downloads, f"scan_{number:02}.pdf", age=number)

    found = await desk.files.find("scan")

    assert [file.path.name for file in found.files] == [f"scan_{n:02}.pdf" for n in range(10)]
    assert found.total == 13


async def test_ac1_one_folder_can_be_named(desk: Desk) -> None:
    desk.put(desk.documents, "resume.pdf")
    wanted = desk.put(desk.downloads, "resume.pdf")

    for folder in ("downloads", str(desk.downloads)):
        assert [file.path for file in (await desk.files.find("resume", folder)).files] == [wanted]


async def test_ac1_folders_inside_a_granted_one_are_included(desk: Desk) -> None:
    (desk.documents / "college").mkdir()
    wanted = desk.put(desk.documents / "college", "timetable.png")

    [file] = (await desk.files.find("timetable")).files

    assert (file.path, file.folder) == (wanted, "Documents\\college")


async def test_a_search_with_only_small_words_finds_nothing_to_look_for(desk: Desk) -> None:
    with pytest.raises(FileProblemError) as problem:
        await desk.files.find("my file")

    assert problem.value.code == "no_words"


async def test_a_search_that_ran_out_of_time_says_so(desk: Desk) -> None:
    desk.put(desk.downloads, "scan.pdf")
    files = WindowsFiles(desk.folders, opener=desk.opened.append, seconds=0)

    assert not (await files.find("scan")).finished


# AC2: every way out


def ways_out(desk: Desk) -> dict[str, str]:
    secret = desk.put(desk.outside, "secret.txt")
    _winapi.CreateJunction(str(desk.outside), str(desk.documents / "shortcut"))
    ways = {
        "directly": str(secret),
        "dots": f"{desk.documents}\\..\\Private\\secret.txt",
        "junction": str(desk.documents / "shortcut" / "secret.txt"),
        "relative": "..\\Private\\secret.txt",
        "device": f"\\\\?\\{secret}",
        "share": "\\\\localhost\\c$\\secret.txt",
        "drive relative": f"{secret.drive}secret.txt",
        "scouts own": str(desk.put(desk.scouts_own, "secret.txt")),
    }
    try:
        (desk.documents / "link.txt").symlink_to(secret)
    except OSError:  # Making a symlink needs a right not every account has.
        return ways
    return {**ways, "symlink": str(desk.documents / "link.txt")}


async def test_ac2_nothing_outside_the_granted_folders_can_be_named(desk: Desk) -> None:
    inside = desk.put(desk.documents, "mine.txt")
    for way, path in ways_out(desk).items():
        for attempt in (
            desk.files.open(path),
            desk.changes.rename(path, "taken.txt"),
            desk.changes.move(path, str(desk.downloads)),
            desk.changes.recycle(path),
        ):
            with pytest.raises(FileProblemError) as problem:
                await attempt
            assert problem.value.code == "not_allowed", way

    assert desk.opened == desk.recycled == []
    assert (desk.outside / "secret.txt").exists()
    assert inside.exists()


async def test_ac2_nothing_is_moved_out_of_the_granted_folders(desk: Desk) -> None:
    mine = desk.put(desk.documents, "mine.txt")
    _winapi.CreateJunction(str(desk.outside), str(desk.documents / "shortcut"))

    for folder in (desk.outside, desk.documents / "shortcut", desk.scouts_own):
        with pytest.raises(FileProblemError) as problem:
            await desk.changes.move(str(mine), str(folder))
        assert problem.value.code == "not_allowed"

    assert mine.exists()


async def test_ac2_a_search_does_not_follow_a_link_out(desk: Desk) -> None:
    ways_out(desk)

    assert (await desk.files.find("secret")).files == ()


async def test_ac2_a_folder_whose_name_only_starts_the_same_is_outside(desk: Desk) -> None:
    (desk.root / "Documents2").mkdir()
    path = desk.put(desk.root / "Documents2", "x.txt")

    with pytest.raises(FileProblemError):
        await desk.files.open(str(path))


async def test_a_change_must_name_where_the_file_really_is(desk: Desk) -> None:
    """The question shows the address that was given. One that leads somewhere
    else, even to an allowed place, would have the user agree to the wrong one."""
    (desk.downloads / "real").mkdir()
    real = desk.put(desk.downloads / "real", "notes.txt")
    _winapi.CreateJunction(str(desk.downloads / "real"), str(desk.documents / "college"))
    roundabout = str(desk.documents / "college" / "notes.txt")

    with pytest.raises(FileProblemError) as problem:
        await desk.changes.recycle(roundabout)
    assert problem.value.code == "not_its_address"

    await desk.files.open(roundabout)
    assert desk.opened == [real]


async def test_choosing_folders_takes_effect_at_once(desk: Desk) -> None:
    path = desk.put(desk.downloads, "resume.pdf")
    desk.folders.choose((str(desk.documents),))

    with pytest.raises(FileProblemError):
        await desk.files.open(str(path))

    desk.folders.choose(())
    assert desk.folders.roots() == ()


def test_the_usual_folders_are_granted_until_the_user_chooses(desk: Desk) -> None:
    folders = GrantedFolders(None, private=(), usual=lambda: (desk.documents, desk.root / "gone"))

    assert folders.roots() == (desk.documents,)


# AC3 and AC4: opening


async def test_ac3_a_file_opens_by_its_address(desk: Desk) -> None:
    path = desk.put(desk.documents, "resume.pdf")

    opened = await desk.files.open(str(path))

    assert (opened.path, desk.opened) == (path, [path])


@pytest.mark.parametrize(
    "name",
    [
        "a.exe", "a.bat", "a.cmd", "a.ps1", "a.vbs", "a.js", "a.msi", "a.lnk", "a.url",
        "a.scr", "a.reg", "a.hta", "a.py", "a.jar", "a.iso", "a.chm", "resume.pdf.EXE",
        "a.settingcontent-ms",
    ],
)  # fmt: skip
async def test_ac4_a_file_that_is_a_program_is_not_opened(desk: Desk, name: str) -> None:
    path = desk.put(desk.downloads, name)

    with pytest.raises(FileProblemError) as problem:
        await desk.files.open(str(path))

    assert problem.value.code == "is_a_program"
    assert desk.opened == []


@pytest.mark.parametrize("name", ["a.pdf", "a.docx", "a.txt", "a.png", "a.mp4", "a.csv", "a.zip"])
def test_ac4_ordinary_files_are_not_programs(name: str) -> None:
    assert not is_program(Path(name))


async def test_a_folder_is_not_a_file(desk: Desk) -> None:
    for attempt in (
        desk.files.open(str(desk.documents)),
        desk.changes.recycle(str(desk.documents)),
    ):
        with pytest.raises(FileProblemError) as problem:
            await attempt
        assert problem.value.code == "not_a_file"


# AC6 and AC7: changing


async def test_ac6_nothing_is_overwritten(desk: Desk) -> None:
    first = desk.put(desk.documents, "a.txt")
    second = desk.put(desk.documents, "b.txt")
    third = desk.put(desk.downloads, "a.txt")

    for attempt in (
        desk.changes.rename(str(first), "b.txt"),
        desk.changes.move(str(first), str(desk.downloads)),
    ):
        with pytest.raises(FileProblemError) as problem:
            await attempt
        assert problem.value.code == "exists"

    assert [path.read_text() for path in (first, second, third)] == ["a.txt", "b.txt", "a.txt"]


async def test_ac7_a_change_says_where_the_file_was_and_is(desk: Desk) -> None:
    path = desk.put(desk.downloads, "scan_0041.pdf")

    renamed = await desk.changes.rename(str(path), "fee receipt.pdf")
    moved = await desk.changes.move(str(renamed.now), str(desk.documents))

    assert (renamed.was, renamed.now) == (path, desk.downloads / "fee receipt.pdf")
    assert (moved.was, moved.now) == (renamed.now, desk.documents / "fee receipt.pdf")
    assert moved.now.read_text() == "scan_0041.pdf"
    assert not path.exists()


async def test_only_the_case_of_a_name_can_be_changed(desk: Desk) -> None:
    path = desk.put(desk.downloads, "notes.txt")

    await desk.changes.rename(str(path), "Notes.txt")

    assert [entry.name for entry in desk.downloads.iterdir()] == ["Notes.txt"]


@pytest.mark.parametrize(
    "name",
    [
        "", " ", ".", "..", "a/b.pdf", "a\\b.pdf", "..\\b.pdf", "C:b.pdf", "b.pdf:hidden",
        "b?.pdf", "b.pdf ", "b.pdf.", "NUL.pdf", "com1.pdf", "b\n.pdf", "b\u202efdp.pdf",
        f"{'b' * 260}.pdf",
    ],
)  # fmt: skip
async def test_a_name_windows_or_the_reader_would_get_wrong_is_refused(
    desk: Desk, name: str
) -> None:
    path = desk.put(desk.downloads, "a.pdf")

    with pytest.raises(FileProblemError) as problem:
        await desk.changes.rename(str(path), name)

    assert problem.value.code == "bad_name"
    assert path.exists()


async def test_a_rename_keeps_the_kind_of_file(desk: Desk) -> None:
    path = desk.put(desk.downloads, "a.pdf")

    for name in ("final report", "a.exe"):
        with pytest.raises(FileProblemError) as problem:
            await desk.changes.rename(str(path), name)
        assert problem.value.code == "other_kind"
        assert ".pdf" in str(problem.value)


async def test_a_file_in_use_is_left_alone_and_said_so(desk: Desk) -> None:
    path = desk.put(desk.downloads, "a.pdf")

    with path.open(), pytest.raises(FileProblemError) as problem:
        await desk.changes.rename(str(path), "b.pdf")

    assert problem.value.code == "in_use"
    assert path.exists()


# AC5, AC6 and AC9: what is said before the user is asked


async def test_a_call_that_cannot_work_is_known_before_asking(desk: Desk) -> None:
    path = str(desk.put(desk.documents, "a.pdf"))
    desk.put(desk.documents, "b.pdf")
    desk.put(desk.downloads, "a.pdf")
    program = str(desk.put(desk.downloads, "a.exe"))

    async def objection(arguments: dict[str, str], *, changes: bool = True) -> str | None:
        return await desk.files.objection(arguments, changes=changes)

    assert "already" in str(await objection({"path": path, "new_name": "b.pdf"}))
    assert "already" in str(await objection({"path": path, "folder": str(desk.downloads)}))
    assert await objection({"path": str(desk.outside / "secret.txt")})
    assert await objection({"path": program}, changes=False)
    assert await objection({"path": "resume"}, changes=False), "a question shows the address"
    assert await objection({"path": path, "new_name": "c.pdf"}) is None
    assert await objection({"path": path, "folder": str(desk.scouts_own.parent)})
    assert await objection({"path": path}) is None
    assert await objection({"path": path}, changes=False) is None


# AC9: the Recycle Bin


async def test_ac9_a_file_that_cannot_be_recycled_stays(desk: Desk) -> None:
    path = desk.put(desk.downloads, "a.pdf")

    def refuse(_path: Path) -> None:
        raise FileProblemError("not_recycled", "Windows cannot recycle that file, so I left it.")

    with pytest.raises(FileProblemError) as problem:
        await WindowsFileChanges(desk.folders, recycler=refuse).recycle(str(path))

    assert problem.value.code == "not_recycled"
    assert path.exists()


async def test_ac9_a_file_is_recycled_by_its_real_address(desk: Desk) -> None:
    path = desk.put(desk.downloads, "a.pdf")

    assert await desk.changes.recycle(str(path)) == path
    assert desk.recycled == [path]


GIGABYTE = 1024**3
BIN = {"MaxCapacity": 4096, "NukeOnDelete": 0}


@pytest.mark.parametrize(
    ("size", "volume", "policies", "certain"),
    [
        (GIGABYTE, BIN, {}, True),
        (2 * GIGABYTE, BIN, {}, True),
        (2 * GIGABYTE + 1, BIN, {}, False),
        (8000 * GIGABYTE, BIN, {}, False),
        (1, {**BIN, "NukeOnDelete": 1}, {}, False),
        (1, {}, {}, False),
        (1, {"MaxCapacity": 4096}, {}, False),
        (1, BIN, {"NoRecycleFiles": 1}, False),
        (1, BIN, {"RecycleBinSize": 1}, False),
    ],
)
def test_ac9_a_file_is_recycled_only_when_the_bin_is_certain_to_take_it(
    size: int, volume: dict[str, object], policies: dict[str, object], certain: bool
) -> None:
    """Windows says it will recycle a file larger than the bin, and destroys it."""
    assert has_room(size, volume, policies) is certain


def test_ac9_windows_is_not_even_asked_about_a_file_that_may_not_fit(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, machine_guard: MachineGuard
) -> None:
    """Without the check this reaches the shell, and the guard fails the test."""
    path = desk.put(desk.downloads, "film.mkv")
    monkeypatch.setattr("scout.capabilities.recycle._fits", lambda _path: False)

    with pytest.raises(NotRecycledError):
        recycle(path)

    assert machine_guard.attempts == []
    assert path.exists()


async def test_ac9_a_file_that_fits_is_handed_to_windows(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, machine_guard: MachineGuard
) -> None:
    path = desk.put(desk.downloads, "a.pdf")
    monkeypatch.setattr("scout.capabilities.recycle._fits", lambda _path: True)

    with pytest.raises(TouchedTheMachineError):
        await WindowsFileChanges(desk.folders).recycle(str(path))

    assert machine_guard.taken() == ["changed files through the shell"]
    assert path.exists()
