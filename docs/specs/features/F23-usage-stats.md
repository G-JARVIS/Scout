# F23 — Usage stats

> Status: Draft · Release: v0.3 · Priority: P2 · Owner role: BD
> Tasks: T3.16 (the counters), T3.17 (the dashboard) — both done

## 1. Problem

The v1 targets are about daily use: twenty commands a day, nine in ten working,
about 1.2 s for a simple one. Nobody can say whether they are met, because nothing
counts and nothing leaves the laptop. The user cannot see it for themselves either.

## 2. Scope

**In.** Counting commands, successes, time and tokens for each day, on the device.
A dashboard that shows them.

**Out.** Sending any of it anywhere. Which commands were used or what was said.
Comparing users. Crash counting (§12). The performance benchmark (T3.23), which
measures stages on the reference laptop and is not a user's own day.

## 3. User stories

- As a user, I want to see how often Scout got it right, so that I can tell whether
  it is worth using.
- As a user on a free tier, I want to see today's tokens against my limit, so that
  running out is not a surprise.
- As a member of the team, I want a friend to be able to send me their numbers if
  they choose, so that we know if the beta works.

## 4. Behaviour

1. When a command finishes, the core adds to that day's row in `metrics_daily`:
   one to `commands`, one to `ok` if it ended `ok`, and works out the average time
   again. The day is the one the command was asked on.
2. The day is the user's own, in `settings.timezone`, as it already is for tokens.
3. A cancelled turn that recorded no command counts as nothing. Neither does the
   start-up briefing.
4. **Success rate is `ok` over `commands`.** Failed, refused and cancelled all count
   as not ok, because the table keeps two numbers and cannot tell them apart later.
   The dashboard names it "finished without a problem", since a refusal is often
   Scout doing its job.
5. The dashboard shows today, the last 7 days and the last 30: commands a day, that
   share, the time a command took, and tokens against the daily budget.
6. For days whose commands are still kept (90 days by default), the dashboard also
   shows the **median** time for each route, worked out from `commands`. Targets are
   medians and `metrics_daily` holds an average, and one slow command moves an
   average a long way.
7. **Commands that waited for an answer are left out of the times.**
   `commands.total_ms` includes the wait (`03-command-pipeline.md` §7), and that is
   the user being careful, not Scout being slow.
8. The dashboard opens from the tray ("Usage and privacy") and updates when a command finishes (`metrics.updated`). With nothing
   to show it says so and draws no empty chart.
9. The first time this runs, the days still in `commands` are counted once, so the
   dashboard does not start blank.

## 5. Interfaces

| Direction | Message or tool | Notes |
| --- | --- | --- |
| → | `query` | `resource: "metrics"`, `filter.days` from 1 to 90 |
| ← | `query.result` | `kind: "day"` for each day, `kind: "route"` for each median over 1, 7 and 30 days with how many commands it came from, and `kind: "budget"` |
| ← | `metrics.updated` | The day's row after a command. An open dashboard asks again, since the medians are not in it |

This feature adds no tools.

## 6. Risk tier and Guard rules

No tier: it counts and shows. No tool reads the numbers, and nothing in Scout
decides anything by them except the token budget, which works today (F8 §6).

## 7. Privacy

- Only counts and times are kept. No command text, no plugin name.
- Nothing is uploaded, and there is no switch that would. A friend who wants to
  share uses the export (F18) -- which holds **everything**, not only these numbers
  (§12).
- Rows are kept a year (`06-data-model.md` §2) and go with "delete everything".

## 8. Acceptance criteria

- **AC1.** Given ten finished commands of which eight ended `ok`, when the dashboard
  opens, then it shows ten commands and 80%.
- **AC2.** Given a command that finishes at 23:59 and one at 00:01 in the user's
  zone, when they are counted, then they are on two days.
- **AC3.** Given a command that waited for a confirmation, when times are shown,
  then it is counted as a command and left out of them.
- **AC4.** Given an open dashboard, when a command finishes, then the numbers change
  without it being reopened.
- **AC5.** Given commands removed by retention, when an older day is shown, then its
  counts are still right and no median is claimed for it.
- **AC6.** Given tokens used today, when the dashboard opens, then they are shown
  against the budget in force.
- **AC7.** Given no commands yet, when the dashboard opens, then it says so.
- **AC8.** Given any use of this feature, when it runs, then nothing is sent off the
  device.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Counting by outcome; the edge of a day; average and median; leaving out waits |
| Integration | Commands through the real pipeline to the row and the frame |
| Shell | The empty state; every chart also readable as text |
| Evaluation | The commands in §11 call no tool |
| Safety | No text from a command in the row, the frame or the log |
| Manual | A week of real use against the numbers |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Counting one command | under 5 ms, after the reply | This spec |
| Dashboard open, 30 days | under 300 ms | This spec |

## 11. Evaluation commands

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| how many commands did i run today | en-IN | llm | none, the panel shows it |
| show my usage | en-IN | llm | none, the panel shows it |
| how many tokens are left | en-IN | llm | none, the panel shows it |
| how fast are you | en-IN | llm | none |
| how often do you get it wrong | en-IN | llm | none |
| aaj kitne command chalaye | hinglish | llm | none, the panel shows it |
| mera usage dikhao | hinglish | llm | none, the panel shows it |
| kitne token bache hain | hinglish | llm | none, the panel shows it |
| tum kitne fast ho | hinglish | llm | none |
| kitni baar galat hote ho | hinglish | llm | none |

Without a tool, the model must say it does not know and point at the dashboard. An
invented number would break the "honest" trait (`00-product.md` §5).

These stay out of the golden set for now (F17 §11).

## 12. Open questions

- **What is a success?** `01-features.md` asks too. `ok` means that nothing failed,
  not that it was what the user wanted: a misheard command that ran is `ok`. Only
  the user knows, and the `feedback` table is there for a thumb up or down, but no
  feature collects one -- while `07-quality.md` §4 has the team read it every
  Sunday. **It needs a home: here, in F17, or its own task.**
- Should refused and cancelled be counted apart? That needs new columns, and so a
  migration. Assumed: not in v0.3.
- **Sharing.** The design spec has friends share numbers "through export", and that
  export is the whole database. Asking a friend for it is asking for their
  transcripts. Assumed: a small file with these numbers only is worth adding, and is
  not in this spec's scope until agreed.
- "99% of sessions without a crash" is a v1 target that nothing measures. Assumed:
  not here.
- Which figure counts against "about 1.2 s"? Assumed: the median of the rule route.
- Can the user reset the numbers? Assumed: only with "delete everything".
