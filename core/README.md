# core

The Python core service: everything Scout actually does. Audio capture, wake
word, speech-to-text, router, brain, Guard, plugin host, memory, scheduler,
text-to-speech, store, config and metrics.

It starts at login as a normal per-user process — never as administrator,
because UI automation needs the user's own desktop session. See
[ADR 0001](../docs/adr/0001-python-core-tauri-shell.md).

## Layout

```
core/
  src/scout/        the installable package
    __main__.py     python -m scout
    main.py         entry point
    log.py          structlog setup; logs go to stderr, never stdout
  pyproject.toml    package metadata and pinned dependencies
  uv.lock           the lock file - committed, with hashes
```

Module packages (`ipc/`, `audio/`, `stt/`, `tts/`, `router/`, `brain/`,
`guard/`, `plugins/`, `memory/`, `scheduler/`, `store/`, `config/`, `sdk/`)
arrive with their Phase 0 and Phase 1 tasks; see
[`docs/specs/tasks.md`](../docs/specs/tasks.md).

## Commands

Run from the repository root, not from here:

```powershell
uv sync --project core
uv run --project core ruff check .
uv run --project core mypy
uv run --project core pytest
uv run --project core python -m scout
```

## Rules

Python 3.12, fully typed, `mypy --strict` clean, Pydantic v2 at every boundary,
async-first, no bare `except`, timeouts on every external call. Standard output
belongs to the IPC handshake, so use the logger rather than `print`. The full
list is in [`AGENTS.md`](../AGENTS.md).
