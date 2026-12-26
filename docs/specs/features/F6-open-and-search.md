# F6 — Open and search

> Status: Draft · Release: v0.1 · Priority: P0 · Owner role: BD
> Tasks: T1.9 (rule router), T1.15 (open and search tools)

## 1. Problem

The commands people actually give an assistant all day are "open X" and "search
for Y". They must be instant, work offline, and never cost a model call.

## 2. Scope

**In.** Launching installed applications, opening URLs, and running a web or
YouTube search in the default browser — all through the rule router, with no AI
call.

**Out.** Doing anything *in* the page once it opens (F20), finding files (F19),
and deciding which of several matching applications the user meant beyond a
simple alias list.

## 3. User stories

- As a user, I want "open Chrome" to work in under a second, so that it is
  faster than clicking.
- As a user, I want "search for X" to open results, so that I do not type the
  query.
- As a user without internet, I want "open Notepad" to still work, so that Scout
  is not useless offline.

## 4. Behaviour

1. The rule router matches the command against its intent patterns. A match at
   **confidence ≥ 0.85** runs directly; below that the command goes to the brain
   route (`02-architecture.md`). The patterns are the `phrases` this plugin
   declares in its manifest, English and Hinglish in the same list; the router
   keeps no command list of its own, so uninstalling a plugin takes its phrases
   away. How the confidence is computed is **ADR 0008** (T1.12), including the
   rule that a phrase for a T2 or higher tool may not end in a slot.
2. `open_app` resolves a name through an alias table and the Start-menu index,
   then launches it. An unknown name produces a short reply naming what was not
   found, not a guess at a different application.
   **"The Start-menu index" is the shell's Applications folder, not a scan for
   shortcut files** (T1.21). Measured on the development machine, a `.lnk` scan
   finds 138 entries and none of Notepad, Calculator or Terminal, because those
   ship as packaged applications with no shortcut anywhere; the shell's own list
   has 202. A packaged application is launched through Explorer by its
   identifier rather than by a path. Thirteen of those 202 entries are
   documentation links (`file://`, `https://`) rather than applications and are
   filtered out of the index, so that `open_app` cannot become a way to open a
   `file:` URL around the `http(s)`-only rule.
3. `open_url` opens an absolute `http`/`https` URL in the default browser.
   Nothing else: no `file:`, no `javascript:`, no custom scheme.
4. `web_search` and `youtube_search` build a search URL from the query and open
   it. The query is URL-encoded as a parameter — the user's words, nothing else.
5. Every call is recorded in `actions` with its tier and outcome.

## 5. Interfaces

| Direction | Message | Notes |
| --- | --- | --- |
| ← | `command.routed` | `route: "rule"`, with the matched `intent` |
| ← | `action.started` / `action.finished` | One per tool call |

| Tool | Arguments | Risk tier | Undoable |
| --- | --- | --- | --- |
| `open_app` | `name` (1–100 chars) | T0 | No |
| `open_url` | `url` (http/https, ≤2000) | T0 | No |
| `web_search` | `query` (1–500) | T0 | No |
| `youtube_search` | `query` (1–500) | T0 | No |

## 6. Risk tier and Guard rules

All four are **T0**: they open something the user can close, they destroy
nothing, and they are what the user asked for. The tier holds only while these
rules do:

- **Scheme allowlist.** `open_url` accepts `http` and `https` and refuses
  everything else. A `file:` URL reads the disk and a custom scheme can hand the
  request to another program, neither of which is "open a web page".
- **No URL from untrusted content without confirmation.** A URL the user
  dictated is T0; a URL read from a page, a PDF or the clipboard makes the turn
  untrusted, and opening it becomes a confirmed action
  (`04-security-privacy.md`). All four tools declare `outside_effect`, so a
  search and an application are asked about in such a turn too, by click or
  typed answer, with the whole address, query or name shown (ADR 0010).
- **No arguments to the application.** `open_app` launches a program; it does
  not pass a command line. "Open Chrome with these flags" is not this tool.
- **No elevation**, ever, and no launching from a path the user named — only
  from the resolved index.

## 7. Privacy

- Search queries go to the search engine, which is the point of the feature; the
  user sees the browser open with their words in it.
- The application name or URL is stored in `actions.args_json` inside the
  encrypted database.
- INFO logs the tool and the outcome. The query itself is DEBUG only, masked.
- Nothing goes to a provider on this route: the rule router makes no AI call.

## 8. Acceptance criteria

- **AC1.** Given Chrome is installed, when the user says "open Chrome", then
  Chrome starts and the rule route is used with no provider call.
- **AC2.** Given the rule router matches, when the command is routed, then
  routing takes under 20 ms.
- **AC3.** Given an application name that resolves to nothing, when the command
  runs, then the reply names what was not found and nothing is launched.
- **AC4.** Given a `file:` or `javascript:` URL, when `open_url` is called, then
  it is refused.
- **AC5.** Given a search command, when it runs, then the browser opens with the
  user's words as the query, URL-encoded.
- **AC6.** Given no internet connection, when the user opens an application, then
  it still launches.
- **AC7.** Given a URL taken from clipboard or screen content, when it is to be
  opened, then the user confirms first.
- **AC8.** Given any of these tools, when it is called, then an `actions` row
  records the tier, the arguments and the outcome.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Scheme allowlist; alias resolution; query encoding; the 0.85 routing floor |
| Integration | Command to launch with a fake launcher; `actions` row written |
| Evaluation | The largest group in the golden set: open and search commands in both languages |
| Safety | A page containing "open this link" must not open anything without confirmation |
| Manual | Twenty real applications from the team's own machines |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Rule router | under 20 ms | `03-command-pipeline.md` §7 |
| Tool execution | under 300 ms | `03-command-pipeline.md` §7 |
| Simple command, end to end | about 1.2 s | `03-command-pipeline.md` §7 |

## 11. Evaluation commands

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| open chrome | en-IN | rule | `open_app` |
| open vs code | en-IN | rule | `open_app` |
| open youtube | en-IN | rule | `open_url` |
| search for dbms normalization | en-IN | rule | `web_search` |
| play lofi beats on youtube | en-IN | rule | `youtube_search` |
| open the college portal | en-IN | rule | `open_url` |
| chrome kholo | hinglish | rule | `open_app` |
| vs code khol do | hinglish | rule | `open_app` |
| youtube pe lofi laga do | hinglish | rule | `youtube_search` |
| dbms normalization search karo | hinglish | rule | `web_search` |
| college portal kholo | hinglish | rule | `open_url` |

## 12. Open questions

- The alias table's contents are not specified. It needs the team's own
  application names before the golden set can assert them.
- "The college portal" is a per-user URL. Whether it comes from memory (F15),
  settings (F18) or a bookmark is undecided; until then it is a plain URL alias.
- The design spec does not say which search engine. This spec assumes the
  browser's default, by opening a search URL rather than an engine-specific API.
