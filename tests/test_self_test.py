"""Tests for `--self-test` verification mode."""

from __future__ import annotations

from pathlib import Path

from deskwah.app.self_test import evaluate_self_test, run_self_test


def test_evaluate_self_test_passes(qapp) -> None:
    result = evaluate_self_test()
    assert result.passed is True
    names = [check.name for check in result.checks]
    assert names == [
        "version",
        "default_profile",
        "tray_menu_model",
        "ico_sizes",
        "qicon_load",
        "physics_world",
    ]


def test_run_self_test_writes_report(qapp, tmp_path: Path) -> None:
    report_file = tmp_path / "self_test_report.txt"
    exit_code = run_self_test(report_file)
    assert exit_code == 0
    content = report_file.read_text(encoding="utf-8")
    assert "self-test: PASS" in content
    assert "[OK] ico_sizes:" in content
