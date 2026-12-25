"""Permission scopes in the words a person would use (T2.3).

`F10-plugin-system.md` §4.3: the approval screen shows what a plugin may touch
"in the words of `04-security-privacy.md` rather than the scope strings". A
screen that says `clipboard.read` is a screen nobody can give informed consent
on, and consent is the entire point of showing it.

Here rather than in the shell for two reasons: the shell must not be able to
invent a friendlier word for a permission than the one the core enforces, and a
scope that ships without words is caught by a test in the core rather than by a
user reading `tasks` off a panel.
"""

from __future__ import annotations

from typing import Final

from scout.sdk.context import SCOPES

__all__ = ["PERMISSION_WORDS", "in_plain_words"]

PERMISSION_WORDS: Final[dict[str, str]] = {
    "apps.launch": "Open and close applications",
    "browser.open": "Open pages in your browser",
    "browser.automate": "Fill in and click through web pages for you",
    "system.audio": "Change the volume and pause what is playing",
    "system.display": "Change the screen brightness",
    "system.power": "Sleep, lock or shut down the computer",
    "clipboard.read": "Read what you have copied",
    "clipboard.write": "Put things on your clipboard",
    "screen.capture": "Take a picture of your screen",
    "keyboard.type": "Type on your keyboard",
    "notify": "Show you notifications",
    "memory.read": "Read what Scout remembers about you",
    "memory.write": "Add to what Scout remembers about you",
    "tasks": "Read and change your tasks and reminders",
    "modes": "Start and stop your workspace modes",
}
"""One sentence per scope, in the second person: it is a question to the user.

Deliberately blunt. "Read what you have copied" is what `clipboard.read` means
on a machine where the clipboard holds a password, and a kinder wording would
be a less true one.
"""

TARGETED: Final[dict[str, str]] = {
    "net": "Reach {target} over the internet",
    "fs.read": "Read files in {target}",
    "fs.write": "Save and change files in {target}",
}
"""The scopes that carry a target. The target is shown: `fs.write` to the
Downloads folder and `fs.write` to the whole user profile are not the same
question."""


def in_plain_words(scope: str) -> str:
    """What this scope lets a plugin do, for the approval screen.

    An unknown scope is returned as itself rather than hidden: a manifest
    cannot get one past validation, so seeing one means something is wrong, and
    the user should see that rather than a blank line.
    """
    known = PERMISSION_WORDS.get(scope)
    if known is not None:
        return known
    base, _, target = scope.partition(":")
    pattern = TARGETED.get(base)
    if pattern is not None and target:
        return pattern.format(target=target)
    return scope


def _every_scope_is_covered() -> None:
    """Called by the tests, not at import: no module-level side effects."""
    missing = [scope for scope in SCOPES if scope not in PERMISSION_WORDS]
    if missing:  # pragma: no cover - the test is the caller
        raise AssertionError(f"no words for {missing}")
