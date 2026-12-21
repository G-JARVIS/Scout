# desktop

The Tauri 2 shell: tray icon, orb overlay, chat and action-log panels, settings
and onboarding. It launches the Python core as a sidecar and restarts it if it
crashes.

Right now it is one window titled Scout and a tray icon with a Quit item —
nothing else. See [ADR 0001](../docs/adr/0001-python-core-tauri-shell.md).

## Layout

```
desktop/
  src/              React: App.tsx, main.tsx, index.css
  src-tauri/        Rust: window, tray, (later) sidecar and updater
    src/main.rs     binary entry point
    src/lib.rs      builder, tray icon, menu
    tauri.conf.json window, tray, CSP, bundle
    icons/          placeholder icons - replace before any release
  package.json      scripts and pinned dependencies
  pnpm-lock.yaml    the lock file - committed
```

## Commands

```powershell
pnpm --dir desktop install
pnpm --dir desktop lint
pnpm --dir desktop typecheck
pnpm --dir desktop test
pnpm --dir desktop build          # web assets only
pnpm --dir desktop tauri dev      # shell plus core sidecar; needs Rust
```

`tauri dev` and `tauri build` need the Rust toolchain
([rustup](https://rustup.rs)) and the Microsoft C++ Build Tools. The other four
commands do not.

## Rules

TypeScript `strict`, no `any`, no non-null assertions. Components are
presentational; all core state arrives over the IPC WebSocket and is parsed with
a schema at the boundary, never cast — see
[`docs/specs/05-ipc-protocol.md`](../docs/specs/05-ipc-protocol.md).

The icons in `src-tauri/icons/` are generated placeholders. They are fine for
development and must be replaced before the beta installer goes out.
