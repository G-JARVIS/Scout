"""The `files` plugin: find, open, rename, move and recycle (T3.9).

`F19-files.md` §4. Where Scout may go is the core's `files` capability, which
exists once and is reviewed once. What is here is what the user hears, and that
is a name and a folder: a full address goes to the brain as `DETAIL`, because
the next step needs it and nobody wants it read aloud.
"""

from __future__ import annotations

import ntpath
from collections.abc import Sequence

from scout.sdk import DETAIL, Context, FileLine, FileProblemError, Result


async def find_files(ctx: Context, query: str, folder: str | None = None) -> Result:
    """Find files by words in their name, newest first."""
    try:
        found = await ctx.files.find(query, folder)
    except FileProblemError as problem:
        return Result.failed(str(problem), code=problem.code)

    folders = await ctx.files.folders()
    where = "Folders you may use:\n" + "\n".join(str(path) for path in folders)
    unfinished = "" if found.finished else " I ran out of time, so there may be more."
    if not found.files:
        names = ", ".join(path.name for path in folders) or "any folder you have chosen"
        return Result.ok(
            f"I found no file called {query} in {folder or names}.{unfinished}",
            count=0,
            **{DETAIL: where},
        )
    count = f"{found.total} {'file' if found.total == 1 else 'files'}"
    newest = f", the newest {len(found.files)} being" if found.total > len(found.files) else ""
    return Result.ok(
        f"I found {count}{newest}: {_listed(found.files)}.{unfinished}",
        count=found.total,
        **{DETAIL: f"{_addresses(found.files)}\n{where}"},
    )


async def open_file(ctx: Context, path: str) -> Result:
    """Open one file with the program Windows has for it."""
    try:
        if not ntpath.isabs(path):
            found = await ctx.files.find(path)
            if not found.files:
                return Result.failed(f"I found no file called {path}.", code="missing")
            if found.total > 1 or not found.finished:
                # F19 §4.3: several are read back and Scout asks which.
                return Result.failed(
                    f"I found {found.total}: {_listed(found.files)}. Which one?",
                    code="several",
                    **{DETAIL: _addresses(found.files)},
                )
            path = str(found.files[0].path)
        opened = await ctx.files.open(path)
    except FileProblemError as problem:
        return Result.failed(str(problem), code=problem.code)
    return Result.ok(f"Opening {opened.path.name}")


async def rename_file(ctx: Context, path: str, new_name: str) -> Result:
    """Rename one file, keeping it where it is."""
    try:
        changed = await ctx.file_changes.rename(path, new_name)
    except FileProblemError as problem:
        return Result.failed(str(problem), code=problem.code)
    return Result.reversible(
        f"{changed.was.name} is now {changed.now.name}",
        undo={"path": str(changed.now), "new_name": changed.was.name},
    )


async def move_file(ctx: Context, path: str, folder: str) -> Result:
    """Move one file to another folder."""
    try:
        changed = await ctx.file_changes.move(path, folder)
    except FileProblemError as problem:
        return Result.failed(str(problem), code=problem.code)
    return Result.reversible(
        f"{changed.now.name} is in {changed.now.parent.name} now",
        undo={"path": str(changed.now), "folder": str(changed.was.parent)},
    )


async def delete_file(ctx: Context, path: str) -> Result:
    """Put one file in the Recycle Bin."""
    try:
        gone = await ctx.file_changes.recycle(path)
    except FileProblemError as problem:
        return Result.failed(str(problem), code=problem.code)
    return Result.ok(f"{gone.name} is in the Recycle Bin")


def _listed(files: Sequence[FileLine]) -> str:
    return "; ".join(f"{file.path.name} in {file.folder}" for file in files)


def _addresses(files: Sequence[FileLine]) -> str:
    return "Full paths:\n" + "\n".join(str(file.path) for file in files)
