"""Lightweight per-user JSON storage for Takover ping-pong high score.

Writes nothing to the Windows Registry; uses `%LOCALAPPDATA%/Takover/stats.json`
on Windows and `$XDG_STATE_HOME/takover/stats.json` elsewhere.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

STATS_DIR_NAME = "Takover"
STATS_FILE_NAME = "stats.json"
BEST_SCORE_KEY = "ping_pong_best"


def default_stats_path() -> Path:
    """Return the per-user stats.json path without touching the filesystem."""
    if sys.platform == "win32":
        raw_base = os.environ.get("LOCALAPPDATA")
        base = Path(raw_base) if raw_base else (Path.home() / "AppData" / "Local")
        return base / STATS_DIR_NAME / STATS_FILE_NAME

    raw_base = os.environ.get("XDG_STATE_HOME")
    base = Path(raw_base) if raw_base else (Path.home() / ".local" / "state")
    return base / "takover" / STATS_FILE_NAME


def load_best_score(path: Path) -> int:
    """Read the persisted high score, returning 0 on missing or invalid data."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if not isinstance(data, dict):
        return 0
    raw = data.get(BEST_SCORE_KEY)
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        return 0
    return raw


def save_best_score(path: Path, best: int) -> bool:
    """Atomically save the high score to `path`; returns True on success."""
    value = max(0, int(best))
    tmp_path = path.with_suffix(".tmp")
    payload = json.dumps({BEST_SCORE_KEY: value}, indent=2) + "\n"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, path)
    except OSError:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    return True
