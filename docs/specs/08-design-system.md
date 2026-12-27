# 08 — Design system

> Source: [`docs/design/scout-design-spec.md`](../design/scout-design-spec.md) —
> Interface design.

How Scout looks, moves and sounds. The design spec gives the direction; the values
marked *ours* were chosen to follow it, and are the ones to change when a screen shows
that they are wrong. Built in T3.33. The orb's states and the messages behind them are
F9's.

## 1. Colour

Dark first, light second. Everything is a neutral grey except one accent.

| Token | Dark | Light | Used for |
| --- | --- | --- | --- |
| `bg` | `#0B0B0F` | `#F6F6F8` | The window |
| `raised` | `#16161D` | `#FFFFFF` | Cards, menus, inputs |
| `glass` | `#16161D` at 72% | `#FFFFFF` at 72% | Panels, over a subtle blur |
| `hairline` | white at 10% | black at 10% | 1 px borders of panels and cards |
| `edge` | `#70707D` | `#85858F` | Borders of buttons, inputs and switches |
| `text` | `#F4F4F6` | `#17171C` | Reading |
| `text-quiet` | `#A9A9B4` | `#5B5B66` | Labels, times, help |
| `accent` | `#2563EB` to `#7C3AED` | the same | The orb, focus and primary actions, and **nothing else** |
| `focus` | `#6D8DFF` | `#2563EB` | The focus ring |
| `asking` | `#F5B041` | `#B45309` | The orb while it waits for a confirmation |

The dark `bg` is the design spec's; the other values are ours.

- A failure is said in words, with an icon. There is no red, and no green for success.
- Depth comes from `raised` and a soft shadow, not from more colours.
- A `hairline` is too faint to mark something to click, so a control has an `edge`.
- Contrast is WCAG AA: 4.5 to 1 for text and 3 to 1 for borders of controls and focus.
  The lowest pair here is `asking` on the light window, at 4.65. White on the accent is
  5.17 at its blue end and 5.70 at its violet end.
- `glass` may stand over anything, so its text is measured against the panel with the
  brightest and the darkest thing behind it. Without blur it is solid `raised`.

## 2. Type

Inter, shipped with the app (131 KB, SIL Open Font License) and never fetched. Devanagari falls back to the font
Windows has for it (Nirmala UI).

| Size | Line height | Used for |
| --- | --- | --- |
| 13 px | 20 px | Labels, times, help |
| 15 px | 24 px | Reading: the conversation, settings, buttons |
| 20 px | 28 px | A panel's title, the question on a confirmation |
| 28 px | 36 px | One line on a setup screen |

Four sizes and no others. No all-caps. Weight 400, and 600 for titles and buttons.

## 3. Shape and space

- Glass panels with a 1 px hairline border. Corners are 16 px on panels and 12 px on
  cards, inputs and buttons.
- Space in steps of 4 px. 16 px inside a card and 24 px inside a panel.
- A thing to click is at least 32 px high.

## 4. The orb

It is the hero, and the only thing that moves without being asked.

| State (F9) | What it does |
| --- | --- |
| `idle` | Breathes: slow, small, dim |
| `listening` | Follows the microphone's level |
| `transcribing`, `thinking`, `acting` | Turns slowly, and does not follow anything |
| `confirming` | Turns amber and holds still |
| `speaking` | Pulses with Scout's voice |
| disconnected | Grey, and does not breathe |

In `acting`, light also travels round its edge, so that doing something does not look
like thinking about it. With "animation effects" off in Windows, each state is a still
picture of itself. A computer without WebGL shows a plain circle in the state's colour.

- 60 frames a second, using under 5% of the processor on the reference laptop,
  measured and not assumed. It stops drawing when it is not visible.
  Measured so far on one laptop (i5-12500H, Iris Xe), every process of the shell counted:
  idle 1.6%, acting 1.3% and listening 3.1%. The frames were counted while acting: 60 a
  second. The reference laptop has not been measured.
- Colour is never the only sign: every state also has its name in text for a screen
  reader, and the confirmation has its own card.
- The core sends the microphone's level and the voice's level, 20 times a second and
  only while recording or speaking (`state.changed`). The orb draws the frames between.

## 5. Motion

| What | How long |
| --- | --- |
| A control changing | 150 ms |
| A card or a panel coming or going | 200 ms |
| The orb changing state | 250 ms |

Ease-out, and nothing bouncy. With "reduce motion" on in Windows, panels appear
without moving, and the orb shows its state by colour and brightness without
breathing, turning or pulsing.

## 6. Sound

One soft chime on wake and one on done, each a quarter of a second: two notes going up,
and two going down. The settings `chime_on_wake` and `chime_on_done` turn them off, and
neither plays while Scout is muted.

- The wake chime is for the wake word. Somebody holding the hotkey knows they are heard.
- The done chime is for a command that worked and has no spoken reply: a reply that was
  read aloud has already said so (ours).
- The recording starts beside the wake chime and does not wait for it. The model that
  hears speech does not take either chime for speech, even when the microphone hears it
  as loudly as it was played. A test holds that.

## 7. Words

Calm and short. No emojis, no exclamation marks, no jargon. A button says what it
does ("Allow", "Move the file"), and a question names the thing it is about.

## 8. Keyboard and accessibility

- Everything works from the keyboard, in the order it is read. Esc stops
  what is running. If nothing is, it closes what is open, and then puts Scout's window
  away.
- The focus ring is always visible when the keyboard is used: 2 px, 2 px away.
- A confirmation takes the focus, and "Allow" is never the button that Enter presses
  before the user has moved to it.
- Windows' high contrast colours win over all of §1.

## 9. In the code

`desktop/src/ui/` holds the values (`tokens.css`) and the parts every screen is made of:
buttons, fields, switches, cards, panels and notices. A test compares the values with the
tables above and works out the contrast. A field or a switch without a name does not
compile. `desktop/gallery.html` shows the parts in both themes while developing, and is
not in the build.

The theme setting is dark, light, or the same as Windows. Dark is the default.
