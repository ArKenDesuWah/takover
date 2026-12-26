"""Tests for MascotProfile and pure-Python core boundaries."""

from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path

from deskwah.core.persona import DEFAULT_PROFILE, get_default_profile, validate_profile


def test_default_profile_is_valid() -> None:
    profile = get_default_profile()
    assert profile is DEFAULT_PROFILE
    assert profile.id == "takodachi"
    assert profile.status_label == "You dropped a cookie here..."
    assert profile.status_bite_1_label == "You took a bite..."
    assert profile.status_bite_2_label == "Halfway gone..."
    assert profile.status_bite_3_label == "Just one bite left..."
    assert profile.exit_label == "Paku Paku"
    assert profile.exit_all_label == "BAKU BAKU!"
    assert profile.gift_idle_label == "A mysterious gift..."
    assert profile.keep_in_tray_label == "Keep in tray"
    assert profile.open_box_label == "Open gift box"
    assert profile.put_cookie_in_tray_label == "Put in tray"
    assert profile.take_out_cookie_label == "Take out"
    assert profile.drop_into_tray_mode_label == "Drop into tray"
    assert profile.put_away_label == "Yeet it into the void"
    assert profile.put_away_with_cookies_label == "BAKU BAKU! then yeet it into the void"
    assert "gift box" in profile.tooltip
    assert validate_profile(profile) == []


def test_validate_profile_catches_blank_fields() -> None:
    broken = replace(DEFAULT_PROFILE, exit_label="   ", tooltip="")
    errors = validate_profile(broken)
    assert len(errors) == 2
    assert any("exit_label" in err for err in errors)
    assert any("tooltip" in err for err in errors)


def test_core_layer_has_no_qt_or_win32_imports() -> None:
    core_dir = Path(__file__).resolve().parent.parent / "src" / "deskwah" / "core"
    forbidden = {"PySide6", "winreg", "ctypes"}

    for py_file in core_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".", 1)[0]
                    assert root not in forbidden, f"{py_file.name} imports forbidden module {root}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".", 1)[0]
                assert root not in forbidden, f"{py_file.name} imports forbidden module {root}"
