"""Side-effect-free packaging self-test (`DeskWah.exe --self-test [report.txt]`).

Verifies modules, default MascotProfile, menu specification, and bundled multi-size
icon without touching SingleInstance or the system tray.
"""

from __future__ import annotations

import random
import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtGui import QGuiApplication, QIcon

from deskwah import __version__
from deskwah.core.cookie_physics import CookiePhysicsWorld, ScreenBounds
from deskwah.core.persona import get_default_profile, validate_profile
from deskwah.core.tray_state import MenuActionId, build_tray_menu_items
from deskwah.ui.app_icon import ICON_SIZES, icon_path, read_ico_sizes


@dataclass(frozen=True, slots=True)
class SelfTestCheck:
    name: str
    ok: bool
    detail: str


@dataclass(frozen=True, slots=True)
class SelfTestResult:
    checks: tuple[SelfTestCheck, ...]

    @property
    def passed(self) -> bool:
        return all(check.ok for check in self.checks)

    def format_report(self) -> str:
        status = "PASS" if self.passed else "FAIL"
        lines = [f"DeskWah {__version__} self-test: {status}"]
        for check in self.checks:
            mark = "OK" if check.ok else "FAIL"
            lines.append(f"[{mark}] {check.name}: {check.detail}")
        return "\n".join(lines) + "\n"


def evaluate_self_test() -> SelfTestResult:
    checks: list[SelfTestCheck] = []

    checks.append(
        SelfTestCheck(
            name="version",
            ok=bool(__version__.strip()),
            detail=__version__,
        )
    )

    profile = get_default_profile()
    profile_errors = validate_profile(profile)
    checks.append(
        SelfTestCheck(
            name="default_profile",
            ok=not profile_errors,
            detail=f"id={profile.id}" if not profile_errors else "; ".join(profile_errors),
        )
    )

    items = build_tray_menu_items(profile)
    ids = [item.id for item in items]
    menu_ok = ids == [MenuActionId.STATUS, MenuActionId.EXIT]
    checks.append(
        SelfTestCheck(
            name="tray_menu_model",
            ok=menu_ok,
            detail=", ".join(str(item_id) for item_id in ids),
        )
    )

    ico_file = icon_path(profile.icon_filename)
    if ico_file.exists():
        sizes = read_ico_sizes(ico_file)
        sizes_ok = sizes == ICON_SIZES
        checks.append(
            SelfTestCheck(
                name="ico_sizes",
                ok=sizes_ok,
                detail=f"{ico_file.name}: {sizes}",
            )
        )
    else:
        checks.append(
            SelfTestCheck(
                name="ico_sizes",
                ok=False,
                detail=f"missing {ico_file}",
            )
        )

    existing_app = QGuiApplication.instance()
    created_app = QGuiApplication([]) if existing_app is None else None
    try:
        loaded_icon = QIcon(str(ico_file)) if ico_file.exists() else QIcon()
        icon_ok = not loaded_icon.isNull() and not loaded_icon.pixmap(32, 32).isNull()
        checks.append(
            SelfTestCheck(
                name="qicon_load",
                ok=icon_ok,
                detail=f"loaded={icon_ok}",
            )
        )
    finally:
        if created_app is not None:
            created_app.quit()

    world = CookiePhysicsWorld(ScreenBounds(0.0, 0.0, 1280.0, 720.0))
    body = world.spawn_from_box(900.0, 560.0, seed=42, rng=random.Random(42))
    # Simulate up to 6.0s so the cookie lands and settles cleanly on the taskbar floor
    for _ in range(360):
        if not world.step(1.0 / 60.0):
            break
    floor_y = world.bounds.bottom - body.radius
    physics_ok = abs(body.y - floor_y) <= 2.5 and body.sleeping
    checks.append(
        SelfTestCheck(
            name="physics_world",
            ok=physics_ok,
            detail=f"y={body.y:.1f} floor={floor_y:.1f} sleeping={body.sleeping}",
        )
    )

    return SelfTestResult(checks=tuple(checks))


def run_self_test(report_path: Path | None = None) -> int:
    result = evaluate_self_test()
    report = result.format_report()
    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(report, encoding="utf-8")
    if sys.stdout is not None:
        print(report, end="")
    return 0 if result.passed else 1
