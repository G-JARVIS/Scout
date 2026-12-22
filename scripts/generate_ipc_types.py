"""Generate the shell's IPC types from the core's models (T0.14).

`05-ipc-protocol.md` leaves one question open: are the TypeScript types
generated from the Pydantic models or written by hand? This script is the
answer. The models are the protocol; the TypeScript is a build artefact that
happens to be committed, and CI runs ``--check`` so the two cannot drift.

Written against the models directly rather than their JSON Schema. JSON Schema
would need a converter dependency and would turn every ``Literal`` into a
``$ref`` chain; walking the annotations gives a flat, readable file and fails
loudly on a type it does not know, instead of emitting ``any``.

Usage:
    python scripts/generate_ipc_types.py           # write the file
    python scripts/generate_ipc_types.py --check    # fail if it is stale
"""

from __future__ import annotations

import argparse
import sys
import types
import typing
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Union, get_args, get_origin
from uuid import UUID

from pydantic import BaseModel
from pydantic.fields import FieldInfo

from scout.ipc import messages as message_module
from scout.ipc import protocol as protocol_module
from scout.ipc.messages import MESSAGES
from scout.ipc.protocol import PROTOCOL_VERSION, CloseCode

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
OUTPUT = REPOSITORY_ROOT / "desktop" / "src" / "ipc" / "generated.ts"

HEADER = """// Generated from the core's Pydantic models. Do not edit.
//
// Source: core/src/scout/ipc/messages.py
// Regenerate: python scripts/generate_ipc_types.py
// CI runs `--check` and fails if this file is out of date.
//
// Field names are the wire names: snake_case on both sides, unchanged.
"""


class UnsupportedTypeError(TypeError):
    """A field uses a type the generator does not know how to emit."""


def _literal_union(annotation: object) -> str:
    return " | ".join(f'"{value}"' for value in get_args(annotation))


def _type_script_type(
    annotation: Any,
    *,
    model_names: dict[type[BaseModel], str],
    named: dict[Any, str] | None = None,
) -> str:
    """Translate one annotation.

    Raises:
        UnsupportedTypeError: The annotation is not one the protocol uses. The
            generator refuses rather than falling back to ``any``: a silent
            ``any`` in the shell is a validation hole.
    """
    # A shared enumeration is emitted once as a named type and referred to by
    # name everywhere else: the shell writes `OrbState`, not a seven-way union
    # repeated in four interfaces.
    if named:
        for alias, alias_name in named.items():
            if annotation == alias:
                return alias_name

    if annotation is Any:
        return "unknown"
    if annotation in (str, UUID, datetime):
        # UUIDs and timestamps cross the wire as strings.
        return "string"
    if annotation in (int, float):
        return "number"
    if annotation is bool:
        return "boolean"
    if annotation is type(None):
        return "null"

    origin = get_origin(annotation)

    if origin is Literal:
        return _literal_union(annotation)

    if origin is typing.Annotated:
        return _type_script_type(get_args(annotation)[0], model_names=model_names, named=named)

    if origin in (Union, types.UnionType):
        parts = [
            _type_script_type(argument, model_names=model_names, named=named)
            for argument in get_args(annotation)
        ]
        return " | ".join(dict.fromkeys(parts))

    if origin in (list, tuple):
        inner = _type_script_type(get_args(annotation)[0], model_names=model_names, named=named)
        return f"({inner})[]" if " " in inner else f"{inner}[]"

    if origin is dict:
        value = _type_script_type(get_args(annotation)[1], model_names=model_names, named=named)
        return f"Record<string, {value}>"

    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return model_names[annotation]

    raise UnsupportedTypeError(
        f"{annotation!r} has no TypeScript form here. Add one to "
        "scripts/generate_ipc_types.py rather than loosening the type."
    )


def _description(field: FieldInfo) -> str:
    return f"  /** {field.description} */\n" if field.description else ""


def _interface(
    model: type[BaseModel],
    name: str,
    model_names: dict[type[BaseModel], str],
    named: dict[Any, str],
) -> str:
    lines = [f"export interface {name} {{"]
    for field_name, field in model.model_fields.items():
        annotation = field.annotation
        rendered = _type_script_type(annotation, model_names=model_names, named=named)
        # A field that may be null is written `x: T | null`, not `x?: T`: the
        # core always sends the key, and an absent key is a different mistake
        # from a null value.
        lines.append(f"{_description(field)}  {field_name}: {rendered};")
    lines.append("}")
    if len(lines) == 2:  # noqa: PLR2004 - an interface with no fields
        return f"export type {name} = Record<string, never>;"
    return "\n".join(lines)


def _collect_payload_models(
    messages: tuple[type[BaseModel], ...],
) -> dict[type[BaseModel], str]:
    """Every model reachable from a payload, named as its class is named."""
    found: dict[type[BaseModel], str] = {}

    def walk(model: type[BaseModel]) -> None:
        if model in found:
            return
        found[model] = model.__name__
        for field in model.model_fields.values():
            stack: list[Any] = [field.annotation]
            while stack:
                annotation = stack.pop()
                if isinstance(annotation, type) and issubclass(annotation, BaseModel):
                    walk(annotation)
                else:
                    stack.extend(get_args(annotation))

    for message in messages:
        payload = message.model_fields["payload"].annotation
        if isinstance(payload, type) and issubclass(payload, BaseModel):
            walk(payload)

    return found


def render() -> str:
    """Build the whole file as text."""
    payload_models = _collect_payload_models(MESSAGES)

    # The aliases both modules define: each becomes one named TypeScript type.
    named: dict[Any, str] = {}
    for module in (protocol_module, message_module):
        for alias_name in vars(module):
            alias = getattr(module, alias_name, None)
            if get_origin(alias) is Literal and alias_name[:1].isupper():
                named.setdefault(alias, alias_name)

    parts: list[str] = [
        HEADER,
        f'export const PROTOCOL_VERSION = "{PROTOCOL_VERSION}";\n',
        "export const CLOSE_CODES = {",
        *(f"  {code.name}: {code.value}," for code in CloseCode),
        "} as const;\n",
        "export interface EnvelopeBase {",
        "  protocol: string;",
        "  /** UUID */",
        "  id: string;",
        "  /** ISO 8601 UTC, millisecond precision */",
        "  ts: string;",
        "  /** The id this message answers, for request/response pairs */",
        "  corr_id: string | null;",
        "}\n",
    ]

    for alias, alias_name in named.items():
        parts.append(f"export type {alias_name} = {_literal_union(alias)};\n")

    for model, name in payload_models.items():
        parts.append(_interface(model, name, payload_models, named) + "\n")

    for message in MESSAGES:
        type_name = get_args(message.model_fields["type"].annotation)[0]
        payload = message.model_fields["payload"].annotation
        payload_name = _type_script_type(payload, model_names=payload_models, named=named)
        parts.append(
            f"export interface {message.__name__}Message extends EnvelopeBase {{\n"
            f'  type: "{type_name}";\n'
            f"  payload: {payload_name};\n"
            f"}}\n"
        )

    for direction, union_name in (("to_core", "ToCoreMessage"), ("to_shell", "ToShellMessage")):
        members = [
            f"  | {message.__name__}Message"
            for message in MESSAGES
            if message.direction == direction
        ]
        parts.append(f"export type {union_name} =\n" + "\n".join(members) + ";\n")

    parts.append("export type Message = ToCoreMessage | ToShellMessage;\n")
    parts.append('export type MessageType = Message["type"];\n')

    return "\n".join(parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit non-zero if the committed file is not what this script produces.",
    )
    arguments = parser.parse_args(argv)

    generated = render()

    if arguments.check:
        if not OUTPUT.is_file():
            print(f"{OUTPUT} is missing. Run python scripts/generate_ipc_types.py", file=sys.stderr)
            return 1
        if OUTPUT.read_text(encoding="utf-8") != generated:
            print(
                f"{OUTPUT.relative_to(REPOSITORY_ROOT)} is out of date with the core's models.\n"
                "Run python scripts/generate_ipc_types.py and commit the result.",
                file=sys.stderr,
            )
            return 1
        print(f"{OUTPUT.relative_to(REPOSITORY_ROOT)} matches the models")
        return 0

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(generated, encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT.relative_to(REPOSITORY_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
