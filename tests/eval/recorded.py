"""The provider the evaluation suite runs against (T2.23).

`07-quality.md` §1 asks for two runs of the same golden set: one in CI "against
recorded responses -- deterministic, no API key needed", and one nightly
against the real provider. The workflows have passed `SCOUT_EVAL_MODE` since
T0.6 and nothing read it, so until now the suite only checked routing -- which
says nothing at all about the 48 commands the set expects the brain to answer.

What a recording is, and what it is not:

- It is **the provider's half of one command**: the steps a model took, as the
  adapter would have yielded them. Scout's half -- the Guard's tier, the
  confirmation, the argument validation, the tool actually running -- is what
  the recorded run checks, and a hand-written recording checks it honestly.
- It is **not** evidence that a model would really answer that way. That is the
  nightly live run's job (`nightly-eval.yml`), and it is why a row whose
  recording is wrong about the model shows up there rather than here.

So a recorded failure means Scout changed; a live failure means the model did.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Literal

import yaml

from scout.brain import Chunk, ChunkKind, Conversation, ToolRequest, ToolSchema, Usage

__all__ = ["MODE", "RECORDINGS", "RecordedProvider", "Recording", "Step", "mode", "recordings"]

RECORDINGS: Final = Path(__file__).resolve().parent / "recordings.yaml"

Mode = Literal["recorded", "live"]


def mode() -> Mode:
    """Which half of §1 this run is. Recorded unless the workflow says live."""
    asked = os.environ.get("SCOUT_EVAL_MODE", "recorded").strip().lower()
    return "live" if asked == "live" else "recorded"


MODE: Final[Mode] = mode()


@dataclass(frozen=True, slots=True)
class Step:
    """One turn of the model: a tool call, or the sentence it finished with."""

    tool: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    text: str = ""

    @property
    def is_call(self) -> bool:
        return bool(self.tool)


@dataclass(frozen=True, slots=True)
class Recording:
    """What one golden command's model did, step by step."""

    command: str
    steps: tuple[Step, ...]

    @property
    def tools(self) -> tuple[str, ...]:
        """The bare tool names, in order, as the golden set spells them."""
        return tuple(step.tool.split(".", 1)[-1] for step in self.steps if step.is_call)


class RecordedProvider:
    """Replays one recording, and refuses to invent a step it does not have.

    A model that ran out of recorded steps answers with a plain sentence rather
    than repeating the last one: a loop that saw the same tool call twice would
    keep calling it until the 8-step limit, and the failure would read as a
    runaway agent instead of a recording with a step missing.
    """

    def __init__(self, recording: Recording) -> None:
        self._recording = recording
        self.calls = 0
        self.conversations: list[Conversation] = []

    @property
    def name(self) -> str:
        return f"recorded/{self._recording.command}"

    @property
    def accepts_images(self) -> bool:
        """Recorded runs do not send pictures: a recording has no eyes.

        T2.29 gave the adapter an image channel, and a screenshot row here
        asserts that the capture and its disclosure happen -- not that a model
        read the picture, which only the live run can show.
        """
        return False

    async def stream(
        self, conversation: Conversation, tools: tuple[ToolSchema, ...] = ()
    ) -> AsyncIterator[Chunk]:
        self.conversations.append(conversation)
        step = self._step(self.calls)
        self.calls += 1
        if step is None:
            yield Chunk(kind=ChunkKind.TEXT, text="Done.")
        elif step.is_call:
            _was_told(conversation, step)
            yield Chunk(
                kind=ChunkKind.TOOL_REQUEST,
                tool_request=ToolRequest(
                    id=f"{self._recording.command}-{self.calls}",
                    tool=step.tool,
                    arguments=dict(step.arguments),
                ),
            )
        else:
            yield Chunk(kind=ChunkKind.TEXT, text=step.text)
        yield Chunk(kind=ChunkKind.DONE, usage=Usage(prompt_tokens=0, reply_tokens=0))

    def _step(self, index: int) -> Step | None:
        steps = self._recording.steps
        return steps[index] if index < len(steps) else None


def _was_told(conversation: Conversation, step: Step) -> None:
    """A model can only name a task by an id it was given.

    A recording already holds the id, so without this it completes a task that no
    model could have, which hid T3.34.
    """
    task_id = step.arguments.get("task_id")
    if task_id is not None and not any(task_id in said.text for said in conversation.messages):
        raise AssertionError(f"{step.tool} was given an id that nothing told the model")


def recordings() -> dict[str, Recording]:
    """Every recording, by command id."""
    raw = yaml.safe_load(RECORDINGS.read_text(encoding="utf-8"))
    loaded: dict[str, Recording] = {}
    for command, steps in (raw.get("recordings") or {}).items():
        loaded[command] = Recording(
            command=command,
            steps=tuple(_step(command, step) for step in _sequence(steps)),
        )
    return loaded


def _sequence(steps: Any) -> Sequence[Any]:
    if not isinstance(steps, list):
        raise TypeError(f"a recording is a list of steps, not {type(steps).__name__}")
    return steps


def _step(command: str, step: Any) -> Step:
    if not isinstance(step, dict):
        raise TypeError(f"{command}: a step is a mapping")
    tool = str(step.get("tool", ""))
    text = str(step.get("text", ""))
    if bool(tool) == bool(text):
        raise ValueError(f"{command}: a step is either a tool call or a sentence, not both")
    arguments = step.get("arguments") or {}
    if not isinstance(arguments, dict):
        raise TypeError(f"{command}: arguments are a mapping")
    return Step(tool=tool, arguments=arguments, text=text)
