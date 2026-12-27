"""Allow ``python -m scout``."""

from __future__ import annotations

import sys

from scout.native import start_numpy

start_numpy()  # before anything else loads it: the variable is read once

from scout.main import run  # noqa: E402

if __name__ == "__main__":
    sys.exit(run())
