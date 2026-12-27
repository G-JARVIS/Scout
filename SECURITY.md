# Security policy

Scout runs on a user's own laptop, reads their screen and clipboard when asked,
and can act on their machine. Security bugs here are serious. Thank you for
taking the time to report one.

## Reporting a vulnerability

**Do not open a public issue.**

Use GitHub's private reporting: **Security → Advisories → Report a
vulnerability** on this repository. If that is unavailable to you, open a public
issue that says only "security report, please get in touch" with no details, and
a maintainer will arrange a private channel.

Please include:

- What you found and why it is a problem.
- Steps to reproduce, or a proof of concept.
- The version or commit you tested.
- Your Windows version and whether the build was installed or run from source.

What to expect:

| Stage | Target |
| --- | --- |
| Acknowledgement | 3 days |
| First assessment | 7 days |
| Fix or a plan with dates | 30 days |

This is a small team working around university terms, so these are honest
targets, not a contractual SLA. We will keep you informed, credit you if you want
credit, and publish an advisory once a fix ships.

## Scope

**In scope**

- Bypassing the **Guard**: any path that executes a T2, T3 or T4 action without
  the required confirmation.
- **Prompt injection** that reaches an action — content in a web page, PDF,
  clipboard or screenshot that causes a tool call the user did not ask for.
- **Local IPC**: reaching the core's WebSocket without the per-launch token, from
  another origin, or from another process or website.
- **Secret exposure**: an API key or the database key appearing in logs, prompts,
  the database, `config.toml`, a crash report or an export.
- **Data at rest**: reading `scout.db` without the Credential Manager key.
- **Plugin escape**: a plugin reaching an API outside its granted permission
  scopes, or reading the core's secrets.
- **Audit tampering**: modifying or truncating the `actions` log without breaking
  the hash chain.
- **Update and supply chain**: installing an unsigned or downgraded update,
  substituting a model file past its pinned SHA-256, or tampering with the
  feature-flag file.
- Privilege escalation of any kind — Scout must never run as administrator.

**Out of scope**

- Anything requiring administrator rights or physical access to an unlocked
  machine that is already compromised.
- A malicious plugin that the user installed and granted permissions to, in v1.
  In-process plugins are a known limitation until out-of-process isolation lands
  (see [ADR 0005](docs/adr/0005-plugin-manifests-with-permissions.md)).
- The AI provider's own behaviour: a wrong, biased or low-quality answer is a bug
  report, not a vulnerability, unless it leads to an unconfirmed action.
- SmartScreen warnings on unsigned beta builds — known and documented.
- Denial of service against the user's own machine by the user.
- Findings from automated scanners with no demonstrated impact.

## Our commitments

These are design invariants. A violation of any of them is a vulnerability, not a
feature request:

- LLM output is never executed as code. No shell tool, no `eval`, no `exec`.
- Every tool argument is validated against its schema before the tool runs.
- Every action passes the Guard, on every route.
- Secrets live only in Windows Credential Manager, never in prompts, logs,
  config files, the database or this repository.
- No raw audio is ever stored; screenshots are deleted right after use.
- The audit log is append-only and hash-chained.
- Scout never runs as administrator and never asks for elevation.
- An update is installed only if Scout's own key signed it as that version, it is newer
  than the one installed, and the user agreed.
- The signed file that can switch features off can only take away: it cannot change a
  setting, a permission or a tier.

The full model, with the OWASP LLM Top 10 mapping, is in
[`docs/specs/04-security-privacy.md`](docs/specs/04-security-privacy.md).

## Supported versions

Pre-release: only the latest commit on `main` is supported. Once v1 ships, the
latest stable release and the current beta are supported.

## If you find a leaked key

Keys belong in Windows Credential Manager and should never appear in this
repository. If you find one, report it privately as above and do not use it.
`gitleaks` runs in pre-commit and in CI, but please assume it can miss something.
What the maintainers do about a leaked signing key is in
[`docs/release/keys.md`](docs/release/keys.md).
