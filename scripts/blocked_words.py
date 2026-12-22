"""Loads the blocked-word list.

The list itself is deliberately **not** in the repository: writing it down here
would put the very words it exists to keep out into the history it is meant to
keep them out of. There are two sources, in order:

1. ``BLOCKED_WORDS`` in the environment — how CI gets it, from a repository
   variable.
2. ``.git-blocked-words`` in the repository root — how a developer machine gets
   it. The file is ignored by git.

Either form is a comma or newline separated list. Blank lines and ``#`` comments
are ignored. ``scripts/dev-setup.ps1`` writes the file from the repository
variable when the GitHub CLI is signed in, so there is one source of truth.
"""

from __future__ import annotations

import os
from pathlib import Path

ENV_VAR = "BLOCKED_WORDS"
LIST_FILENAME = ".git-blocked-words"


def _parse(raw: str) -> list[str]:
    words: list[str] = []
    for line in raw.replace(",", "\n").splitlines():
        word = line.strip().lower()
        if word and not word.startswith("#"):
            words.append(word)
    return sorted(set(words))


def repository_root() -> Path:
    """The repository root, derived from this file's location."""
    return Path(__file__).resolve().parent.parent


def load_blocked_words() -> list[str]:
    """Return the blocked words, lower case, or an empty list if none is set."""
    from_env = os.environ.get(ENV_VAR)
    if from_env:
        return _parse(from_env)

    list_file = repository_root() / LIST_FILENAME
    if list_file.is_file():
        return _parse(list_file.read_text(encoding="utf-8"))

    return []


def source_description() -> str:
    """Where the list came from, for an error message to point at."""
    if os.environ.get(ENV_VAR):
        return f"the {ENV_VAR} environment variable"
    if (repository_root() / LIST_FILENAME).is_file():
        return LIST_FILENAME
    return "nowhere: neither the environment variable nor the file is present"
