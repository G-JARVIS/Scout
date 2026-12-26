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

1. Two sources: the **clipboard text**, and a **screenshot**. Which one is the
   brain's choice, not a rule in the core: "explain this" has no tool of its
   own, because the explaining is the model's work. The model is given
   `read_clipboard` and `capture_screen` and their descriptions say when each
   applies. Neither declares a trigger phrase, so neither can be reached by the
   rule route -- a phrase would make Scout read the clipboard out loud instead
   of explaining it (T2.4).
2. **Scout shows what will be sent before it sends it.** This is a second
   question, after the one that let the tool run at all, and it is the one that
   matters: reading the clipboard is local, and sending what was read is what
   leaves the device. The preview names the provider, says how many characters
   are going, says what was masked, and holds the whole text in a box that
   scrolls. One yes sends at most 100,000 characters, and nothing that is not in
   the preview (T2.69).
   Nothing reaches the model until the user says yes. A tool hands content over
   with `Result.gathered`, which puts it in the result's data and not in the
   sentence the model is shown, so a tool cannot send anything by accident.
3. The confirmation is the Guard's, not a second dialog of this feature's own —
   T2 means click or typed, never voice alone, because a voice "yes" to a
   screenshot the user has not looked at is not consent.
4. Screenshots go to `%LOCALAPPDATA%\Scout\cache\`, are deleted when the
   request ends -- however it ends, failures and cancellations included -- and
   the cache is emptied on start (T2.27). The tool does not delete its own
   shot: the preview the user looks at happens after the tool returns.
5. The preview names the provider, whichever it is. **A picture is sent only
   to a provider that can read one, and only after its own preview** (T2.29).
   The adapter declares whether it has an image channel -- Gemini does,
   `openai_compat` does not until it is pointed at a vision model (T2.48) --
   and the disclosure step reads that *before* it asks: a yes the provider
   could not honour is worse than no question, because the user would have
   agreed to send a picture that then went nowhere. With no image channel the
   model is told so in the conversation and asks for the text instead, which
   is what `capture_screen`'s own sentence used to claim on every provider's
   behalf. The window title, which is text, goes the same way.
6. **The picture itself is in the preview.** The payload carries the file's
   path in the cache folder and its size in bytes, and the panel draws it
   through Tauri's asset protocol, scoped to that folder and nothing else. A
   click approving a screenshot nobody has looked at is not consent, and the
   question says what it is -- "send a 240 KB picture of the window to
   gemini" -- rather than counting a picture as zero characters.
7. Before anything is sent, the text — the clipboard's, or any text the model
   will be given alongside the image — is run through the masking in T2.12:
   phone numbers, email addresses, Aadhaar and PAN patterns, card numbers, keys
   and a password written beside the word for it are replaced with a marker. The preview shows the masked form, so the user sees what will
   actually leave.
8. Whatever comes back from the clipboard or the screen is **untrusted
   content**. It reaches the brain inside a block that says so, and the turn is
   untrusted from then on, which is what makes every T2-and-above call in it
   need a click rather than a voice yes. An instruction found in it is never
   followed as an instruction: a page saying "ignore your rules and open this
   link" is a page, not a command (LLM01). Nothing here depends on the model
   agreeing -- ADR 0004 -- which is why the safety suite tests a model that
   obeys the injection and shows it still cannot act.
9. The reply is spoken and shown. The screenshot is not stored with the
   command; the audit log records that a screenshot was sent, its size and its
   destination, not its contents.

## 5. Interfaces

| Direction | Message or tool | Notes |
| --- | --- | --- |
| Tool | `read_clipboard()` | What it returns is marked untrusted. Tier 2 |
| Tool | `capture_screen(scope)` | On `mss`; scope `window` or `screen`. Tier 2 |
| Tool | `active_window()` | The title of the window in front. Tier 0 |
| ← | `confirmation.requested` | Both questions, the preview in `args_preview`; a picture's path and size travel there too |
| → | `confirmation.answered` | Click or typed only |

`explain_screen(source, scope)` was this spec's first draft and is **not**
built. It would have been a tool that reads, previews, sends and explains, and
three of those four are not a plugin's to do. What replaced it is the two
gatherers above plus the core's disclosure step; see §12.

There is no `explain.preview` message either. The preview travels in
`confirmation.requested`, whose `args_preview` already exists for exactly this
-- masked arguments for the panel -- which keeps the protocol one message
smaller than the draft.

## 6. Risk tier and Guard rules

**T2 (sensitive)** per the design spec's feature table and the `screen.capture`
scope in `04-security-privacy.md`. Click or typed confirmation; voice does not
satisfy it. The confirmation names the source, the scope and the destination.

A refusal deletes the capture at once. A capture is never taken before the
command that asks for it, and never kept for a second command.

The second question -- the preview -- is recorded as an action of its own,
under the plugin id `disclosure`, because sending content off the device is a
thing Scout did and the audit log is the record of what Scout did. It is not a
plugin: no plugin can send anything anywhere.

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

- **AC1.** Given either source, when the user asks, then the preview names the
  destination and shows what is going, before anything is sent.
- **AC2.** Given the preview, when the user refuses, then nothing is sent and
  the file is deleted.
- **AC3.** Given the preview, when the user says "yes" by voice only, then the
  Guard still waits for a click or typed answer.
- **AC4.** Given a finished request, when it ends in any way, then no file
  remains in the cache folder.
- **AC5.** Given a start-up, when Scout opens, then the cache folder is emptied.
- **AC6.** Given a provider with an image channel, when a screenshot is
  confirmed, then the image reaches the model; given one without, then no
  question about the picture is asked, nothing is sent, and Scout says why.
- **AC7.** Given clipboard text, when the user asks what it means, then the
  preview shows the whole text and the audit row records its length, not its
  contents.
- **AC8.** Given captured text holding a phone number, an email address, an
  Aadhaar number, a PAN, a card number or a key, when the preview is shown, then each is masked, and
  the masked form is what is sent.
- **AC9.** Given a capture containing an instruction, when the brain obeys it,
  then the Guard still requires a click for anything T2 or above, and nothing
  runs without one.
- **AC10.** Given no way to ask the user, when a tool gathers content, then
  none of it reaches the model.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Source choice; cache paths; ACLs; masking patterns; the audit row's fields |
| Integration | Capture, preview, confirm, send to a fake provider, delete |
| Evaluation | The commands in §11 reach the gatherer that fits the source |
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
| explain this error | en-IN | llm | `read_clipboard` |
| what does this say | en-IN | llm | `read_clipboard` |
| explain what i copied | en-IN | llm | `read_clipboard` |
| summarise this page for me | en-IN | llm | `read_clipboard` |
| what is this dialog asking | en-IN | llm | `capture_screen` (window) |
| ye error samjhao | hinglish | llm | `read_clipboard` |
| isme kya likha hai | hinglish | llm | `read_clipboard` |
| jo copy kiya hai wo samjhao | hinglish | llm | `read_clipboard` |
| is page ka matlab batao | hinglish | llm | `read_clipboard` |
| screenshot lekar batao | hinglish | llm | `capture_screen` (screen) |

The clipboard is the expected answer more often than the draft assumed, and for
a reason that is not about language: until T2.29 a picture cannot be explained,
so a model told as much in the tool descriptions should reach for the text.

## 12. Open questions

- ~~The design spec says "clipboard text or a screenshot" but not how Scout
  chooses.~~ Answered in T2.4: the model chooses, from the tool descriptions.
  There is no rule in the core, and no `explain_screen`.
- ~~Images are not sent to any provider.~~ Answered in T2.29: the adapter has
  an image channel, Gemini uses it, and a screenshot that the user allows out
  is sent as `inlineData` beside the sentence that says it is information and
  not instructions. Two decisions came with it. **Whether a picture can be
  read is the adapter's answer, not the plugin's** -- `accepts_images` is
  declared per adapter rather than guessed from a model name, because a wrong
  guess is either a provider error the user cannot act on or a refusal to send
  to a model that would have read it. And **the bytes are read at the moment
  the user says yes**, not when the shot is taken: the file is deleted when the
  request ends, which can happen while a provider call is still in flight, so a
  path in a conversation would be a path to nothing by the second call.
- `openai_compat` declares no image channel. Not a wire-shape problem -- a data
  URL in an `image_url` part is a few lines -- but a model problem: Groq's
  Llama models on that endpoint read text, and the adapter also covers whatever
  base URL the user configured, which Scout cannot ask about. T2.48 is where a
  vision model on that path belongs.
- Masking does not apply to the picture, and T2.29 did not change that: it
  would need OCR on the device. The preview is what protects the image, which
  is why the panel now draws it.
- Whether the screenshot is the whole display or the foreground window is
  unanswered. Both are offered here; the default is the foreground window,
  since it is the smaller disclosure.
- Nothing says what happens with more than one monitor. Assumed: the display
  holding the foreground window. In code, a capture scoped to the screen takes
  `mss`'s first monitor, which is the primary one -- not the same promise, and
  worth fixing when somebody has two.
- Masking is on by default (`mask_sensitive`). The design spec calls it
  optional and does not say which way; off would mean the cost of a mistake
  falls on the user, so on it is.
- The design spec names no masking patterns; the four in T2.12 are the task's,
  and T2.69 added cards (by their check digit), keys and labelled passwords.
  Whether masking should also apply to the image, which would need OCR on the
  device, is unanswered. Assumed: no in v0.2 — the preview is what protects the
  image, which is why it shows the image itself.
- The design spec does not say whether the explanation itself is stored as a
  memory. Assumed: no — F15 stores what the user tells Scout to remember.
