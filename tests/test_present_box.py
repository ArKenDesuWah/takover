"""Consolidated integration tests for PresentBoxWindow, BoxTray (2A), rain, IPC, and FX."""

from __future__ import annotations

import subprocess
import sys
import uuid
from contextlib import contextmanager

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QContextMenuEvent, QImage, QMouseEvent, QPainter
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from deskwah.app.host import DROP_COMMAND, DeskWahHost
from deskwah.core.cookie_physics import ScreenBounds
from deskwah.core.persona import get_default_profile
from deskwah.core.tray_state import MenuActionId
from deskwah.platform.single_instance import SingleInstance
from deskwah.platform.window_zorder import batch_move_windows
from deskwah.ui.app_icon import load_app_icon
from deskwah.ui.cookie_window import CookieWindow
from deskwah.ui.present_box import (
    BOX_BASE_Y,
    BOX_CANVAS_H,
    BOX_CANVAS_W,
    BTN_RADIUS,
    CLOSE_BTN_CENTER,
    PresentBoxWindow,
)
from deskwah.ui.tray import BoxTray


def _make_cookie_factory(profile):
    return lambda cookie_id, seed: CookieWindow(cookie_id=cookie_id, seed=seed, profile=profile)


@contextmanager
def _running_box_host(
    *,
    bounds: ScreenBounds | None = ScreenBounds(0.0, 0.0, 1280.0, 720.0),
    server_name: str | None = None,
    stats_path=None,
):
    profile = get_default_profile()
    ipc = SingleInstance(name=server_name or f"deskwah-box-{uuid.uuid4().hex}")
    box = PresentBoxWindow(profile=profile)
    box_tray = BoxTray(icon=load_app_icon(profile.icon_filename), profile=profile)
    quit_calls: list[bool] = []
    host = DeskWahHost(
        profile=profile,
        single_instance=ipc,
        cookie_window_factory=_make_cookie_factory(profile),
        quit_callback=lambda: quit_calls.append(True),
        present_box=box,
        box_tray=box_tray,
        bounds=bounds,
        bite_interval_ms=20,
        stats_path=stats_path,
    )
    try:
        assert host.start() is True
        yield profile, ipc, box, box_tray, host, quit_calls
    finally:
        host.shutdown()


def test_present_box_launch_click_drag_zorder_hover_tray_and_void_yeet(qtbot) -> None:
    import deskwah.app.host as host_mod

    with _running_box_host() as (_profile, _ipc, box, box_tray, host, quit_calls):
        assert box.isVisible() is True
        assert host.cookie_count == 0
        assert box_tray.toggle_action.text() == "Keep in tray"
        assert box_tray.eat_all_action.isVisible() is False
        assert box_tray.put_away_action.text() == "Yeet it into the void"
        assert box._put_away_text() == "Yeet it into the void"

        # Void Portal arrival hands off to falling physics and triggers landing squash
        assert box.is_arriving is True
        assert box.box_physics.sleeping is False
        saw_landing_squash = False
        for _ in range(180):
            box.advance_animation_ms(16.6)
            if box.is_landing_active:
                saw_landing_squash = True
            if box.box_physics.sleeping and not box.is_landing_active:
                break
        assert box.is_arriving is False
        assert saw_landing_squash is True
        assert box.box_physics.sleeping is True

        # Left-click pops a physics cookie with gacha burst animation
        qtbot.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(120, 180))
        assert host.cookie_count == 1
        assert box.cookie_count == 1
        assert box.active_burst_count == 1
        assert host.is_physics_active is True
        assert box_tray.eat_all_action.isVisible() is True
        assert box_tray.eat_all_action.text() == "Paku Paku"
        assert box_tray.put_away_action.text() == "BAKU BAKU! then yeet it into the void"
        assert box._put_away_text() == "BAKU BAKU! then yeet it into the void"

        # Touching gift box keeps it behind all cookies via O(1) Win32 call
        cookie_obj = host.cookies[0]
        zorder_calls: list[tuple[int, list[int], bool]] = []
        orig_place = host_mod.place_window_behind

        def _spy_place(target: int, siblings):
            sib_list = list(siblings)
            ok = orig_place(target, sib_list)
            zorder_calls.append((target, sib_list, ok))
            return ok

        host_mod.place_window_behind = _spy_place  # type: ignore[assignment]
        try:
            box.raise_()
            box.front_touched.emit()
        finally:
            host_mod.place_window_behind = orig_place
        assert len(zorder_calls) >= 1
        assert zorder_calls[0][0] == int(box.winId())
        assert zorder_calls[0][1] == [int(cookie_obj.window.winId())]
        if sys.platform == "win32":
            assert zorder_calls[0][2] is True

        # Drag moves the box continuously without popping another cookie
        start_pos = box.pos()
        qtbot.mousePress(box, Qt.MouseButton.LeftButton, pos=QPoint(120, 180))
        qtbot.mouseMove(box, pos=QPoint(150, 160))
        mid_pos = box.pos()
        assert mid_pos != start_pos
        qtbot.mouseMove(box, pos=QPoint(190, 140))
        assert box.pos() != mid_pos
        qtbot.mouseRelease(box, Qt.MouseButton.LeftButton, pos=QPoint(190, 140))
        assert host.cookie_count == 1
        assert box.pos() != start_pos

        # Hover grace window + ▾ Keep in tray + BoxTray toggle reopen
        box.set_hovered_preview(True)
        box.leaveEvent(QEvent(QEvent.Type.Leave))
        assert box.is_hovered is True
        qtbot.mouseClick(box, Qt.MouseButton.LeftButton, pos=box.tray_button_center().toPoint())
        assert box.is_minimizing is True
        qtbot.waitUntil(lambda: not box.isVisible(), timeout=1500)
        assert host.cookie_count == 1
        assert quit_calls == []
        assert box_tray.toggle_action.text() == "Open gift box"

        box_tray.tray_icon.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
        assert box.isVisible() is True
        assert box_tray.toggle_action.text() == "Keep in tray"

        # Eating the only cookie in 2A keeps both BoxTray and PresentBox alive
        cookie = host.cookies[0]
        for _ in range(4):
            qtbot.mouseClick(cookie.window, Qt.MouseButton.LeftButton, pos=QPoint(32, 32))
        assert host.cookie_count == 0
        assert box.cookie_count == 0
        assert box.isVisible() is True
        assert box_tray.eat_all_action.isVisible() is False
        assert box_tray.put_away_action.text() == "Yeet it into the void"
        assert box._put_away_text() == "Yeet it into the void"
        assert quit_calls == []

        # Hover × Yeet it into the void plays void vortex animation then exits
        box.set_hovered_preview(True)
        qtbot.mouseClick(box, Qt.MouseButton.LeftButton, pos=box.close_button_center().toPoint())
        assert box.is_yeeting is True
        qtbot.waitUntil(lambda: quit_calls == [True], timeout=2500)


def test_present_box_ipc_reopen_eat_all_and_put_away_with_cookies(qtbot) -> None:
    server_name = f"deskwah-box-ipc-{uuid.uuid4().hex}"
    with _running_box_host(server_name=server_name) as (_profile, ipc, box, box_tray, host, quit_calls):
        assert box.trigger_pop(seed=101) == 101
        assert host.cookie_count == 1
        assert host.cookies[0].seed == 101

        box.start_minimize_to_tray(immediate=True)
        assert box.isVisible() is False
        assert quit_calls == []

        # Real subprocess IPC "drop" reopens box and pops a 2nd physics cookie
        child_code = (
            "from PySide6.QtCore import QCoreApplication; "
            "from deskwah.platform.single_instance import SingleInstance; "
            "app = QCoreApplication([]); "
            f"peer = SingleInstance({server_name!r}); "
            f"raise SystemExit(0 if peer.send({DROP_COMMAND!r}) else 1)"
        )
        with qtbot.waitSignal(ipc.message_received, timeout=5000):
            proc = subprocess.Popen([sys.executable, "-c", child_code])
        assert proc.wait(timeout=5) == 0

        assert box.isVisible() is True
        assert host.cookie_count == 2
        assert box_tray.eat_all_action.text() == "BAKU BAKU!"

        # Eat-all under 2A clears cookies while keeping gift box open
        box_tray.eat_all_action.trigger()
        qtbot.waitUntil(lambda: host.cookie_count == 0, timeout=2000)
        assert quit_calls == []
        assert box.isVisible() is True

        # Put away with both desktop & tray cookies triggers simultaneous BAKU BAKU! + void yeet
        box.trigger_pop(seed=11)
        box.trigger_pop(seed=22)
        host.drop_tray_cookie(seed=33)
        assert host.cookie_count == 3

        box_tray.put_away_action.trigger()
        assert box.is_yeeting is True
        assert quit_calls == []
        assert all(slot.is_munching for slot in host.desktop_cookies)
        assert all(tslot.is_munching for tslot in host.tray_cookies)
        qtbot.waitUntil(lambda: quit_calls == [True], timeout=2500)
        assert host.cookie_count == 0


def test_hybrid_tray_cookies_drag_put_takeout_mode_and_dynamic_zone(qtbot, monkeypatch) -> None:
    with _running_box_host(bounds=None) as (_profile, _ipc, box, box_tray, host, quit_calls):
        assert host.drop_into_tray_mode is False
        assert box_tray.drop_mode_action.isChecked() is False
        assert not hasattr(box_tray, "drop_tray_cookie_action")

        # Shared 20ms CoarseTimers avoid Win32 16-timer exhaustion
        assert host._physics_timer.timerType() == Qt.TimerType.CoarseTimer
        assert host._physics_timer.interval() >= 20
        assert box._anim_timer.timerType() == Qt.TimerType.CoarseTimer
        assert box._anim_timer.interval() >= 20

        # Middle-click PresentBox & BoxTray spawn directly into system tray
        qtbot.mouseClick(box, Qt.MouseButton.MiddleButton, pos=QPoint(120, 180))
        box_tray.tray_icon.activated.emit(QSystemTrayIcon.ActivationReason.MiddleClick)
        assert host.tray_cookie_count == 2
        assert len(host.desktop_cookies) == 0
        assert box_tray.eat_all_action.text() == "BAKU BAKU!"

        # Toggle "Drop into tray" syncs both ways & shows flying cookie arc
        box_tray.drop_mode_action.trigger()
        assert host.drop_into_tray_mode is True
        assert box.drop_into_tray_mode is True
        box.trigger_pop(seed=202)
        assert host.tray_cookie_count == 3
        assert host.tray_cookies[-1].seed == 202
        assert box._bursts[-1].cookie_img is not None

        box.drop_into_tray_toggled.emit(False)
        assert host.drop_into_tray_mode is False
        assert box_tray.drop_mode_action.isChecked() is False
        box.trigger_pop(seed=303)
        assert len(host.desktop_cookies) == 1
        assert box._bursts[-1].cookie_img is None
        assert not hasattr(host.desktop_cookies[0].window, "_crumb_timer")

        # Put in tray / Take out / Middle-click preserve seed & bites
        d1 = host.desktop_cookies[0]
        qtbot.mouseClick(d1.window, Qt.MouseButton.LeftButton, pos=QPoint(32, 32))
        assert d1.bites == 1
        d1.window.tray_requested.emit(d1.cookie_id)
        assert host.tray_cookie_count == 4
        moved_1 = host.tray_cookies[-1]
        assert moved_1.seed == 303 and moved_1.bites == 1

        moved_1.tray.actions[MenuActionId.TAKE_OUT].trigger()
        assert host.tray_cookie_count == 3
        taken_out = host.desktop_cookies[0]
        assert taken_out.seed == 303 and taken_out.bites == 1

        taken_out.window.tray_requested.emit(taken_out.cookie_id)
        host.tray_cookies[-1].tray.tray_icon.activated.emit(
            QSystemTrayIcon.ActivationReason.MiddleClick
        )
        assert host.desktop_cookies[0].seed == 303 and host.desktop_cookies[0].bites == 1
        host.desktop_cookies[0].window.tray_requested.emit(host.desktop_cookies[0].cookie_id)
        assert host.tray_cookie_count == 4

        # Dynamic tray drop zone tracks leftmost visible pinned QSystemTrayIcon geometry
        sb = box._screen_bounds()
        pin_x = int(sb.left + 320)
        monkeypatch.setattr(
            host.tray_cookies[0].tray.tray_icon,
            "geometry",
            lambda: QRect(pin_x, int(sb.bottom), 32, 48),
        )
        box.trigger_pop(seed=404)
        d2 = host.desktop_cookies[0]
        qtbot.mouseClick(d2.window, Qt.MouseButton.LeftButton, pos=QPoint(32, 32))
        qtbot.mouseClick(d2.window, Qt.MouseButton.LeftButton, pos=QPoint(32, 32))
        assert d2.bites == 2
        d2.window.drag_started.emit(d2.cookie_id, sb.left + 200, sb.bottom - 200)
        d2.window.drag_moved.emit(d2.cookie_id, pin_x - 60, sb.bottom - 5, 10.0)
        assert d2.window.is_tray_drop_highlighted is False
        d2.window.drag_moved.emit(d2.cookie_id, pin_x + 10, sb.bottom - 5, 10.0)
        assert d2.window.is_tray_drop_highlighted is True
        d2.window.drag_released.emit(d2.cookie_id, 0.0, 0.0, pin_x + 10, sb.bottom - 5)
        assert len(host.desktop_cookies) == 0
        assert host.tray_cookie_count == 5
        assert host.tray_cookies[-1].seed == 404 and host.tray_cookies[-1].bites == 2

        # Mixed desktop + tray eat-all leaves persistent BoxTray alive
        box.trigger_pop(seed=505)
        assert host.cookie_count == 6
        box_tray.eat_all_action.trigger()
        qtbot.waitUntil(lambda: host.cookie_count == 0, timeout=2500)
        assert quit_calls == []

        # Dragging the gift box itself into bottom-right tray highlights & minimizes
        box.place_bottom_right()
        local_start = QPointF(120.0, 180.0)
        start_global = QPointF(box.mapToGlobal(local_start.toPoint()))
        target_global = QPoint(int(sb.right - 80), int(sb.bottom - 2))
        box.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                local_start,
                start_global,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        local_end = QPointF(box.mapFromGlobal(target_global))
        box.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                local_end,
                QPointF(target_global),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        assert box.is_tray_drop_highlighted is True
        box.mouseReleaseEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                local_end,
                QPointF(target_global),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        assert box.is_tray_drop_highlighted is False
        assert box.is_minimizing is True
        qtbot.waitUntil(lambda: not box.isVisible(), timeout=1500)
        assert box_tray.toggle_action.text() == "Open gift box"
        assert quit_calls == []


def test_present_box_hold_right_cookie_rain_perf_batch_move_and_menu_suppression(
    qtbot, qapp, monkeypatch
) -> None:
    import deskwah.ui.present_box as present_box_mod

    menu_exec_calls: list[bool] = []

    class _FakeMenu(QMenu):
        def exec(self, *args, **kwargs):
            menu_exec_calls.append(True)
            return None

    monkeypatch.setattr(present_box_mod, "QMenu", _FakeMenu)

    with _running_box_host() as (_profile, _ipc, box, _box_tray, host, _quit_calls):
        box._finish_arrival_immediately()
        box._anim_timer.stop()
        local_center = QPointF(120.0, 180.0)
        global_start = QPointF(box.mapToGlobal(local_center.toPoint()))
        global_drag = global_start + QPointF(-160.0, -220.0)
        both_buttons = Qt.MouseButton.LeftButton | Qt.MouseButton.RightButton

        # 1) Hold Left + drag + Right press/dblclick/release rains cookies without context menu
        box.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                local_center,
                global_start,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        box.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                local_center,
                global_drag,
                Qt.MouseButton.NoButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        assert box._dragging is True

        box.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                local_center,
                global_drag,
                Qt.MouseButton.RightButton,
                both_buttons,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        box.mouseDoubleClickEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonDblClick,
                local_center,
                global_drag,
                Qt.MouseButton.RightButton,
                both_buttons,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        assert host.cookie_count == 2
        assert box.active_burst_count >= 2

        # Continuous right-hold loop: 220ms initial delay, then 140ms repeat
        box.advance_animation_ms(200.0)
        assert host.cookie_count == 2
        box.advance_animation_ms(20.0)
        assert host.cookie_count == 3
        box.advance_animation_ms(280.0)
        assert host.cookie_count == 5

        box.mouseReleaseEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                local_center,
                global_drag,
                Qt.MouseButton.RightButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        box.advance_animation_ms(400.0)
        assert host.cookie_count == 5

        box.contextMenuEvent(
            QContextMenuEvent(
                QContextMenuEvent.Reason.Mouse,
                local_center.toPoint(),
                global_drag.toPoint(),
            )
        )
        assert menu_exec_calls == []

        # Normal Right-Click (not holding Left Button) still opens QMenu
        box.mouseReleaseEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                local_center,
                global_drag,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        assert host.cookie_count == 5
        assert box.box_physics.sleeping is False

        box.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                local_center,
                global_drag,
                Qt.MouseButton.RightButton,
                Qt.MouseButton.RightButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        box.contextMenuEvent(
            QContextMenuEvent(
                QContextMenuEvent.Reason.Mouse,
                local_center.toPoint(),
                global_drag.toPoint(),
            )
        )
        assert menu_exec_calls == [True]

        # 2) Perf hygiene: WA_ShowWithoutActivating, lazy bite QPixmap cache, no front_touched churn
        sample_cookie = host.desktop_cookies[0]
        assert sample_cookie.window.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating) is True
        assert sample_cookie.window._pixmaps[1] is None
        sample_cookie.window.set_bites(1, show_crumbs=False)
        img = QImage(64, 64, QImage.Format.Format_ARGB32)
        painter = QPainter(img)
        sample_cookie.window.render_cookie(painter)
        painter.end()
        assert sample_cookie.window._pixmaps[1] is not None

        front_calls: list[bool] = []
        box.front_touched.connect(lambda: front_calls.append(True))
        box.trigger_hold_pop(seed=999)
        assert front_calls == []

        # 3) Rain over moving held box: 0 exceptions, deterministic cold-rain scoring & batch move
        host._physics_timer.stop()
        box._anim_timer.stop()
        box.move(600, 260)
        box._dragging = True
        box._box_physics.begin_drag(600.0, 260.0)
        for i in range(6):
            box.trigger_hold_pop(seed=3000 + i)
            host._physics_timer.stop()
            box._anim_timer.stop()
            for step in range(4):
                box.move(600 + step * 5, 260 + (i % 3) * 4)
                box._box_physics.move_drag(float(box.x()), float(box.y()))
                host._last_physics_tick -= 0.02
                host._on_physics_tick()
                box._anim_timer.stop()
                qapp.processEvents()

        # Direct cold-rain top-lid paddle hit must still score normally (for >= 3 discovery)
        host._physics_timer.stop()
        host._ping_pong_score = 0
        box.reset_ping_pong_score(0)
        box._ping_pong_warm = False
        box._right_holding = True
        host._physics.consume_juggle_dropped()
        for other in host._physics.bodies.values():
            other.juggled = False
        lid = box.collider_rect()
        sample_body = next(iter(host._physics.bodies.values()))
        sample_body.x = (lid[0] + lid[2]) * 0.5
        sample_body.y = lid[1] - sample_body.radius + 1.0
        sample_body.vx = 0.0
        sample_body.vy = 320.0
        sample_body.box_grace_sec = 0.0
        sample_body.paddle_hit_cooldown = 0.0
        sample_body.sleeping = False
        host._last_physics_tick -= 0.02
        host._on_physics_tick()
        assert host._ping_pong_score >= 1
        box._right_holding = False
        box._anim_timer.stop()
        qapp.processEvents()

        for cid, body in host._physics.bodies.items():
            assert 0.0 <= body.x <= 1280.0
            assert 0.0 <= body.y <= 720.0
            slot = host._slots_by_id[cid]
            assert slot.window.x() == round(body.x) - 32
            assert slot.window.y() == round(body.y) - 32

        if sys.platform == "win32":
            host._physics_timer.stop()
            wins = [slot.window for slot in host.desktop_cookies[:3]]
            targets = [(int(w.winId()), 200 + idx * 70, 180 + idx * 20) for idx, w in enumerate(wins)]
            assert batch_move_windows(targets) is True
            qapp.processEvents()
            for w, (_hwnd, tx, ty) in zip(wins, targets, strict=True):
                assert w.x() == tx
                assert w.y() == ty


def test_paku_paku_25_cookies_uses_single_shared_20ms_timer(qtbot) -> None:
    with _running_box_host() as (_profile, _ipc, box, box_tray, host, quit_calls):
        assert host._physics_timer.interval() >= 20
        assert host._physics_timer.timerType() == Qt.TimerType.CoarseTimer
        assert box._anim_timer.interval() >= 20
        assert box._anim_timer.timerType() == Qt.TimerType.CoarseTimer

        for i in range(25):
            box.trigger_pop(seed=1000 + i)
        assert host.cookie_count == 25
        assert all(not hasattr(slot.window, "_crumb_timer") for slot in host.desktop_cookies)

        box_tray.eat_all_action.trigger()
        assert host.is_physics_active is True
        qtbot.waitUntil(lambda: host.cookie_count == 0, timeout=3000)
        assert quit_calls == []


def test_present_box_geometry_right_edge_and_render_fx(qapp) -> None:
    profile = get_default_profile()
    box = PresentBoxWindow(profile=profile)
    box.place_bottom_right()
    yeet_signals: list[bool] = []
    box.yeet_finished.connect(lambda: yeet_signals.append(True))

    # 1) Right-edge close button stays fully visible & initial spawn has breathing room
    wb = box._widget_bounds()
    sb = box._screen_bounds()
    assert wb.right + CLOSE_BTN_CENTER.x() + BTN_RADIUS + 2.0 <= sb.right
    assert wb.right + 173.0 >= sb.right - 6.0
    assert box.x() + CLOSE_BTN_CENTER.x() + BTN_RADIUS + 2.0 <= sb.right
    assert sb.right - (box.x() + 173.0) >= 40.0

    # 2) Paddle hit sparkle FX plays and clears
    box.trigger_paddle_hit(box.x() + 120.0, strength=0.8)
    assert box._paddle_hit_active is True
    assert len(box._paddle_sparks) == 4
    box.advance_animation_ms(200.0)
    assert box._paddle_hit_active is False
    assert box._paddle_sparks == []

    def _render() -> QImage:
        img = QImage(BOX_CANVAS_W, BOX_CANVAS_H, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        box.render_scene(p)
        p.end()
        return img

    def _has_score_pixels_below_shadow(img: QImage) -> bool:
        start_y = int(BOX_BASE_Y) + 15
        for y in range(start_y, img.height()):
            for x in range(img.width()):
                if img.pixelColor(x, y).alpha() > 0:
                    return True
        return False

    # 3) Cold (< 5) hidden & no reset fade -> Cold (>= 5) unlock -> Warm (>= 2) -> 12s cooldown
    box.set_ping_pong_score(4, 4)
    assert box.is_score_hud_visible is False
    assert box.is_ping_pong_warm is False
    assert _has_score_pixels_below_shadow(_render()) is False
    box.reset_ping_pong_score(4)
    box.advance_animation_ms(120.0)
    assert _has_score_pixels_below_shadow(_render()) is False

    box.set_ping_pong_score(5, 5)
    assert box.ping_pong_score == 5 and box.ping_pong_best == 5
    assert box.is_score_hud_visible is True
    assert box.is_ping_pong_warm is True
    assert _has_score_pixels_below_shadow(_render()) is True

    box.reset_ping_pong_score(5)
    assert box.ping_pong_score == 0
    assert box.is_score_hud_visible is False
    assert box.is_ping_pong_warm is True
    box.advance_animation_ms(120.0)
    assert _has_score_pixels_below_shadow(_render()) is True

    # Warm rematch: 1 hit stays hidden; 2 hits shows pill immediately
    box.set_ping_pong_score(1, 5)
    assert box.is_score_hud_visible is False
    box.set_ping_pong_score(2, 5)
    assert box.is_score_hud_visible is True
    assert _has_score_pixels_below_shadow(_render()) is True

    # 12s idle cooldown after drop resets back to cold mode (>= 5 required again)
    box.reset_ping_pong_score(5)
    box.advance_animation_ms(12_000.0)
    assert box.is_ping_pong_warm is False
    box.set_ping_pong_score(4, 5)
    assert box.is_score_hud_visible is False

    # 4) Void Portal arrival vortex height matches grounded YEET portal + pixels + physics handoff
    resting_y = box.y()
    box.drop_from_above()
    assert box.y() == resting_y
    assert box.is_arriving is True
    assert box.box_physics.sleeping is False
    saw_vortex_pixels = False
    for idx, step_ms in enumerate((50.0, 100.0, 140.0, 90.0)):
        box.advance_animation_ms(step_ms)
        arrive_img = _render()
        if idx == 0:
            for y in range(40, 93):
                for x in range(70, 171):
                    if arrive_img.pixelColor(x, y).alpha() > 0:
                        saw_vortex_pixels = True
                        break
                if saw_vortex_pixels:
                    break
    assert saw_vortex_pixels is True
    box.advance_animation_ms(80.0)
    assert box.is_arriving is False
    assert box.box_physics.sleeping is False

    # 5) Void Portal YEET exit animation renders cleanly across all phases and emits yeet_finished
    box.start_yeet_into_void()
    assert box.is_yeeting is True
    for step_ms in (46.0, 184.0, 184.0):
        box.advance_animation_ms(step_ms)
        _render()
    box.advance_animation_ms(100.0)
    assert box.is_yeeting is False
    assert box.isVisible() is False
    assert yeet_signals == [True]
    box.close()


def test_ping_pong_best_score_persists_across_restarts(qtbot, tmp_path) -> None:
    from deskwah.platform.score_store import load_best_score, save_best_score

    stats_file = tmp_path / "DeskWah" / "stats.json"

    # Store edge cases: missing, corrupt JSON, bool, negative, valid roundtrip
    assert load_best_score(stats_file) == 0
    stats_file.parent.mkdir(parents=True, exist_ok=True)
    stats_file.write_text("{not-json", encoding="utf-8")
    assert load_best_score(stats_file) == 0
    stats_file.write_text('{"ping_pong_best": true}', encoding="utf-8")
    assert load_best_score(stats_file) == 0
    stats_file.write_text('{"ping_pong_best": -5}', encoding="utf-8")
    assert load_best_score(stats_file) == 0
    assert save_best_score(stats_file, 7) is True
    assert load_best_score(stats_file) == 7
    stats_file.unlink()

    def _hit_paddle(host: DeskWahHost, box: PresentBoxWindow, count: int) -> None:
        host._physics_timer.stop()
        box._finish_arrival_immediately()
        box._anim_timer.stop()
        box.move(600, 260)
        box._dragging = True
        box._box_physics.begin_drag(600.0, 260.0)
        if not host._physics.bodies:
            host.drop_cookie(seed=4242)
            host._physics_timer.stop()
        lid = box.collider_rect()
        body = next(iter(host._physics.bodies.values()))
        for _ in range(count):
            body.x = (lid[0] + lid[2]) * 0.5
            body.y = lid[1] - body.radius + 1.0
            body.vx = 0.0
            body.vy = 320.0
            body.box_grace_sec = 0.0
            body.paddle_hit_cooldown = 0.0
            body.sleeping = False
            host._last_physics_tick -= 0.02
            host._on_physics_tick()
            box._anim_timer.stop()

    # Session 1: < 5 hits does not save; reaching 6 hits saves BEST = 6
    with _running_box_host(stats_path=stats_file) as (_p, _i, box1, _t, host1, _q):
        assert host1.ping_pong_best == 0 and box1.ping_pong_best == 0
        _hit_paddle(host1, box1, 4)
        assert not stats_file.exists()
        _hit_paddle(host1, box1, 2)
        assert host1.ping_pong_best == 6
        assert box1.ping_pong_best == 6
        assert load_best_score(stats_file) == 6

    # Session 2: reopening loads BEST = 6; lower score keeps 6; beating it saves 7
    with _running_box_host(stats_path=stats_file) as (_p, _i, box2, _t, host2, _q):
        assert host2.ping_pong_best == 6
        assert box2.ping_pong_best == 6
        _hit_paddle(host2, box2, 5)
        assert host2.ping_pong_best == 6
        assert load_best_score(stats_file) == 6
        _hit_paddle(host2, box2, 2)
        assert host2.ping_pong_best == 7
        assert box2.ping_pong_best == 7
        assert load_best_score(stats_file) == 7
