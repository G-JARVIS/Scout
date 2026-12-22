"""Fails if a tracked file path contains a blocked word (T0.16).

A commit message can be amended; a file name is in the tree, the history and
every clone. This runs in CI, where the list comes from the ``BLOCKED_WORDS``
repository variable, and locally from ``.git-blocked-words``.

    python scripts/check_paths.py [--require-list]

``--require-list`` makes a missing list a failure rather than a skip. CI passes
it, because a check that silently passes when it is misconfigured is worse than
no check.
"""

from __future__ import annotations

import subprocess
import sys

from blocked_words import load_blocked_words, repository_root, source_description


def tracked_paths() -> list[str]:
    """Every path git is tracking, as git reports it."""
    # A fixed argument list, no shell and no user input: the only thing that
    # can vary is what git reports.
    result = subprocess.run(
        ["git", "ls-files", "-z"],  # noqa: S607 — git is expected on PATH in CI and on a dev machine
        cwd=repository_root(),
        capture_output=True,
        check=True,
        text=True,
        timeout=60,
    )
    return [path for path in result.stdout.split("\0") if path]


def offending_paths(paths: list[str], words: list[str]) -> list[str]:
    """Paths containing any blocked word, matched case-insensitively."""
    return sorted({path for path in paths for word in words if word in path.lower()})


def main(argv: list[str]) -> int:
    """Check every tracked path. Returns a process exit code."""
    require_list = "--require-list" in argv
    words = load_blocked_words()

    if not words:
        message = f"no blocked-word list found ({source_description()})"
        if require_list:
            sys.stderr.write(f"error: {message}\n")
            return 1
        sys.stderr.write(f"warning: {message}; skipping the path check\n")
        return 0

    paths = tracked_paths()
    offenders = offending_paths(paths, words)
    if offenders:
        sys.stderr.write(f"{len(offenders)} tracked path(s) contain a blocked word:\n")
        for path in offenders:
            sys.stderr.write(f"  - {path}\n")
        sys.stderr.write("\nRename them with git mv and commit again.\n")
        return 1

    sys.stdout.write(f"checked {len(paths)} tracked paths against {len(words)} blocked words\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
