"""Integration tests for desktop physics cookies, DeskWahHost, and BoxTray."""

from __future__ import annotations

import uuid

from PySide6.QtCore import QObject, QPoint, Qt, Signal

from deskwah.app.host import DROP_COMMAND, DeskWahHost
from deskwah.core.cookie_physics import ScreenBounds
from deskwah.core.persona import get_default_profile
from deskwah.platform.single_instance import SingleInstance
from deskwah.ui.app_icon import load_app_icon
from deskwah.ui.cookie_window import CookieWindow
from deskwah.ui.tray import BoxTray


class _ContestedSingleInstance(QObject):
    message_received = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.sent: list[str] = []

    def acquire(self) -> bool:
        return False

    def send(self, message: str) -> bool:
        self.sent.append(message)
        return True

    def release(self) -> None:
        return None


def _make_cookie_factory(profile):
    return lambda cookie_id, seed: CookieWindow(cookie_id=cookie_id, seed=seed, profile=profile)


def _make_host(*, with_box_tray: bool = False, ipc=None, bite_interval_ms: int = 20):
    profile = get_default_profile()
    single = SingleInstance(name=f"deskwah-host-{uuid.uuid4().hex}") if ipc is None else ipc
    box_tray = BoxTray(icon=load_app_icon(profile.icon_filename), profile=profile) if with_box_tray else None
    quit_calls: list[bool] = []
    host = DeskWahHost(
        profile=profile,
        single_instance=single,
        cookie_window_factory=_make_cookie_factory(profile),
        quit_callback=lambda: quit_calls.append(True),
        box_tray=box_tray,
        bounds=ScreenBounds(0.0, 0.0, 1280.0, 720.0),
        bite_interval_ms=bite_interval_ms,
    )
    return host, single, box_tray, quit_calls


def test_desktop_cookie_manual_four_bites_hop_drag_dt_and_clean_exit(qtbot) -> None:
    host, _ipc, _tray, quit_calls = _make_host()
    try:
        assert host.start() is True
        assert host.cookie_count == 1
        assert host.is_physics_active is True
        cookie = host.cookies[0]

        # Drag move must not starve _last_physics_tick
        recorded_tick = host._last_physics_tick
        cookie.window.drag_moved.emit(cookie.cookie_id, 620.0, 420.0, 12.0)
        assert host._last_physics_tick == recorded_tick

        body = host.physics.bodies[cookie.cookie_id]
        body.sleeping = True
        body.vy = 0.0
        assert cookie.window.toolTip() == "You dropped a cookie here..."

        qtbot.mouseClick(cookie.window, Qt.MouseButton.LeftButton, pos=QPoint(32, 32))
        assert cookie.bites == 1
        assert body.sleeping is False
        assert body.vy <= -240.0
        assert cookie.window.toolTip() == "You took a bite..."
        assert quit_calls == []

        qtbot.mouseClick(cookie.window, Qt.MouseButton.LeftButton, pos=QPoint(32, 32))
        assert cookie.bites == 2
        assert cookie.window.toolTip() == "Halfway gone..."

        qtbot.mouseClick(cookie.window, Qt.MouseButton.LeftButton, pos=QPoint(32, 32))
        assert cookie.bites == 3
        assert cookie.window.toolTip() == "Just one bite left..."

        qtbot.mouseClick(cookie.window, Qt.MouseButton.LeftButton, pos=QPoint(32, 32))
        assert host.cookie_count == 0
        assert quit_calls == [True]
    finally:
        host.shutdown()


def test_paku_paku_single_and_all_auto_munch_and_exit(qtbot) -> None:
    # Single cookie ignores extra clicks while auto-munching and exits cleanly
    host, _ipc, _tray, quit_calls = _make_host()
    try:
        assert host.start() is True
        cookie = host.cookies[0]
        cookie.window.paku_requested.emit(cookie.cookie_id)
        assert cookie.is_munching is True
        assert cookie.bites == 1

        qtbot.mouseClick(cookie.window, Qt.MouseButton.LeftButton, pos=QPoint(32, 32))
        assert cookie.bites == 1
        qtbot.waitUntil(lambda: quit_calls == [True], timeout=2000)
        assert host.cookie_count == 0
    finally:
        host.shutdown()

    # Multi-cookie paku_all_requested munches every cookie and exits
    all_host, _ipc2, _tray2, all_quits = _make_host()
    try:
        assert all_host.start() is True
        all_host.drop_cookie()
        all_host.drop_cookie()
        assert all_host.cookie_count == 3
        all_host.cookies[0].window.paku_all_requested.emit()
        qtbot.waitUntil(lambda: all_quits == [True], timeout=2000)
        assert all_host.cookie_count == 0
    finally:
        all_host.shutdown()


def test_ipc_drop_spawns_cookie_and_box_tray_syncs(qtbot) -> None:
    host, ipc, box_tray, quit_calls = _make_host(with_box_tray=True)
    assert box_tray is not None
    try:
        assert host.start() is True
        assert host.cookie_count == 1
        assert box_tray.status_action.text() == "You dropped a cookie here..."
        assert box_tray.eat_all_action.text() == "Paku Paku"

        ipc.message_received.emit(DROP_COMMAND)
        assert host.cookie_count == 2
        assert box_tray.status_action.text() == "You dropped 2 cookies here..."
        assert box_tray.eat_all_action.text() == "BAKU BAKU!"

        c1, c2 = host.cookies
        for _ in range(4):
            qtbot.mouseClick(c1.window, Qt.MouseButton.LeftButton, pos=QPoint(32, 32))
        assert host.cookie_count == 1
        assert box_tray.status_action.text() == "You dropped a cookie here..."
        assert box_tray.eat_all_action.text() == "Paku Paku"
        assert c2.bites == 0
        assert quit_calls == []

        for _ in range(4):
            qtbot.mouseClick(c2.window, Qt.MouseButton.LeftButton, pos=QPoint(32, 32))
        assert host.cookie_count == 0
        assert box_tray.status_action.text() == "A mysterious gift..."
        assert box_tray.eat_all_action.isVisible() is False
        assert quit_calls == []
    finally:
        host.shutdown()


def test_second_host_exits_early_and_sends_drop(qapp) -> None:
    contested = _ContestedSingleInstance()
    host, _ipc, _tray, _quits = _make_host(ipc=contested)
    assert host.start() is False
    assert contested.sent == [DROP_COMMAND]
    assert host.cookie_count == 0
