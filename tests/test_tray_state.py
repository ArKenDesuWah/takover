"""Tests for pure tray menu specs, bite status progression, and CLI parsing."""

from __future__ import annotations

from pathlib import Path

from deskwah.core.persona import get_default_profile
from deskwah.core.tray_state import (
    TOTAL_BITES,
    MenuActionId,
    build_tray_menu_items,
    parse_cli_args,
    status_label_for_bites,
)


def test_build_tray_menu_items_variants() -> None:
    profile = get_default_profile()

    # Single cookie menu
    single = build_tray_menu_items(profile)
    assert [item.id for item in single] == [MenuActionId.STATUS, MenuActionId.EXIT]
    status, exit_item = single
    assert not status.enabled
    assert status.label == "You dropped a cookie here..."
    assert not status.separator_before
    assert exit_item.enabled
    assert exit_item.label == "Paku Paku"
    assert exit_item.separator_before

    # Multi-cookie menu adds BAKU BAKU!
    multi = build_tray_menu_items(profile, multi_cookie=True)
    assert [item.id for item in multi] == [
        MenuActionId.STATUS,
        MenuActionId.EXIT,
        MenuActionId.EXIT_ALL,
    ]
    assert multi[2].enabled
    assert multi[2].label == "BAKU BAKU!"
    assert not multi[2].separator_before

    # Tray-cookie menu inserts Take out before Paku Paku
    with_take_out = build_tray_menu_items(profile, multi_cookie=True, include_take_out=True)
    assert [item.id for item in with_take_out] == [
        MenuActionId.STATUS,
        MenuActionId.TAKE_OUT,
        MenuActionId.EXIT,
        MenuActionId.EXIT_ALL,
    ]
    assert with_take_out[1].label == "Take out"
    assert with_take_out[1].separator_before is True
    assert with_take_out[2].separator_before is False


def test_status_label_for_bites_progression() -> None:
    profile = get_default_profile()
    assert TOTAL_BITES == 4
    assert status_label_for_bites(profile, 0) == "You dropped a cookie here..."
    assert status_label_for_bites(profile, 1) == "You took a bite..."
    assert status_label_for_bites(profile, 2) == "Halfway gone..."
    assert status_label_for_bites(profile, 3) == "Just one bite left..."


def test_parse_cli_args() -> None:
    assert parse_cli_args([]).self_test is False
    assert parse_cli_args([]).self_test_report is None

    st_plain = parse_cli_args(["--self-test"])
    assert st_plain.self_test is True
    assert st_plain.self_test_report is None

    st_file = parse_cli_args(["--self-test", "out/report.txt"])
    assert st_file.self_test is True
    assert st_file.self_test_report == Path("out/report.txt")

    st_eq = parse_cli_args(["--self-test=report.txt", "--platform", "offscreen"])
    assert st_eq.self_test is True
    assert st_eq.self_test_report == Path("report.txt")
