"""Package entry point for `python -m deskwah` and PyInstaller."""

from __future__ import annotations

import sys

from deskwah import main

if __name__ == "__main__":
    raise SystemExit(main())
