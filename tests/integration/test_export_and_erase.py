"""Taking everything out, and taking everything away (T2.72).

`04-security-privacy.md` §6 promises both in one step. These run the core the
way the shell does -- `main`, its real folders, a real socket -- because what
"delete everything" leaves behind is mostly not in the tables: a copy of the
database from before an upgrade, the logs, a screenshot, a key.
"""

from __future__ import annotations

import asyncio
import json
import zipfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from websockets.asyncio.client import ClientConnection, connect

from scout.config import secret_exists, secret_ref_for, write_secret
from scout.config.paths import AppPaths, app_paths
from scout.ipc import Frame
from scout.ipc.messages import (
    DataErase,
    DataErasePayload,
    DataExport,
    DataExportPayload,
    Hello,
    HelloPayload,
)
from scout.main import main
from scout.store import DATABASE_KEY_REF, DatabaseError, Store, open_store
from scout.store.audit_head import read_head
from scout.store.models import Memory, Message
from scout.store.records import record_action, record_command, start_session, verify_chain

pytestmark = pytest.mark.usefixtures("machine")

TOKEN = "0" * 64
CANARY = "canary-7431"
GROQ = secret_ref_for("provider", "groq")


@pytest.fixture
def paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AppPaths:
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("SCOUT_IPC_TOKEN", TOKEN)
    monkeypatch.setattr("scout.models.missing", list)
    monkeypatch.setattr("scout.main._exports_dir", lambda: tmp_path / "Downloads")
    found = app_paths()
    found.create()
    return found


@pytest.fixture
def lived_in(paths: AppPaths) -> AppPaths:
    """A profile somebody has used: something in every place Scout writes."""
    now = datetime.now(UTC)
    with open_store() as connection:
        store = Store(connection)
        for age, text in ((timedelta(days=2), "an old line"), (timedelta(minutes=5), CANARY)):
            session = start_session(connection, channel="voice")
            command = record_command(
                connection, session_id=session, transcript=text, route="rule", status="ok"
            )
            quiet = record_command(
                connection, session_id=session, transcript=text, route="rule", status="ok"
            )
            connection.execute(
                "UPDATE commands SET created_at = ? WHERE id IN (?, ?)",
                ((now - age).isoformat(), command, quiet),
            )
            record_action(
                connection,
                command_id=command,
                plugin_id="system",
                tool="set_volume",
                arguments={"percent": 20},
                params={"percent": {"type": "integer"}},
                risk_tier=1,
                confirmation="none",
                status="ok",
            )
            store.messages.add(
                Message(
                    id=text, session_id=session, role="user", content=text, created_at=now - age
                )
            )
            store.memories.add(
                Memory(id=str(uuid4()), kind="fact", content=text, created_at=now - age)
            )
    (paths.data_dir / "scout.20261201T000000Z.bak").write_text(CANARY, encoding="utf-8")
    (paths.cache_dir / "shot.png").write_text(CANARY, encoding="utf-8")
    (paths.logs_dir / "scout.log.2026-12-20").write_text(CANARY, encoding="utf-8")
    write_secret(GROQ, "gsk-test")
    return paths


@asynccontextmanager
async def a_core(
    capsys: pytest.CaptureFixture[str],
) -> AsyncIterator[tuple[ClientConnection, asyncio.Task[int]]]:
    """`main`, listening, with the shell connected to it."""
    core = asyncio.ensure_future(main([]))
    port = None
    async with asyncio.timeout(20):
        while port is None:
            assert not core.done(), "the core stopped before it was listening"
            await asyncio.sleep(0.02)
            for line in capsys.readouterr().out.splitlines():
                if line.startswith("SCOUT_IPC_PORT="):
                    port = int(line.partition("=")[2])
    try:
        async with connect(f"ws://127.0.0.1:{port}/ipc") as client:
            hello = HelloPayload(token=TOKEN, client="desktop-shell", client_version="0")
            await client.send(Hello(payload=hello).model_dump_json())
            yield client, core
    finally:
        core.cancel()
        await asyncio.gather(core, return_exceptions=True)


async def ask(client: ClientConnection, frame: Frame, answer: str) -> dict[str, Any]:
    await client.send(frame.model_dump_json())
    async with asyncio.timeout(20):
        while True:
            heard = json.loads(await client.recv())
            if heard["type"] in {answer, "error"}:
                assert heard["type"] == answer, heard
                return dict(heard["payload"])


def erase(scope: str, **more: Any) -> DataErase:
    return DataErase(
        payload=DataErasePayload.model_validate({"scope": scope, "confirm_text": "DELETE", **more})
    )


def everything_under(folder: Path) -> str:
    return "\n".join(
        path.read_bytes().decode("utf-8", errors="replace")
        for path in folder.rglob("*")
        if path.is_file()
    )


async def test_the_export_holds_everything_and_says_where_it_is(
    lived_in: AppPaths, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    async with a_core(capsys) as (client, _):
        ready = await ask(
            client, DataExport(payload=DataExportPayload(scope="all")), "data.export.ready"
        )

    path = Path(ready["path"])
    assert path.parent == tmp_path / "Downloads"
    with zipfile.ZipFile(path) as archive:
        assert CANARY in archive.read("tables/messages.json").decode()


async def test_erasing_everything_leaves_nothing_behind(
    lived_in: AppPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    async with a_core(capsys) as (client, core):
        erased = await ask(client, erase("all", keys=True), "data.erased")
        async with asyncio.timeout(20):
            await client.wait_closed()
            assert await core == 0, "it stops, and the shell starts a new one"

    assert erased == {"scope": "all", "left": []}
    assert list(lived_in.data_dir.iterdir()) == []
    assert list(lived_in.cache_dir.iterdir()) == []
    assert list(lived_in.logs_dir.iterdir()) == []
    assert CANARY not in everything_under(lived_in.local)
    assert not secret_exists(GROQ)
    assert not secret_exists(DATABASE_KEY_REF), "what is left on the disk cannot be read either"
    assert read_head() is None

    # And the next start is a first start.
    with open_store() as connection:
        assert Store(connection).messages.count() == 0
        assert Store(connection).modes.count() > 0
        assert verify_chain(connection) == []


async def test_the_provider_keys_go_only_when_the_user_says_so(
    lived_in: AppPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    async with a_core(capsys) as (client, _):
        await ask(client, erase("all"), "data.erased")

    assert secret_exists(GROQ)


async def test_erasing_the_last_hour_leaves_the_rest(
    lived_in: AppPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    async with a_core(capsys) as (client, _):
        await ask(client, erase("last_hour"), "data.erased")

    with open_store() as connection:
        store = Store(connection)
        assert [row.content for row in store.messages.all()] == ["an old line"]
        assert [row.content for row in store.memories.all()] == ["an old line"]
        said = sorted(row.transcript for row in store.commands.all())
        # The command an audit row points at stays, without what was said.
        assert said.count("an old line") == 2
        assert CANARY not in "".join(said)
        assert store.actions.count() == 2, "what Scout did is still on record"
        assert verify_chain(connection) == []


async def test_erasing_the_memories_leaves_the_rest(
    lived_in: AppPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    async with a_core(capsys) as (client, _):
        await ask(client, erase("memories"), "data.erased")

    with open_store() as connection:
        assert Store(connection).memories.count() == 0
        assert Store(connection).messages.count() == 2


@pytest.mark.parametrize("typed", ["delete", "yes", ""])
async def test_nothing_goes_without_the_word(
    lived_in: AppPaths, capsys: pytest.CaptureFixture[str], typed: str
) -> None:
    async with a_core(capsys) as (client, _):
        frame = json.loads(erase("all").model_dump_json())
        frame["payload"]["confirm_text"] = typed
        await client.send(json.dumps(frame))
        await ask(client, DataExport(payload=DataExportPayload(scope="all")), "data.export.ready")

    with open_store() as connection:
        assert Store(connection).messages.count() == 2


async def test_a_delete_that_failed_says_so(
    lived_in: AppPaths, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def locked(*_: object, **__: object) -> None:
        raise DatabaseError("database is locked")

    monkeypatch.setattr("scout.main.delete_all", locked)
    async with a_core(capsys) as (client, core):
        problem = await ask(client, erase("all"), "error")
        assert "Not everything" in problem["message"]
        await ask(client, DataExport(payload=DataExportPayload(scope="all")), "data.export.ready")
        assert not core.done(), "and it carries on, with what it has"
