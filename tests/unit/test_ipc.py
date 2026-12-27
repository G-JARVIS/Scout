"""Tests for the IPC models and the generated types (T0.14).

The protocol's promise is "typed JSON validated on both sides", so these tests
are about what the core *refuses*: an unknown type, an extra field, a frame from
the wrong direction, an oversized frame. A protocol that accepts a little more
than it documents is a protocol nobody can reason about.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import get_args
from uuid import uuid4

import pytest

from scout.ipc import MESSAGES, CloseCode, MessageError, parse_frame, protocol_major
from scout.ipc.messages import (
    ConfirmationRequested,
    ConfirmationRequestedPayload,
    Hello,
    HelloPayload,
    StateChanged,
    ToCoreMessage,
    ToShellMessage,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
SPEC = REPOSITORY_ROOT / "docs" / "specs" / "05-ipc-protocol.md"
GENERATED = REPOSITORY_ROOT / "desktop" / "src" / "ipc" / "generated.ts"

TOKEN = "9f3c" * 16


def hello_frame(**overrides: object) -> str:
    payload = {"token": TOKEN, "client": "desktop-shell", "client_version": "0.1.0"}
    frame = {
        "protocol": "1.0",
        "id": str(uuid4()),
        "ts": "2026-12-21T09:14:00.100Z",
        "type": "hello",
        "corr_id": None,
        "payload": payload,
        **overrides,
    }
    return json.dumps(frame)


# The envelope


def test_a_valid_frame_parses() -> None:
    message = parse_frame(hello_frame())

    assert isinstance(message, Hello)
    assert message.payload.client == "desktop-shell"


def test_an_unknown_type_is_refused() -> None:
    with pytest.raises(MessageError):
        parse_frame(hello_frame(type="hello.please"))


def test_an_extra_field_is_refused() -> None:
    """An unknown field is a version mismatch or an injection; not a maybe."""
    frame = json.loads(hello_frame())
    frame["payload"]["admin"] = True

    with pytest.raises(MessageError):
        parse_frame(json.dumps(frame))


def test_a_frame_for_the_other_side_is_refused() -> None:
    """The core accepts shell messages only, by type rather than by content."""
    shell_bound = json.dumps(
        {
            "protocol": "1.0",
            "id": str(uuid4()),
            "ts": "2026-12-21T09:14:00.100Z",
            "type": "state.changed",
            "corr_id": None,
            "payload": {"state": "idle", "session_id": None, "level": None},
        }
    )

    assert isinstance(parse_frame(shell_bound, expect="to_shell"), StateChanged)
    with pytest.raises(MessageError):
        parse_frame(shell_bound, expect="to_core")


def test_an_oversized_frame_is_refused_before_parsing() -> None:
    with pytest.raises(MessageError, match="larger than"):
        parse_frame("x" * (1024 * 1024 + 1))


def test_malformed_json_is_refused() -> None:
    with pytest.raises(MessageError, match="valid UTF-8 JSON"):
        parse_frame("{not json")


def test_a_bare_array_is_refused() -> None:
    with pytest.raises(MessageError, match="JSON object"):
        parse_frame("[]")


def test_the_rejection_never_echoes_the_frame() -> None:
    """A rejected frame may hold a token; the error must not carry it back."""
    frame = json.loads(hello_frame())
    frame["payload"]["token"] = "deadbeef" * 8
    frame["payload"]["surprise"] = 1

    with pytest.raises(MessageError) as caught:
        parse_frame(json.dumps(frame))

    assert "deadbeef" not in str(caught.value)


# Field rules


def test_a_short_token_is_refused() -> None:
    with pytest.raises(MessageError):
        parse_frame(
            json.dumps(
                {
                    "protocol": "1.0",
                    "id": str(uuid4()),
                    "ts": "2026-12-21T09:14:00.100Z",
                    "type": "hello",
                    "corr_id": None,
                    "payload": {"token": "abc", "client": "desktop-shell", "client_version": "0.1"},
                }
            )
        )


def test_a_confirmation_for_a_forbidden_tier_is_refused() -> None:
    """T4 is refused outright, never confirmed. T0 and T1 usually run without
    asking, and may be asked about in a turn that read something (ADR 0010)."""
    for tier in (-1, 4):
        with pytest.raises(ValueError, match="risk_tier"):
            ConfirmationRequestedPayload(
                confirmation_id=uuid4(),
                command_id=uuid4(),
                plugin_id="files",
                tool="move",
                summary="Move 3 files",
                risk_tier=tier,
                accepts=["click"],
                args_preview={},
                untrusted=True,
                reason=None,
            )


def test_a_confirmation_must_accept_at_least_one_kind() -> None:
    with pytest.raises(ValueError, match="accepts"):
        ConfirmationRequestedPayload(
            confirmation_id=uuid4(),
            command_id=uuid4(),
            plugin_id="files",
            tool="move",
            summary="Move 3 files",
            risk_tier=2,
            accepts=[],
            args_preview={},
            untrusted=False,
            reason=None,
        )


def test_payloads_are_frozen() -> None:
    payload = HelloPayload(token=TOKEN, client="desktop-shell", client_version="0.1.0")

    with pytest.raises(ValueError, match="frozen"):
        payload.token = "something else"


def test_a_frame_serialises_to_the_shape_in_the_spec() -> None:
    message = ConfirmationRequested(
        payload=ConfirmationRequestedPayload(
            confirmation_id=uuid4(),
            command_id=uuid4(),
            plugin_id="files",
            tool="move",
            summary="Move 3 files to D:\\Archive",
            risk_tier=2,
            accepts=["click", "voice"],
            args_preview={"count": 3, "destination": "D:\\Archive"},
            untrusted=True,
            reason="this turn read web, so a T2 action needs a click",
        )
    )

    dumped = message.model_dump(mode="json")

    assert set(dumped) == {"protocol", "id", "ts", "type", "corr_id", "payload"}
    assert dumped["type"] == "confirmation.requested"
    assert dumped["protocol"] == "1.0"


def test_protocol_major_rejects_nonsense() -> None:
    assert protocol_major("1.0") == 1
    assert protocol_major("12.7") == 12

    for bad in ("1", "1.x", "", "one.zero"):
        with pytest.raises(ValueError, match="protocol version"):
            protocol_major(bad)


def test_close_codes_are_the_ones_in_the_spec() -> None:
    assert [code.value for code in CloseCode] == [4401, 4408, 4409, 4413, 4426, 1001]
    assert CloseCode.BAD_TOKEN.value == 4401
    assert CloseCode.FRAME_TOO_LARGE.value == 4413


# The spec and the generated types


def test_every_message_in_the_spec_index_has_a_model() -> None:
    """The index in section 11 is the list; nothing may be quietly missing."""
    index = SPEC.read_text(encoding="utf-8").split("## 11. Message index")[1]
    in_spec = set(re.findall(r"`([a-z]+(?:\.[a-z._]+)*)`", index.split("## Open questions")[0]))
    modelled = {str(message.model_fields["type"].default) for message in MESSAGES}

    assert in_spec <= modelled, f"in the spec but not modelled: {sorted(in_spec - modelled)}"
    assert modelled <= in_spec, f"modelled but not in the spec: {sorted(modelled - in_spec)}"


def test_every_frame_the_core_can_name_is_in_the_list() -> None:
    """One left out is in no generated type, and nothing else would notice."""
    in_the_union = {
        frame for side in (ToCoreMessage, ToShellMessage) for frame in get_args(get_args(side)[0])
    }
    assert in_the_union == set(MESSAGES)


def test_every_message_declares_a_direction() -> None:
    for message in MESSAGES:
        assert message.direction in {"to_core", "to_shell"}


def test_the_generated_types_are_up_to_date() -> None:
    """The check CI runs, run here too: a stale file fails the suite."""
    result = subprocess.run(  # noqa: S603 - fixed argument list, no shell
        [sys.executable, str(REPOSITORY_ROOT / "scripts" / "generate_ipc_types.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
        cwd=REPOSITORY_ROOT,
    )

    assert result.returncode == 0, result.stdout + result.stderr


def test_the_generated_file_covers_every_message() -> None:
    generated = GENERATED.read_text(encoding="utf-8")

    for message in MESSAGES:
        assert f"export interface {message.__name__}Message" in generated
