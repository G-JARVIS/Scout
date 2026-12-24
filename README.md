# Scout

A voice-first desktop assistant for Windows. It turns spoken English or Hinglish
into real actions on your laptop, and keeps all personal data on that laptop
only.

> **Status: pre-alpha.** There is no release yet. The repository currently holds
> the specification set; implementation starts at Phase 0 in
> [`docs/specs/tasks.md`](docs/specs/tasks.md).

## What it does

Hold a hotkey (or say the wake word), speak, and Scout acts: opens apps and
sites, controls volume and brightness, types dictation into the focused window,
explains an error from your clipboard, drafts an email for you to send, sets
reminders, and remembers the things you tell it to remember.

Three principles shape every part of it:

- **Local-first.** One encrypted SQLite file in your own Windows profile. No
  Scout server, no account, no sync. Only the text a request needs leaves the
  device, and only to the AI provider you picked.
- **The Guard decides, not the model.** The LLM proposes actions; a permission
  layer in code checks every one against a risk tier before it runs. Nothing
  destructive happens without an explicit confirmation, and every action is
  logged.
- **Bring your own key.** Gemini, Groq, Claude or OpenAI with your own API key —
  or fully offline through Ollama.

## Documentation

| Document | What's in it |
| --- | --- |
| [`docs/design/scout-design-spec.md`](docs/design/scout-design-spec.md) | **The source of truth.** Product and technical design in full. |
| [`AGENTS.md`](AGENTS.md) | How to work in this repo: commands, workflow, standards, security and git rules. |
| [`docs/specs/00-product.md`](docs/specs/00-product.md) | Goals, scope, users, personality, roadmap. |
| [`docs/specs/01-features.md`](docs/specs/01-features.md) | F1–F24 with release, priority and risk tier. |
| [`docs/specs/02-architecture.md`](docs/specs/02-architecture.md) | Processes, core modules, plugin system, tech stack, repo layout. |
| [`docs/specs/03-command-pipeline.md`](docs/specs/03-command-pipeline.md) | The three routes, the twelve stages, agent-loop limits, latency budget. |
| [`docs/specs/04-security-privacy.md`](docs/specs/04-security-privacy.md) | Risk tiers, the Guard, OWASP LLM threat mapping, privacy commitments. |
| [`docs/specs/05-ipc-protocol.md`](docs/specs/05-ipc-protocol.md) | Every core-to-UI message, with schemas and the handshake. |
| [`docs/specs/06-data-model.md`](docs/specs/06-data-model.md) | Storage locations, retention, the SQLite schema, migrations. |
| [`docs/specs/07-quality.md`](docs/specs/07-quality.md) | Test layers, the evaluation and safety suites, metrics, release pipeline. |
| [`docs/specs/tasks.md`](docs/specs/tasks.md) | Phases 0–3, every task with an ID, feature ID and owner. |
| [`docs/adr/`](docs/adr/) | Six architecture decision records. |

Each derived spec ends with an **Open questions** list — things the design spec
does not settle. Answer them there before building against them.

## Architecture in one paragraph

Two local processes per Windows user: a **Python core** that does all the work
(audio, speech, router, brain, Guard, plugins, memory, scheduler, store) and a
**Tauri + React shell** for the orb, tray and panels. They talk over a WebSocket
bound to `127.0.0.1` on a random port, authenticated with a per-launch token.
Every skill — including the built-in ones — is a plugin folder with a manifest
declaring its tools, their risk tiers and the permissions it needs. See
[ADR 0001](docs/adr/0001-python-core-tauri-shell.md).

## Getting started

You need [uv](https://docs.astral.sh/uv/) and Node 22.12 or newer with pnpm. The Rust
toolchain is needed only to build the shell itself, not to lint, typecheck or
test.

```powershell
winget install --id=astral-sh.uv
winget install --id=OpenJS.NodeJS.LTS
corepack enable pnpm
```

Then, from the repository root:

```powershell
git clone https://github.com/G-JARVIS/Scout.git
cd Scout
.\scripts\dev-setup.ps1
```

That installs both projects from their committed lock files. Check everything
works:

```powershell
uv run --project core ruff check . ; pnpm --dir desktop lint
uv run --project core mypy ; pnpm --dir desktop typecheck
uv run --project core pytest ; pnpm --dir desktop test
```

Scout's models are downloaded, not committed. Every one is listed in
`models.toml` with the digest it must have, and the fetcher refuses an entry
with no pinned digest and deletes a download that does not match:

```powershell
uv run --project core python scripts/fetch_models.py
uv run --project core python scripts/fetch_models.py --check
```

The tests that run a real model are skipped until it is installed, so the suite
passes on a clean clone and says what it skipped. A few entries are fixtures for
those tests rather than models Scout needs; they are fetched only when named, or
with `--all`.

`fetch_models.py` downloads about 150 MB, nearly all of it the speech model,
and verifies every file against the digest pinned in `models.toml`.

Transcription is measured against the budget rather than assumed to fit it:

```powershell
uv run --project core python scripts/bench_stt.py
```

It transcribes the clips in `tests/fixtures/audio` and exits non-zero if the
median for five seconds of audio misses the 900 ms ceiling.

Settings live in `%APPDATA%\Scout\config.toml`, and no secret ever goes there.
The wake word is one of three values:

```toml
wake_word = "bundled"            # the phrase Scout ships with
# wake_word = "off"              # push-to-talk only
# wake_word = "custom:hey_scout_v1.onnx"   # a model in Scout's models folder
wake_word_on_battery = false     # listening costs battery, so this is off
stt_model = "base"               # Whisper weights: tiny, base or small
stt_engine = "local"             # local keeps your voice on this machine
language = "auto"                # en, hi, or auto for Hinglish
```

`stt_engine = "groq"` sends captures to Groq instead, which is faster and more
accurate and means your voice leaves the machine. It needs a key in Windows
Credential Manager under `Scout` / `provider/groq`:

```powershell
uv run --project core python -c "from scout.config.secrets import write_secret; write_secret('provider/groq', input('key: '))"
```

`language = "auto"` is what Hinglish needs: no engine has a code for it, so
Scout lets Whisper decide and hints it with Hinglish vocabulary.

Run the core on its own — it starts, logs one health line and exits:

```powershell
uv run --project core python -m scout
```

Check that nothing has rewritten the audit log. It reads every action's hash
chain and exits 1 if a link does not add up:

```powershell
uv run --project core python -m scout --verify-audit
```

Run the shell, which needs Rust from [rustup](https://rustup.rs) and the
Microsoft C++ Build Tools:

```powershell
pnpm --dir desktop tauri dev
```

Clone into a short path such as `C:\dev\Scout`. Deep folders push Python and
Node past the Windows 260-character path limit, and the toolchain fails in
confusing ways when they do.

Targets for v1: setup in under 10 minutes, simple commands in about 1.2 s, and a
signed installer that works on an 8 GB laptop with no GPU.

## Contributing

Read [`CONTRIBUTING.md`](CONTRIBUTING.md) first, then [`AGENTS.md`](AGENTS.md).
Work happens on a branch per task, and `main` takes changes only through a
reviewed pull request.

## Security

Please do not open a public issue for a vulnerability. See
[`SECURITY.md`](SECURITY.md).

## Privacy

Scout holds no user data, because none ever reaches a Scout server. A plain
privacy notice ships with the public release, in the spirit of India's DPDP Act,
2023.

## Licence

MIT — see [`LICENSE`](LICENSE).
