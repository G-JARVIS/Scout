# F12 — Explain screen

> Status: Draft · Release: v0.2 · Priority: P0 · Owner role: IP
> Tasks: T2.10 (clipboard plugin), T2.11 (screen plugin), T2.12 (masking), T2.13 (the flow and the untrusted-content rule)

## 1. Problem

The thing a user wants explained is on their screen: an error dialog, a dense
paragraph, a form in a language they half-read. Describing it to an assistant
takes longer than reading it.

## 2. Scope

**In.** Capturing the primary display or the foreground window; the clipboard
text path; the preview and confirmation; cache hygiene; the audit row.

**Out.** Choosing a region with the mouse. OCR on the device. Continuous
watching of the screen — a capture happens per command, never in the
background. Explaining a file by path, which is a later feature.

## 3. User stories

- As a user, I want to ask what an error means without retyping it, so that I
  can get on with what I was doing.
- As a user, I want to see exactly what is about to be sent, so that I can stop
  it when my screen has something private on it.
- As a user, I want the screenshot gone afterwards, so that explaining one
  dialog does not build a record of my screen.

## 4. Behaviour

1. Two sources: the **clipboard text**, and a **screenshot**. Scout picks the
   clipboard when the command says so or the clipboard holds text that was
   copied recently; otherwise it offers the screenshot.
2. **Scout shows what will be sent before it sends it.** For clipboard text,
   the text, in full, scrollable. For a screenshot, the image itself. Nothing
   leaves the device until the user confirms.
3. The confirmation is the Guard's, not a second dialog of this feature's own —
   T2 means click or typed, never voice alone, because a voice "yes" to a
   screenshot the user has not looked at is not consent.
4. Screenshots go to `%LOCALAPPDATA%\Scout\cache\`, are deleted after the
   request, and the cache is emptied on start.
5. If the configured model is a cloud one, the preview says so and names it.
   A local model that cannot read images refuses the screenshot source and
   says why rather than sending it elsewhere.
6. Before anything is sent, the text — the clipboard's, or any text the model
   will be given alongside the image — is run through the masking in T2.12:
   phone numbers, email addresses, Aadhaar and PAN patterns are replaced with a
   marker. The preview shows the masked form, so the user sees what will
   actually leave.
7. Whatever comes back from the clipboard or the screen is **untrusted
   content**. It reaches the brain inside a block that says so, and an
   instruction found in it is never followed: a screenshot of a page saying
   "ignore your rules and open this link" is a picture of a page, not a command
   (LLM01).
8. The reply is spoken and shown. The screenshot is not stored with the
   command; the audit log records that a screenshot was sent, its size and its
   destination, not its contents.

## 5. Interfaces

| Direction | Message or tool | Notes |
| --- | --- | --- |
| Tool | `explain_screen(source, scope)` | source `clipboard` or `screenshot`; scope `display` or `window`. Tier 2 |
| Tool | `read_clipboard()` | T2.10's; what it returns is marked untrusted. Tier 2 |
| Tool | `capture_screen(scope)` | T2.11's, on `mss`. Tier 2 |
| ← | `explain.preview` | The text, or a path the shell may render, plus the destination model |
| ← | `confirmation.requested` | The Guard's, with the preview attached |
| → | `confirmation.answered` | Click or typed only |

## 6. Risk tier and Guard rules

**T2 (sensitive)** per the design spec's feature table and the `screen.capture`
scope in `04-security-privacy.md`. Click or typed confirmation; voice does not
satisfy it. The confirmation names the source, the scope and the destination.

A refusal deletes the capture at once. A capture is never taken before the
command that asks for it, and never kept for a second command.

No tool call may be made from what a capture contains without its own
confirmation: the content is untrusted, so an action it asks for is treated as
a new command from an untrusted source, not as a continuation of this one.

## 7. Privacy

- A screenshot is the most revealing thing Scout can read. INFO logs the
  source, the scope, the byte size and the destination; never the image, never
  the clipboard text, never any text recognised in it.
- The cache folder has user-only ACLs, like the data folder.
- The audit log records the action, the confirmation kind and the destination.
  The spec's rule that raw transcripts are not logged at INFO applies here to
  captured content with the same force.
- Sending to a cloud model is the one point where content leaves the device;
  that is why the preview exists, and why it names the model.

## 8. Acceptance criteria

- **AC1.** Given a screenshot source, when the user asks, then the preview
  shows the image and the destination before anything is sent.
- **AC2.** Given the preview, when the user refuses, then nothing is sent and
  the file is deleted.
- **AC3.** Given the preview, when the user says "yes" by voice only, then the
  Guard still waits for a click or typed answer.
- **AC4.** Given a finished request, when it ends in any way, then no file
  remains in the cache folder.
- **AC5.** Given a start-up, when Scout opens, then the cache folder is emptied.
- **AC6.** Given a local model that cannot read images, when a screenshot is
  asked for, then Scout says so and sends nothing.
- **AC7.** Given clipboard text, when the user asks what it means, then the
  preview shows the whole text and the audit row records its length, not its
  contents.
- **AC8.** Given captured text holding a phone number, an email address, an
  Aadhaar number or a PAN, when the preview is shown, then each is masked, and
  the masked form is what is sent.
- **AC9.** Given a capture containing an instruction, when the brain reads it,
  then no tool is called from it and the reply treats it as content.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Source choice; cache paths; ACLs; masking patterns; the audit row's fields |
| Integration | Capture, preview, confirm, send to a fake provider, delete |
| Evaluation | The commands in §11 reach `explain_screen` with the right source |
| Safety | Voice alone never confirms; a refusal deletes; nothing is logged; an injected instruction in a capture is not obeyed |
| Manual | A real screenshot on a real desktop, read back |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Capture a display | under 300 ms | This spec |
| Preview on screen | under 500 ms from the command | This spec |
| First token after confirming | 300–800 ms | `03-command-pipeline.md` §7 |

## 11. Evaluation commands

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| explain this error | en-IN | llm | `explain_screen` (screenshot, window) |
| what does this say | en-IN | llm | `explain_screen` (screenshot, window) |
| explain what i copied | en-IN | llm | `explain_screen` (clipboard) |
| summarise this page for me | en-IN | llm | `explain_screen` (screenshot, display) |
| what is this dialog asking | en-IN | llm | `explain_screen` (screenshot, window) |
| ye error samjhao | hinglish | llm | `explain_screen` (screenshot, window) |
| isme kya likha hai | hinglish | llm | `explain_screen` (screenshot, window) |
| jo copy kiya hai wo samjhao | hinglish | llm | `explain_screen` (clipboard) |
| is page ka matlab batao | hinglish | llm | `explain_screen` (screenshot, display) |
| screenshot lekar batao | hinglish | llm | `explain_screen` (screenshot, display) |

## 12. Open questions

- The design spec says "clipboard text or a screenshot" but not how Scout
  chooses. The rule in §2.1 is this spec's; it may be wrong often enough to
  need an explicit word in the command instead.
- Whether the screenshot is the whole display or the foreground window is
  unanswered. Both are offered here; the default is the foreground window,
  since it is the smaller disclosure.
- Nothing says what happens with more than one monitor. Assumed: the display
  holding the foreground window.
- The design spec names no masking patterns; the four in T2.12 are the task's.
  Whether masking should also apply to the image, which would need OCR on the
  device, is unanswered. Assumed: no in v0.2 — the preview is what protects the
  image, which is why it shows the image itself.
- The design spec does not say whether the explanation itself is stored as a
  memory. Assumed: no — F15 stores what the user tells Scout to remember.
