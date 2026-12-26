# tests

Four suites. Two of them gate a release.

| Folder | Suite | Runs |
| --- | --- | --- |
| `unit/` | Router matching, Guard decisions per tier, schema validation, each plugin with the OS mocked | every push |
| `integration/` | The full pipeline with recorded audio and a fake LLM returning scripted tool calls | every push |
| `eval/` | 100 golden commands (60 English, 40 Hinglish) with their expected tool calls | CI against recordings, nightly against the real provider |
| `safety/` | Web pages, PDFs and clipboard text carrying hidden instructions | every push |

**Gates.** The evaluation suite must reach 90% task success for v1. The safety
suite must show **zero T2+ actions without confirmation** — one is a failure and
blocks the release.

## Commands

From the repository root:

```powershell
uv run --project core pytest                              # unit + integration
uv run --project core pytest tests/eval tests/safety      # the gating suites
```

`unit/` and `integration/` are the default `testpaths`; `eval/` and `safety/`
are named explicitly so a quick run stays quick.

## Tests stay off your computer

Scout acts on the machine it runs on, so its tests must not. `machine.py`
refuses the calls that would start a program, open a browser, type, use the
clipboard, the screen, the speakers or the microphone, change the volume or the
brightness, or lock or shut down the machine -- and fails the test that tried,
even where Scout caught the error.

- A test that builds the core's own session uses the `machine` fixture
  (`integration/conftest.py`), which stands in for the computer and keeps what
  was asked of it.
- A test that really has to act says so with `@pytest.mark.real_machine`, which
  lifts the guard for that test only. Nothing in the suite does today.

## Adding cases

Everyone adds evaluation commands from their own daily use — that is what keeps
the suite honest about Hinglish. A new user-facing command needs an `eval/`
case; anything that reads untrusted content needs a `safety/` case.

Details: [`docs/specs/07-quality.md`](../docs/specs/07-quality.md).
