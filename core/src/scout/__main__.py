"""Allow ``python -m scout``."""

from __future__ import annotations

import sys

from scout.main import run

if __name__ == "__main__":
    sys.exit(run())
