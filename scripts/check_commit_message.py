"""Checks a commit message before it is written (T0.16).

Three rules from ``AGENTS.md``:

1. The subject is a Conventional Commit: ``type(scope): subject``, imperative,
   lower case, no trailing period.
2. No ``Co-authored-by`` trailer, of any kind.
3. No blocked word anywhere in the message.

Installed by pre-commit as a ``commit-msg`` hook, so it runs before the commit
exists and the fix is to edit the message, not rewrite history.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from blocked_words import load_blocked_words, source_description

TYPES = ("feat", "fix", "docs", "refactor", "test", "chore", "perf", "build", "ci")

SUBJECT = re.compile(
    r"^(?P<type>" + "|".join(TYPES) + r")"
    r"(?P<scope>\([a-z0-9._/-]+\))?"
    r"(?P<breaking>!)?"
    r": (?P<subject>[a-z].*)$"
)

# git writes these itself; they are not ours to police.
GENERATED = ("merge ", "revert ", "fixup!", "squash!", "amend!")

MAX_SUBJECT = 72


def _check_subject(subject: str) -> list[str]:
    problems: list[str] = []
    match = SUBJECT.match(subject)
    if match is None:
        problems.append(
            f"subject is not a Conventional Commit: {subject!r}\n"
            f"    expected type(scope): subject, lower case, imperative\n"
            f"    types: {', '.join(TYPES)}"
        )
        return problems
    if subject.endswith("."):
        problems.append("subject ends with a period")
    if len(subject) > MAX_SUBJECT:
        problems.append(f"subject is {len(subject)} characters, over the {MAX_SUBJECT} limit")
    return problems


def _check_trailers(message: str) -> list[str]:
    if re.search(r"^\s*co-authored-by\s*:", message, re.IGNORECASE | re.MULTILINE):
        return ["message carries a Co-authored-by trailer, which this repository does not use"]
    return []


def _check_words(message: str, words: list[str]) -> list[str]:
    found = [word for word in words if re.search(rf"\b{re.escape(word)}\b", message, re.IGNORECASE)]
    if found:
        return [f"message contains {len(found)} blocked word(s) from {source_description()}"]
    return []


def check(message: str, words: list[str]) -> list[str]:
    """Return every problem with this message; an empty list means it is fine."""
    body = "\n".join(
        line for line in message.splitlines() if not line.lstrip().startswith("#")
    ).strip()
    if not body:
        return ["message is empty"]

    subject = body.splitlines()[0].strip()
    if subject.lower().startswith(GENERATED):
        return []

    return [*_check_subject(subject), *_check_trailers(body), *_check_words(body, words)]


def main(argv: list[str]) -> int:
    """Check the message file named by ``argv[0]``."""
    if len(argv) != 1:
        sys.stderr.write("usage: check_commit_message.py <commit-message-file>\n")
        return 2

    message = Path(argv[0]).read_text(encoding="utf-8")
    problems = check(message, load_blocked_words())
    if not problems:
        return 0

    sys.stderr.write("commit message rejected:\n")
    for problem in problems:
        sys.stderr.write(f"  - {problem}\n")
    sys.stderr.write("\nEdit the message and commit again. Do not use --no-verify.\n")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
