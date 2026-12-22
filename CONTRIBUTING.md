# Contributing to Scout

Scout is built spec-first. The design spec decides what gets built, the specs in
`docs/specs/` decide how, and `AGENTS.md` decides the mechanics. Read
[`AGENTS.md`](AGENTS.md) before your first change — it is short, and it is the
rulebook.

## Before you start

1. Find your task in [`docs/specs/tasks.md`](docs/specs/tasks.md) and set it to
   `In progress`.
2. Read the spec for its feature ID, and any ADR that spec cites.
3. **If the spec is silent, do not guess.** Add the question to that spec's
   *Open questions* list and raise it. Inventing behaviour is the one thing this
   project does not allow.

## The loop

```
branch -> failing tests -> implement -> every check green -> update tasks.md -> PR
```

One branch per task, named `<task-id>-<short-slug>`:

```powershell
git switch -c t1.14-guard-tiers
```

Write the failing tests first — unit tests always, a `tests/eval/` command for
anything a user can say, a `tests/safety/` case for anything that reads untrusted
content. Then make them pass.

Run everything before you push:

```powershell
uv run --project core ruff check . ; uv run --project core ruff format --check .
uv run --project core mypy
uv run --project core pytest ; uv run --project core pytest tests/eval tests/safety
pnpm --dir desktop lint ; pnpm --dir desktop typecheck ; pnpm --dir desktop test
```

First time on a machine: `.\scripts\dev-setup.ps1`. It also installs the git
hooks — ruff, the hygiene checks, gitleaks and a file-name check on commit; the
commit message on `commit-msg`; mypy, pytest and the desktop checks on push.
Never use `--no-verify`: if a hook is wrong, fix the hook.

The message hook rejects anything that is not a Conventional Commit, any
`Co-authored-by` trailer, and any blocked word. That word list is deliberately
not in the repository — it lives in the `BLOCKED_WORDS` repository variable, and
`dev-setup.ps1` writes it to `.git-blocked-words`, which git ignores. Without
it the checks warn and skip rather than block you.

## Branches and reviews

`main` takes changes only through a pull request with **one review from a
teammate** and green CI. Nobody pushes to `main` directly — that rule comes from
the design spec's release pipeline, not from preference, and it is enforced by a
branch protection rule on GitHub: the `ci` check must pass, the branch must be
up to date with `main`, review threads must be resolved, and force pushes and
branch deletion are refused.

**Include administrators** is deliberately off while Scout has a single
maintainer: with it on and one approval required, nobody could merge anything,
since GitHub does not let you approve your own pull request. The rule therefore
binds collaborators today and the owner merges with an admin override. Turn it
on the day a second maintainer can review.

Keep a branch to one task. If you find something else on the way, add it to
`tasks.md` rather than widening the change.

Rebase on `main` before asking for review; merge commits on a task branch make
the history hard to read.

## Commit messages

[Conventional Commits](https://www.conventionalcommits.org/), imperative, lower
case, no trailing period:

```
feat(guard): enforce confirmation for T2 actions in untrusted turns
fix(router): stop matching aliases below the confidence threshold
docs(specs): answer the open question about confirmation timeouts
test(eval): add 12 Hinglish commands for the system plugin
```

Types: `feat`, `fix`, `docs`, `refactor`, `test`, `chore`, `perf`, `build`, `ci`.
Scope is the module or folder: `guard`, `ipc`, `router`, `brain`, `store`,
`desktop`, `plugins/web`.

Reference the task ID in the body, not the subject:

```
feat(audio): add Silero VAD with a 0.8 s silence stop

Caps capture at 30 s per the latency budget. T1.2.
```

**Never mention AI assistants or coding tools** in commit messages, code
comments, file names or documentation, and do not add co-author trailers of any
kind.

## Pull requests

Describe what changed and why, name the task ID and feature ID, and say which
checks you ran. If behaviour changed, the spec changes in the same pull request —
a change that contradicts the specs without updating them will be sent back.

CI runs lint, type checks, unit and integration tests, the evaluation suite
against recorded responses, dependency vulnerability scans and secret scanning. A
red pipeline is not reviewed.

## Code standards

The full list is in [`AGENTS.md`](AGENTS.md). The parts people forget:

- Python is **fully typed** and `mypy --strict` clean. No bare `except`.
- **Pydantic v2 at every boundary** — IPC messages, tool arguments, manifests,
  provider responses.
- **Async-first.** No blocking I/O in the event loop.
- TypeScript is `strict` with no `any` and no non-null assertions.
- Every external call has a timeout.

## Security rules you cannot bend

- Never log secrets or raw transcripts at INFO.
- Validate every tool argument against its schema.
- Never execute model output. No shell tool.
- Every action goes through the Guard, on every route.
- Secrets only through `keyring`, never in the repo.

A pull request that weakens any of these needs an ADR explaining why, not a
review comment. Found a vulnerability? [`SECURITY.md`](SECURITY.md) — not a
public issue.

## Adding a plugin

A plugin is a folder with `plugin.toml`, `main.py` and `tests/`. Declare the
narrowest permissions that work, give every tool an honest `risk_tier`, and add
at least two evaluation commands — one English, one Hinglish. The tier is a
security decision and will be reviewed as one. See
[`docs/specs/02-architecture.md`](docs/specs/02-architecture.md#3-plugin-system).

## Changing a spec

The design spec is the source of truth. To change behaviour: update
`docs/design/scout-design-spec.md` first, then the derived spec, then the code,
in that order, in one pull request. Significant decisions get an ADR in
`docs/adr/` — next number, same format as the existing six.

## Licence

By contributing you agree your work is released under the MIT licence in
[`LICENSE`](LICENSE).
