<!--
Keep a pull request to one task. If you found something else on the way, it goes
in docs/specs/tasks.md, not in here.
-->

**Feature** F_ · **Task** T_

## What this does

<!-- One paragraph. What changed and why, not how. -->

## Acceptance criteria covered

<!--
From the feature spec, copied as Given/When/Then, each ticked only when a test
covers it. Criteria the task leaves for later: say which, and why.
-->

- [ ]

## Screenshots

<!-- Any UI change: before and after. Orb state changes: a short clip. -->

## Security checklist

Tick what applies, strike out what does not. An unticked box that should be
ticked is the review's job to catch.

- [ ] Every new tool argument is validated against its schema before the tool runs
- [ ] Every new tool declares a `risk_tier`, and the Guard is on its path
- [ ] No model output is executed, and no command is built from model text
- [ ] Content from screen, clipboard, web or files is marked `is_untrusted`
- [ ] No secret, API key or raw transcript is logged at INFO
- [ ] Secrets are read through `keyring`, never from config, the database or the repo
- [ ] File paths stay inside granted folders; deletes go to the Recycle Bin
- [ ] New dependencies are pinned in a lock file and carry no known advisory

## Checks

<!-- Paste the result, or say which you could not run and why. -->

- [ ] `uv run --project core ruff check .`
- [ ] `uv run --project core mypy`
- [ ] `uv run --project core pytest`
- [ ] `pnpm --dir desktop run-checks`

## Specs touched

<!-- Which spec or ADR this follows, and whether it had to change. -->
