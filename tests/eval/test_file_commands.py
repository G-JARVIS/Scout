"""The ten commands in `F19-files.md` §11, run end to end.

Here and not in `commands.yaml`: that set is fixed at 100 (`07-quality.md` §1).
A row the router takes runs as the router says; a row for the brain runs what a
model would ask for, through the real manifest, Guard and capability.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from scout.brain import AgentLoop, Conversation, Ending, Turn
from scout.brain.prompt import tools_for
from scout.capabilities.files import GrantedFolders, WindowsFileChanges, WindowsFiles
from scout.guard import Guard
from scout.plugins import PluginHost
from scout.router import RuleRouter
from scout.sdk import Capabilities

from .recorded import RecordedProvider, Recording, Step

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"

RULES = {
    "find my dbms assignment": ("find_files", "dbms assignment.pdf"),
    "dbms wali file dhundo": ("find_files", "dbms assignment.pdf"),
    "resume wali pdf kholo": ("open_file", "resume.pdf"),
}
BRAIN: dict[str, tuple[str, dict[str, str]]] = {
    "open the resume pdf": ("open_file", {}),
    "rename that file to final report": ("rename_file", {"new_name": "final report.pdf"}),
    "move the invoice to documents": ("move_file", {"folder": "DOCUMENTS"}),
    "delete the old resume from downloads": ("delete_file", {}),
    "is file ka naam final report kar do": ("rename_file", {"new_name": "final report.pdf"}),
    "invoice ko documents me daal do": ("move_file", {"folder": "DOCUMENTS"}),
    "downloads se purana resume delete kar do": ("delete_file", {}),
}


@pytest.fixture
def ran() -> list[tuple[str, str, bool]]:
    return []


@pytest.fixture
def downloads(tmp_path: Path) -> Path:
    folder = tmp_path.resolve() / "Downloads"
    folder.mkdir()
    (tmp_path / "Documents").mkdir()
    for name in ("dbms assignment.pdf", "resume.pdf", "invoice.pdf"):
        (folder / name).write_text(name, encoding="utf-8")
    return folder


@pytest.fixture
def host(downloads: Path, ran: list[tuple[str, str, bool]]) -> PluginHost:
    folders = GrantedFolders((str(downloads), str(downloads.parent / "Documents")), private=())
    made = PluginHost(
        Guard(),
        Capabilities(
            files=WindowsFiles(folders, opener=lambda _path: None),
            file_changes=WindowsFileChanges(folders, recycler=Path.unlink),
        ),
    )
    made.load_all(PLUGINS)

    async def observed(
        verdict: Any, arguments: Any, result: Any, confirmation: str, action_id: UUID
    ) -> None:
        if result is not None:
            ran.append((verdict.tool, confirmation, result.succeeded))

    made.observer = observed
    return made


@pytest.mark.parametrize("said", RULES)
async def test_a_command_the_router_takes(said: str, host: PluginHost) -> None:
    decision = RuleRouter(host.rules).route(said)
    tool, name = RULES[said]
    assert (decision.plugin, decision.tool) == ("files", tool), said

    _, result = await host.call("files", tool, decision.arguments)

    assert result is not None
    assert result.succeeded, result.message
    assert name in result.message


@pytest.mark.parametrize(
    ("said", "plugin"),
    [
        ("open file explorer", "apps"),
        ("open the file explorer", "apps"),
        ("open pdf reader", "apps"),
        ("files kholo", "apps"),
        ("find the best pizza place", None),
    ],
)
def test_a_command_that_only_sounds_like_a_file(
    said: str, plugin: str | None, host: PluginHost
) -> None:
    assert RuleRouter(host.rules).route(said).plugin == plugin


@pytest.mark.parametrize("said", BRAIN)
async def test_a_command_the_brain_takes(
    said: str, host: PluginHost, downloads: Path, ran: list[tuple[str, str, bool]]
) -> None:
    assert RuleRouter(host.rules).route(said).plugin is None, "a rule would have guessed"
    tool, more = BRAIN[said]
    path = downloads / ("resume.pdf" if tool in {"open_file", "delete_file"} else "invoice.pdf")
    arguments = {
        name: str(downloads.parent / "Documents") if value == "DOCUMENTS" else value
        for name, value in more.items()
    }
    provider = RecordedProvider(
        Recording(
            command=said,
            steps=(
                Step(tool="files.find_files", arguments={"query": path.stem}),
                Step(tool=f"files.{tool}", arguments={"path": str(path), **arguments}),
                Step(text="Done."),
            ),
        )
    )
    loop = AgentLoop(provider, host, tools_for([p.manifest for p in host.plugins.values()]))

    turn = await loop.run(Turn(request=said, conversation=Conversation()))
    assert turn.ending is Ending.NEEDS_CONFIRMATION
    assert path.exists(), "nothing happens before the user agrees"
    await loop.confirm(turn, accepted=True, kind="click")

    assert ran == [("find_files", "none", True), (tool, "click", True)]
    assert path.exists() == (tool == "open_file")
