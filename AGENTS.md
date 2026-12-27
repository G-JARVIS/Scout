# Scout — agent instructions

Scout is a voice-first desktop assistant for Windows. `docs/design/scout-design-spec.md`
is the source of truth; `docs/specs/` holds the derived specs and `docs/adr/` the
decisions. If this file and the design spec disagree, the design spec wins — fix
this file.

## Project

- Spoken English or Hinglish becomes real actions on the user's own laptop.
- All personal data stays on the device, in one encrypted SQLite file. No server.
- The user brings their own LLM API key; the provider is switchable, offline via Ollama.
- Every request takes one of three routes — dictation, rule router, or the AI brain —
  and every action from every route passes the **Guard** before it runs.
- Current phase and the task list: `docs/specs/tasks.md`.

## Tech stack

| Area | Choice |
| --- | --- |
| Core | Python 3.12, asyncio, `uv` for environments and lock files |
| Validation | Pydantic v2 |
| Shell | Tauri 2 + React + TypeScript + Vite + Tailwind |
| Core ↔ UI | WebSocket on 127.0.0.1, random port, per-launch token |
| Audio | sounddevice, Silero VAD, openWakeWord |
| Speech | faster-whisper (local) / Groq Whisper (opt-in); Piper for replies |
| Storage | SQLite + SQLCipher + sqlite-vec; secrets via `keyring` |
| Automation | pywinauto, pycaw, mss, Playwright (separate profile) |
| Checks | ruff, mypy, pytest, ESLint, Vitest, pre-commit, gitleaks |

## Repo layout

```
pyproject.toml   repository-wide ruff, mypy and pytest settings
core/            uv project; src/scout/ holds the package, uv.lock is committed
  src/scout/     ipc/ audio/ stt/ tts/ router/ brain/ guard/ plugins/
                 memory/ scheduler/ store/ config/ sdk/  (+ main.py, bus.py, log.py)
plugins/         built-in plugins, one folder each: plugin.toml + main.py + tests/
desktop/         src/ (React) and src-tauri/ (sidecar, tray, updater); pnpm
tests/           unit/ integration/ eval/ safety/
docs/            design/ specs/ adr/
scripts/         dev setup, model download, release helpers
.github/workflows/  ci.yml, release.yml, nightly-eval.yml
```

## Commands

One command each, run from the repository root:

```powershell
# setup       lock files, both projects, and the git hooks
.\scripts\dev-setup.ps1

# lint
uv run --project core ruff check . ; pnpm --dir desktop lint

# typecheck
uv run --project core mypy ; pnpm --dir desktop typecheck

# test
uv run --project core pytest ; pnpm --dir desktop test

# eval        golden commands and the safety corpus; CI uses recordings
uv run --project core pytest tests/eval tests/safety

# models      download what models.toml pins; --check verifies what is installed
uv run --project core python scripts/fetch_models.py
uv run --project core python scripts/bench_stt.py   # transcription against its budget
uv run --project core python scripts/bench_start.py --check  # start and idle memory

# run
uv run --project core python -m scout   # core alone
pnpm --dir desktop tauri dev            # shell plus core sidecar; needs Rust
```

Tool settings live in the root `pyproject.toml` so that `plugins/` and `tests/`
are checked by the same rules as `core/`; `core/pyproject.toml` holds the
package and its dependencies. Hooks run ruff, the hygiene checks and gitleaks
on commit, and mypy, pytest and the desktop checks on push; CI re-runs all of
it. Only `tauri dev` and installer builds need the Rust toolchain.

## Task workflow

1. Read the feature spec in `docs/specs/` for the task's feature ID, plus any ADR it cites.
2. Plan: list the files you will touch and the tests you will add. Ask if the spec is silent — do not guess.
3. Write failing tests first: unit tests always, an `tests/eval/` command for any user-facing command, a `tests/safety/` case for anything that reads untrusted content.
4. Implement the smallest change that passes.
5. Run every check: lint, typecheck, test, eval. All must pass.
6. Update `docs/specs/tasks.md` (status) and the relevant spec if behaviour changed.
7. Propose a commit message. Do not commit or push unless asked.

Out-of-scope improvements go in the task list, not into the current change.

## Coding standards

**Python**

- Fully typed: every function annotated, no implicit `Any`, no untyped `def`.
- `ruff` and `mypy --strict` must be clean. No `# type: ignore` without a reason on the same line.
- Pydantic v2 models at every boundary: IPC messages, tool arguments, plugin manifests, provider responses, database rows in and out.
- No bare `except`, no `except Exception` without re-raising or logging with context.
- Async-first: no blocking I/O in the event loop; wrap blocking libraries in `asyncio.to_thread`.
- No module-level side effects; dependencies are passed in, not imported as globals.
- Timeouts on every external call (LLM, network, plugin, subprocess).

**TypeScript**

- `strict: true`, no `any`, no non-null assertions, no `@ts-expect-error` without a reason.
- IPC messages are parsed with a schema at the boundary, never cast.
- Components are presentational; all core state arrives over the WebSocket.

**Tests**

- Unit tests mirror the module path. Every plugin ships `tests/` with the OS mocked.
- Guard decisions get a test per risk tier. Integration tests use recorded audio and a fake LLM.

## Security rules

These are not optional and are enforced in code, never only in a prompt.

- Never log secrets, API keys or raw transcripts at INFO. Transcripts and tool arguments go to DEBUG only, with sensitive fields masked.
- Validate every tool argument against its schema before the tool runs. Reject, never coerce.
- Never execute LLM output. No shell tool, no `eval`, no `exec`, no building commands from model text.
- Every action goes through the Guard — rule route and brain route alike. Plugins never call another plugin's API directly and can never change Guard settings.
- Secrets only through `keyring` (Windows Credential Manager). Never in `config.toml`, the database, prompts, logs, tests or the repo.
- Content from screen, clipboard, web and files is untrusted: mark it `is_untrusted` and require confirmation for any T2+ action in that turn.
- File paths are restricted to granted folders; URLs must be `http(s)`; deletes go to the Recycle Bin only.
- Scout never runs as administrator and never asks for elevation.
- Risk tiers: T0/T1 run, T2 needs voice "yes" or a click, T3 needs a click or typed confirmation, T4 is refused. See `docs/specs/04-security-privacy.md`.

## Git rules

- Conventional Commits: `type(scope): subject`, imperative, lower case, no trailing period.
  Types: `feat`, `fix`, `docs`, `refactor`, `test`, `chore`, `perf`, `build`, `ci`.
  Scope is the module or folder: `guard`, `ipc`, `router`, `brain`, `store`, `desktop`, `plugins/web`.
- Never mention AI assistants or coding tools in commit messages, code comments, file names or docs. No co-author trailers of any kind.
- One branch per task, named `<task-id>-<short-slug>` (for example `t1.4-guard-tiers`).
- A merge to `main` needs one review. Release tags are `vX.Y.Z`.
- Never commit secrets, `.env`, model files, databases or build output. `gitleaks` runs in pre-commit and CI.
- A `commit-msg` hook rejects a non-conforming subject, a co-author trailer of any kind or a blocked word; CI checks file names against the same list.

## Definition of done

- Lint, typecheck, unit, integration, eval and safety checks all pass.
- The feature's spec and `docs/specs/tasks.md` are up to date.
- No new `# type: ignore`, no skipped tests, no TODO without a task ID.
- A commit message is proposed to the user; nothing is pushed without being asked.
