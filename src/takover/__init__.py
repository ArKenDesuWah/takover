"""Takover: Episode Zero desktop system tray host."""

from __future__ import annotations

EPISODE = "ep0"
__version__ = "1.0.0"


def main() -> int:
    from takover.app.host import run

    return run()


__all__ = ["EPISODE", "__version__", "main"]
