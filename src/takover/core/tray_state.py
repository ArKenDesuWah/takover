"""Pure tray presentation model and CLI argument parsing (no Qt imports)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from takover.core.persona import MascotProfile

TOTAL_BITES = 4


class MenuActionId(StrEnum):
    STATUS = "status"
    TAKE_OUT = "take_out"
    EXIT = "exit"
    EXIT_ALL = "exit_all"


@dataclass(frozen=True, slots=True)
class TrayMenuItem:
    id: MenuActionId
    label: str
    enabled: bool
    separator_before: bool = False


@dataclass(frozen=True, slots=True)
class LaunchOptions:
    self_test: bool = False
    self_test_report: Path | None = None


def status_label_for_bites(profile: MascotProfile, bites: int) -> str:
    """Return the tray status text corresponding to how many bites were taken."""
    if bites <= 0:
        return profile.status_label
    if bites == 1:
        return profile.status_bite_1_label
    if bites == 2:
        return profile.status_bite_2_label
    return profile.status_bite_3_label


def build_tray_menu_items(
    profile: MascotProfile,
    *,
    multi_cookie: bool = False,
    include_take_out: bool = False,
) -> tuple[TrayMenuItem, ...]:
    """Build the ordered Episode Zero tray menu specification."""
    items: list[TrayMenuItem] = [
        TrayMenuItem(
            id=MenuActionId.STATUS,
            label=profile.status_label,
            enabled=False,
        ),
    ]
    if include_take_out:
        items.append(
            TrayMenuItem(
                id=MenuActionId.TAKE_OUT,
                label=profile.take_out_cookie_label,
                enabled=True,
                separator_before=True,
            )
        )
    items.append(
        TrayMenuItem(
            id=MenuActionId.EXIT,
            label=profile.exit_label,
            enabled=True,
            separator_before=not include_take_out,
        )
    )
    if multi_cookie:
        items.append(
            TrayMenuItem(
                id=MenuActionId.EXIT_ALL,
                label=profile.exit_all_label,
                enabled=True,
            )
        )
    return tuple(items)


def parse_cli_args(argv: Sequence[str]) -> LaunchOptions:
    """Parse Takover CLI flags while ignoring unrelated Qt arguments."""
    self_test = False
    self_test_report: Path | None = None

    args = list(argv)
    index = 0
    while index < len(args):
        token = args[index]
        if token == "--self-test":
            self_test = True
            if index + 1 < len(args) and not args[index + 1].startswith("-"):
                self_test_report = Path(args[index + 1])
                index += 1
        elif token.startswith("--self-test="):
            self_test = True
            value = token.split("=", 1)[1].strip()
            if value:
                self_test_report = Path(value)
        index += 1

    return LaunchOptions(
        self_test=self_test,
        self_test_report=self_test_report,
    )
