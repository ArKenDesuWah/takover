"""DeskWahHost: single-process gacha Present Box, BoxTray (2A), desktop & tray cookies."""

from __future__ import annotations

import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QIcon, QScreen
from PySide6.QtWidgets import QApplication

from deskwah.app.self_test import run_self_test
from deskwah.core.cookie_physics import (
    BoxCollider,
    CookiePhysicsWorld,
    ScreenBounds,
    compute_tray_drop_zone_left,
    is_in_tray_drop_zone,
)
from deskwah.core.persona import MascotProfile, get_default_profile
from deskwah.core.tray_state import (
    TOTAL_BITES,
    build_tray_menu_items,
    parse_cli_args,
    status_label_for_bites,
)
from deskwah.platform.app_identity import set_app_user_model_id
from deskwah.platform.score_store import (
    default_stats_path,
    load_best_score,
    save_best_score,
)
from deskwah.platform.single_instance import SingleInstance
from deskwah.platform.window_zorder import batch_move_windows, place_window_behind
from deskwah.ui.app_icon import build_cookie_icon, load_app_icon, pick_random_cookie_seed
from deskwah.ui.cookie_window import CookieWindow
from deskwah.ui.present_box import PING_PONG_COLD_THRESHOLD, PresentBoxWindow
from deskwah.ui.tray import BoxTray, DeskWahTray

DROP_COMMAND = "drop"
WAKE_COMMAND = "wake"
DEFAULT_BITE_INTERVAL_MS = 260
PHYSICS_INTERVAL_MS = 20

CookieWindowFactory = Callable[[int, int], CookieWindow]
TrayCookieFactory = Callable[[int], tuple[DeskWahTray, Callable[[int], QIcon] | None]]


def resolve_screen_bounds(screen: QScreen | None = None) -> ScreenBounds:
    target = QGuiApplication.primaryScreen() if screen is None else screen
    if target is None:
        return ScreenBounds(0.0, 0.0, 1920.0, 1032.0)
    avail = target.availableGeometry()
    return ScreenBounds(
        left=float(avail.left()),
        top=float(avail.top()),
        right=float(avail.left() + avail.width()),
        bottom=float(avail.top() + avail.height()),
    )


def resolve_all_screen_bounds() -> tuple[ScreenBounds, ...]:
    screens = QGuiApplication.screens()
    if not screens:
        return (resolve_screen_bounds(),)
    primary = QGuiApplication.primaryScreen()
    ordered = (
        [primary, *[s for s in screens if s is not primary]]
        if primary in screens
        else list(screens)
    )
    return tuple(resolve_screen_bounds(s) for s in ordered)


def _default_tray_cookie_factory(
    profile: MascotProfile,
    parent: QObject | None,
) -> TrayCookieFactory:
    def _factory(seed: int) -> tuple[DeskWahTray, Callable[[int], QIcon]]:
        icons = tuple(build_cookie_icon(seed=seed, bites=b) for b in range(TOTAL_BITES))
        items = build_tray_menu_items(profile, multi_cookie=True, include_take_out=True)
        tray = DeskWahTray(icon=icons[0], tooltip=profile.tooltip, items=items, parent=parent)
        tray.set_exit_all_visible(False)
        return tray, icons.__getitem__

    return _factory


class DesktopCookieSlot(QObject):
    """Owns the eating lifecycle of a single physics CookieWindow."""

    finished = Signal(object)
    hopped = Signal(int)
    crumbs_spawned = Signal()
    eat_all_requested = Signal()

    def __init__(
        self,
        *,
        cookie_id: int,
        seed: int,
        window: CookieWindow,
        bite_interval_ms: int,
        initial_bites: int = 0,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._cookie_id = cookie_id
        self._seed = seed
        self._window = window
        self._bite_interval_ms = max(0, bite_interval_ms)
        self._bites = max(0, min(TOTAL_BITES - 1, initial_bites))
        self._munching = False
        self._disposed = False

        if self._bites > 0:
            self._window.set_bites(self._bites, show_crumbs=False)

        self._munch_timer = QTimer(self)
        self._munch_timer.timeout.connect(self._on_munch_tick)

        self._window.bitten.connect(lambda _cid: self._on_bitten())
        self._window.paku_requested.connect(lambda _cid: self.start_paku_paku())
        self._window.paku_all_requested.connect(self.eat_all_requested.emit)

    @property
    def cookie_id(self) -> int:
        return self._cookie_id

    @property
    def seed(self) -> int:
        return self._seed

    @property
    def window(self) -> CookieWindow:
        return self._window

    @property
    def bites(self) -> int:
        return self._bites

    @property
    def is_munching(self) -> bool:
        return self._munching

    @property
    def is_disposed(self) -> bool:
        return self._disposed

    def _on_bitten(self) -> None:
        if self._disposed or self._munching or self._bites >= TOTAL_BITES:
            return
        self._take_bite(hop=True)

    def start_paku_paku(self) -> None:
        if self._disposed or self._munching:
            return
        self._munching = True
        self._window.set_munching(True)
        self._take_bite(hop=False)
        if not self._disposed and self._bites < TOTAL_BITES:
            self._munch_timer.start(self._bite_interval_ms)

    def _on_munch_tick(self) -> None:
        self._take_bite(hop=False)

    def _take_bite(self, *, hop: bool) -> None:
        if self._disposed or self._bites >= TOTAL_BITES:
            return

        self._bites += 1
        if self._bites < TOTAL_BITES:
            self._window.set_bites(self._bites)
            if hop:
                self.hopped.emit(self._cookie_id)
            else:
                self.crumbs_spawned.emit()
            return

        # Final bite -> remove this cookie cleanly
        self._munching = True
        self._window.set_munching(True)
        self.dispose()
        self.finished.emit(self)

    def dispose(self) -> None:
        if self._disposed:
            return
        self._disposed = True
        if self._munch_timer.isActive():
            self._munch_timer.stop()
        self._window.hide()
        self._window.close()
        self._window.deleteLater()


class TrayCookieSlot(QObject):
    """Owns the eating lifecycle of a single cookie icon tucked inside the system tray."""

    finished = Signal(object)
    take_out_requested = Signal(object)
    eat_all_requested = Signal()

    def __init__(
        self,
        *,
        profile: MascotProfile,
        tray: DeskWahTray,
        icon_factory: Callable[[int], QIcon] | None,
        bite_interval_ms: int,
        seed: int = 0,
        initial_bites: int = 0,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._profile = profile
        self._tray = tray
        self._icon_factory = icon_factory
        self._bite_interval_ms = max(0, bite_interval_ms)
        self._seed = seed
        self._bites = max(0, min(TOTAL_BITES - 1, initial_bites))
        self._munching = False
        self._disposed = False

        if self._bites > 0:
            if self._icon_factory is not None:
                self._tray.set_icon(self._icon_factory(self._bites))
            self._tray.set_status_label(status_label_for_bites(self._profile, self._bites))

        self._munch_timer = QTimer(self)
        self._munch_timer.timeout.connect(self._on_munch_tick)

        self._tray.bitten.connect(self._on_bitten)
        self._tray.take_out_requested.connect(self._on_take_out)
        self._tray.exit_requested.connect(self.start_paku_paku)
        self._tray.exit_all_requested.connect(self.eat_all_requested.emit)

    @property
    def tray(self) -> DeskWahTray:
        return self._tray

    @property
    def seed(self) -> int:
        return self._seed

    @property
    def bites(self) -> int:
        return self._bites

    @property
    def is_munching(self) -> bool:
        return self._munching

    def _on_bitten(self) -> None:
        if self._disposed or self._munching or self._bites >= TOTAL_BITES:
            return
        self._take_bite()

    def _on_take_out(self) -> None:
        if self._disposed or self._munching:
            return
        self.take_out_requested.emit(self)

    def start_paku_paku(self) -> None:
        if self._disposed or self._munching:
            return
        self._munching = True
        self._tray.set_take_out_enabled(False)
        self._tray.set_exit_enabled(False)
        self._tray.set_exit_all_enabled(False)
        self._take_bite()
        if not self._disposed and self._bites < TOTAL_BITES:
            self._munch_timer.start(self._bite_interval_ms)

    def _on_munch_tick(self) -> None:
        self._take_bite()

    def _take_bite(self) -> None:
        if self._disposed or self._bites >= TOTAL_BITES:
            return

        self._bites += 1
        if self._bites < TOTAL_BITES:
            if self._icon_factory is not None:
                self._tray.set_icon(self._icon_factory(self._bites))
            self._tray.set_status_label(status_label_for_bites(self._profile, self._bites))
            return

        self._munching = True
        self._tray.set_take_out_enabled(False)
        self._tray.set_exit_enabled(False)
        self._tray.set_exit_all_enabled(False)
        self.dispose()
        self.finished.emit(self)

    def dispose(self) -> None:
        if self._disposed:
            return
        self._disposed = True
        if self._munch_timer.isActive():
            self._munch_timer.stop()
        self._tray.close()


class DeskWahHost(QObject):
    """Coordinates PresentBoxWindow, BoxTray (2A), desktop cookies, and tray cookies."""

    def __init__(
        self,
        *,
        profile: MascotProfile,
        single_instance: SingleInstance,
        cookie_window_factory: CookieWindowFactory,
        quit_callback: Callable[[], None],
        present_box: PresentBoxWindow | None = None,
        box_tray: BoxTray | None = None,
        tray_cookie_factory: TrayCookieFactory | None = None,
        bounds: ScreenBounds | None = None,
        bite_interval_ms: int = DEFAULT_BITE_INTERVAL_MS,
        stats_path: Path | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._profile = profile
        self._single_instance = single_instance
        self._cookie_window_factory = cookie_window_factory
        self._tray_cookie_factory = (
            _default_tray_cookie_factory(profile, self)
            if tray_cookie_factory is None
            else tray_cookie_factory
        )
        self._quit_callback = quit_callback
        self._present_box = present_box
        self._box_tray = box_tray
        self._bite_interval_ms = max(0, bite_interval_ms)
        self._started = False
        self._putting_away = False
        self._shutting_down = False
        self._raise_scheduled = False
        self._drop_into_tray_mode = False
        self._cookies: list[DesktopCookieSlot] = []
        self._tray_cookies: list[TrayCookieSlot] = []
        self._slots_by_id: dict[int, DesktopCookieSlot] = {}
        self._screen_bound_sources: list[QScreen] = []
        self._drag_tray_left_cache: dict[ScreenBounds, float] = {}
        self._last_box_rect: tuple[float, float, float, float] | None = None
        self._last_box_rect_time: float = time.monotonic()
        self._stats_path = stats_path
        self._ping_pong_score = 0
        self._ping_pong_best = load_best_score(stats_path) if stats_path is not None else 0

        if bounds is None:
            all_screens = resolve_all_screen_bounds()
            self._physics = CookiePhysicsWorld(all_screens[0], screens=all_screens)
            self._custom_bounds = False
        else:
            self._physics = CookiePhysicsWorld(bounds)
            self._custom_bounds = True

        self._physics_timer = QTimer(self)
        self._physics_timer.setTimerType(Qt.TimerType.CoarseTimer)
        self._physics_timer.setInterval(PHYSICS_INTERVAL_MS)
        self._physics_timer.timeout.connect(self._on_physics_tick)
        self._last_physics_tick = time.monotonic()

    @property
    def cookies(self) -> tuple[DesktopCookieSlot, ...]:
        return tuple(self._cookies)

    @property
    def desktop_cookies(self) -> tuple[DesktopCookieSlot, ...]:
        return tuple(self._cookies)

    @property
    def tray_cookies(self) -> tuple[TrayCookieSlot, ...]:
        return tuple(self._tray_cookies)

    @property
    def tray_cookie_count(self) -> int:
        return len(self._tray_cookies)

    @property
    def cookie_count(self) -> int:
        return len(self._cookies) + len(self._tray_cookies)

    @property
    def drop_into_tray_mode(self) -> bool:
        return self._drop_into_tray_mode

    @property
    def present_box(self) -> PresentBoxWindow | None:
        return self._present_box

    @property
    def box_tray(self) -> BoxTray | None:
        return self._box_tray

    @property
    def physics(self) -> CookiePhysicsWorld:
        return self._physics

    @property
    def is_physics_active(self) -> bool:
        return self._physics_timer.isActive()

    @property
    def ping_pong_best(self) -> int:
        return self._ping_pong_best

    def start(self) -> bool:
        """Start the host, or ask the already-running host to pop another cookie."""
        if not self._single_instance.acquire():
            self._single_instance.send(DROP_COMMAND)
            return False

        self._single_instance.message_received.connect(self._on_ipc_message)
        self._started = True

        if not self._custom_bounds:
            app_inst = QGuiApplication.instance()
            if isinstance(app_inst, QGuiApplication):
                app_inst.screenAdded.connect(self._on_screens_changed)
                app_inst.screenRemoved.connect(self._on_screens_changed)
            self._bind_screen_signals()

        if self._box_tray is not None:
            self._box_tray.toggle_box_requested.connect(self._on_toggle_box)
            self._box_tray.drop_tray_cookie_requested.connect(self.drop_tray_cookie)
            self._box_tray.drop_into_tray_toggled.connect(self.set_drop_into_tray_mode)
            self._box_tray.eat_all_requested.connect(self._on_paku_paku_all)
            self._box_tray.put_away_requested.connect(self.request_put_away)
            self._box_tray.show()

        if self._present_box is not None:
            self._present_box.cookie_popped.connect(self._on_box_cookie_popped)
            self._present_box.cookie_dropped_from_hold.connect(self._on_box_hold_cookie_popped)
            self._present_box.tray_cookie_popped.connect(self.drop_tray_cookie)
            self._present_box.drop_into_tray_toggled.connect(self.set_drop_into_tray_mode)
            self._present_box.front_touched.connect(self._schedule_raise_cookies_above_box)
            self._present_box.box_geometry_changed.connect(self._on_box_geometry_changed)
            self._present_box.hide_requested.connect(self._on_hide_box)
            self._present_box.yeet_finished.connect(self._on_yeet_finished)
            self._present_box.put_away_requested.connect(self.request_put_away)
            self._present_box.eat_all_requested.connect(self._on_paku_paku_all)
            self._present_box.set_tray_drop_left_provider(self.resolve_tray_drop_left)
            self._present_box.set_cookie_count(0)
            self._present_box.drop_from_above()
            self._present_box.set_ping_pong_best(self._ping_pong_best)
            self._sync_box_collider()
        else:
            self.drop_cookie()

        self._sync_ui_state()
        return True

    def set_drop_into_tray_mode(self, enabled: bool) -> None:
        self._drop_into_tray_mode = bool(enabled)
        if self._present_box is not None:
            self._present_box.set_drop_into_tray_mode(self._drop_into_tray_mode)
        if self._box_tray is not None:
            self._box_tray.set_drop_into_tray_mode(self._drop_into_tray_mode)

    def _on_box_cookie_popped(self, seed: int) -> None:
        if self._drop_into_tray_mode:
            self.drop_tray_cookie(seed=seed)
        else:
            self._sync_box_collider()
            self._physics.pop_cookies_on_box_lid()
            self.drop_cookie(seed=seed)

    def _on_box_hold_cookie_popped(self, seed: int) -> None:
        if self._drop_into_tray_mode:
            self.drop_tray_cookie(seed=seed)
        else:
            self._sync_box_collider()
            self._physics.pop_cookies_on_box_lid()
            self.drop_cookie(seed=seed, gentle=True)

    def _spawn_origin(self) -> QPointF:
        if self._present_box is not None:
            return self._present_box.mouth_global_pos()
        b = self._physics.bounds
        return QPointF(b.left + (b.right - b.left) * 0.72, b.bottom - 90.0)

    def drop_cookie(
        self,
        seed: int | None = None,
        *,
        initial_bites: int = 0,
        origin: QPointF | None = None,
        gentle: bool = False,
    ) -> DesktopCookieSlot:
        """Spawn a new independent desktop physics cookie launched from `origin` or box."""
        resolved_seed = pick_random_cookie_seed() if seed is None else seed
        spawn_pt = self._spawn_origin() if origin is None else origin
        body = self._physics.spawn_from_box(
            spawn_pt.x(),
            spawn_pt.y(),
            seed=resolved_seed,
            gentle=gentle,
        )

        window = self._cookie_window_factory(body.cookie_id, resolved_seed)
        window.drag_started.connect(self._on_cookie_drag_started)
        window.drag_moved.connect(self._on_cookie_drag_moved)
        window.drag_released.connect(self._on_cookie_drag_released)
        window.tray_requested.connect(self.move_cookie_to_tray)

        slot = DesktopCookieSlot(
            cookie_id=body.cookie_id,
            seed=resolved_seed,
            window=window,
            bite_interval_ms=self._bite_interval_ms,
            initial_bites=initial_bites,
            parent=self,
        )
        slot.finished.connect(self._on_cookie_finished)
        slot.hopped.connect(self._on_cookie_hopped)
        slot.crumbs_spawned.connect(self._ensure_physics_running)
        slot.eat_all_requested.connect(self._on_paku_paku_all)

        self._cookies.append(slot)
        self._slots_by_id[body.cookie_id] = slot
        window.sync_pose(
            body.x,
            body.y,
            body.angle,
            on_floor=self._physics.is_body_on_floor(body),
        )
        window.show()
        window.raise_()

        self._sync_ui_state()
        self._ensure_physics_running()
        return slot

    def drop_tray_cookie(
        self,
        seed: int | None = None,
        *,
        initial_bites: int = 0,
    ) -> TrayCookieSlot:
        """Spawn a new independent cookie icon directly inside the system tray."""
        resolved_seed = pick_random_cookie_seed() if seed is None else seed
        tray, icon_factory = self._tray_cookie_factory(resolved_seed)
        slot = TrayCookieSlot(
            profile=self._profile,
            tray=tray,
            icon_factory=icon_factory,
            bite_interval_ms=self._bite_interval_ms,
            seed=resolved_seed,
            initial_bites=initial_bites,
            parent=self,
        )
        slot.finished.connect(self._on_tray_cookie_finished)
        slot.take_out_requested.connect(self.take_out_tray_cookie)
        slot.eat_all_requested.connect(self._on_paku_paku_all)
        self._tray_cookies.append(slot)
        tray.show()
        self._sync_ui_state()
        return slot

    def take_out_tray_cookie(self, slot: TrayCookieSlot) -> DesktopCookieSlot | None:
        """Pop a cookie from the system tray back onto the taskbar preserving seed & bites."""
        if slot not in self._tray_cookies or slot.is_munching:
            return None
        seed = slot.seed
        bites = slot.bites
        self._tray_cookies.remove(slot)
        slot.dispose()
        slot.deleteLater()

        b = self._physics.bounds
        origin = QPointF(max(b.left + 40.0, b.right - 90.0), max(b.top + 40.0, b.bottom - 30.0))
        return self.drop_cookie(seed=seed, initial_bites=bites, origin=origin)

    def move_cookie_to_tray(self, cookie_id: int) -> TrayCookieSlot | None:
        """Convert an active desktop cookie into a tray cookie preserving seed & bites."""
        slot = self._slots_by_id.get(cookie_id)
        if slot is None or slot.is_disposed or slot.is_munching:
            return None
        seed = slot.seed
        bites = slot.bites

        if slot in self._cookies:
            self._cookies.remove(slot)
        self._slots_by_id.pop(cookie_id, None)
        self._physics.remove(cookie_id)
        slot.dispose()
        slot.deleteLater()

        if not self._has_active_simulation() and self._physics_timer.isActive():
            self._physics_timer.stop()
        return self.drop_tray_cookie(seed=seed, initial_bites=bites)

    def _has_active_simulation(self) -> bool:
        return self._physics.has_active_bodies() or any(
            slot.window.has_active_crumbs for slot in self._cookies
        )

    def _ensure_physics_running(self) -> None:
        if not self._has_active_simulation():
            return
        if not self._physics_timer.isActive():
            self._last_physics_tick = time.monotonic()
            self._physics_timer.start()

    def _sync_box_collider(self) -> None:
        if (
            self._present_box is None
            or not self._present_box.isVisible()
            or self._present_box.is_minimizing
            or self._present_box.is_yeeting
            or self._present_box.is_arriving
        ):
            self._last_box_rect = None
            self._physics.set_box_collider(None)
            return

        now = time.monotonic()
        rect = self._present_box.collider_rect()
        bp = self._present_box.box_physics
        if bp.dragging:
            bvx, bvy = self._present_box.current_drag_velocity()
        elif not bp.sleeping:
            bvx, bvy = bp.vx, bp.vy
        else:
            bvx, bvy = 0.0, 0.0

        self._last_box_rect = rect
        self._last_box_rect_time = now
        self._physics.set_box_collider(
            BoxCollider(
                left=rect[0],
                top=rect[1],
                right=rect[2],
                bottom=rect[3],
                vx=bvx,
                vy=bvy,
                dragging=bp.dragging,
            )
        )

    def _on_box_geometry_changed(self) -> None:
        self._sync_box_collider()
        self._sync_cookie_poses()
        self._ensure_physics_running()

    def _on_physics_tick(self) -> None:
        now = time.monotonic()
        dt = now - self._last_physics_tick
        self._last_physics_tick = now
        dt_ms = min(80.0, max(1.0, dt * 1000.0))
        self._sync_box_collider()
        active = self._physics.step(dt)
        paddle_hits = self._physics.consume_paddle_hits()
        if paddle_hits:
            self._ping_pong_score += len(paddle_hits)
            if (
                self._ping_pong_score >= PING_PONG_COLD_THRESHOLD
                and self._ping_pong_score > self._ping_pong_best
            ):
                self._ping_pong_best = self._ping_pong_score
                if self._stats_path is not None:
                    save_best_score(self._stats_path, self._ping_pong_best)
            if self._present_box is not None:
                hit_x, strength = max(paddle_hits, key=lambda h: h[1])
                self._present_box.set_ping_pong_score(self._ping_pong_score, self._ping_pong_best)
                self._present_box.trigger_paddle_hit(hit_x, strength)
        if self._physics.consume_juggle_dropped() and self._ping_pong_score > 0:
            self._ping_pong_score = 0
            if self._present_box is not None:
                self._present_box.reset_ping_pong_score(self._ping_pong_best)
        self._sync_cookie_poses()
        crumbs_active = False
        for slot in self._cookies:
            if slot.window.has_active_crumbs and slot.window.advance_crumbs(dt_ms):
                crumbs_active = True
        if not active and not crumbs_active and self._physics_timer.isActive():
            self._physics_timer.stop()

    def _sync_cookie_poses(self) -> None:
        pending_moves: list[tuple[CookieWindow, int, int]] = []
        for cid, body in self._physics.bodies.items():
            slot = self._slots_by_id.get(cid)
            if slot is None:
                continue
            target = slot.window.sync_pose_deferred(
                body.x,
                body.y,
                body.angle,
                on_floor=self._physics.is_body_on_floor(body),
            )
            if target is not None:
                pending_moves.append((slot.window, target[0], target[1]))

        if not pending_moves:
            return

        if sys.platform == "win32" and len(pending_moves) >= 2:
            screens = QGuiApplication.screens()
            dprs = {round(s.devicePixelRatio(), 4) for s in screens} if screens else {1.0}
            if dprs == {1.0} or (len(screens) == 1 and len(dprs) == 1):
                scale = 1.0 if dprs == {1.0} else screens[0].devicePixelRatio()
                win32_moves: list[tuple[int, int, int]] = []
                fallback_moves: list[tuple[CookieWindow, int, int]] = []
                for win, tx, ty in pending_moves:
                    if win.isVisible():
                        win32_moves.append((int(win.winId()), round(tx * scale), round(ty * scale)))
                    else:
                        fallback_moves.append((win, tx, ty))
                if len(win32_moves) >= 2 and batch_move_windows(win32_moves):
                    for win, tx, ty in fallback_moves:
                        win.move(tx, ty)
                    return

        for win, tx, ty in pending_moves:
            win.move(tx, ty)

    def _unbind_screen_signals(self) -> None:
        for s in self._screen_bound_sources:
            try:
                s.availableGeometryChanged.disconnect(self._on_screen_geometry_changed)
            except (RuntimeError, TypeError):
                pass
        self._screen_bound_sources.clear()

    def _bind_screen_signals(self) -> None:
        self._unbind_screen_signals()
        for s in QGuiApplication.screens():
            s.availableGeometryChanged.connect(self._on_screen_geometry_changed)
            self._screen_bound_sources.append(s)

    def _on_screens_changed(self, _screen=None) -> None:
        self._bind_screen_signals()
        self._physics.set_screens(resolve_all_screen_bounds())
        self._ensure_physics_running()

    def _on_screen_geometry_changed(self, _rect) -> None:
        self._physics.set_screens(resolve_all_screen_bounds())
        self._ensure_physics_running()

    def _collect_tray_icon_rects(self) -> list[tuple[float, float, float, float]]:
        rects: list[tuple[float, float, float, float]] = []
        trays = []
        if self._box_tray is not None:
            trays.append(self._box_tray.tray_icon)
        for tslot in self._tray_cookies:
            trays.append(tslot.tray.tray_icon)
        for tray_icon in trays:
            geom = tray_icon.geometry()
            if geom.isValid() and geom.width() > 0 and geom.height() > 0:
                rects.append(
                    (
                        float(geom.x()),
                        float(geom.y()),
                        float(geom.width()),
                        float(geom.height()),
                    )
                )
        return rects

    def resolve_tray_drop_left(self, bounds: ScreenBounds) -> float:
        return compute_tray_drop_zone_left(bounds, self._collect_tray_icon_rects())

    def _cached_tray_drop_left(self, bounds: ScreenBounds) -> float:
        cached = self._drag_tray_left_cache.get(bounds)
        if cached is not None:
            return cached
        resolved = self.resolve_tray_drop_left(bounds)
        self._drag_tray_left_cache[bounds] = resolved
        return resolved

    def _on_cookie_drag_started(self, cookie_id: int, gx: float, gy: float) -> None:
        self._drag_tray_left_cache.clear()
        self._physics.begin_drag(cookie_id, gx, gy)
        slot = self._slots_by_id.get(cookie_id)
        if slot is not None:
            slot.window.raise_()
        self._sync_cookie_poses()
        self._ensure_physics_running()

    def _on_cookie_drag_moved(self, cookie_id: int, gx: float, gy: float, dx: float) -> None:
        slot = self._slots_by_id.get(cookie_id)
        vx, vy = slot.window.current_drag_velocity() if slot is not None else (0.0, 0.0)
        self._physics.move_drag(cookie_id, gx, gy, dx=dx, vx=vx, vy=vy)
        if slot is not None:
            screen = self._physics.screen_for(gx, gy)
            slot.window.set_tray_drop_highlight(
                is_in_tray_drop_zone(
                    screen,
                    gx,
                    gy,
                    tray_left=self._cached_tray_drop_left(screen),
                )
            )
        self._sync_cookie_poses()
        self._ensure_physics_running()

    def _on_cookie_drag_released(
        self,
        cookie_id: int,
        vx: float,
        vy: float,
        gx: float,
        gy: float,
    ) -> None:
        slot = self._slots_by_id.get(cookie_id)
        if slot is not None:
            slot.window.set_tray_drop_highlight(False)
        screen = self._physics.screen_for(gx, gy)
        in_zone = is_in_tray_drop_zone(
            screen,
            gx,
            gy,
            tray_left=self._cached_tray_drop_left(screen),
        )
        self._drag_tray_left_cache.clear()
        if in_zone:
            self.move_cookie_to_tray(cookie_id)
            return
        self._physics.end_drag(cookie_id, vx, vy)
        self._ensure_physics_running()

    def _on_cookie_hopped(self, cookie_id: int) -> None:
        self._physics.apply_bite_hop(cookie_id)
        self._ensure_physics_running()

    def _place_box_behind_cookies(self) -> None:
        if (
            self._shutting_down
            or self._present_box is None
            or not self._present_box.isVisible()
            or not self._cookies
        ):
            return
        cookie_hwnds = [
            int(slot.window.winId())
            for slot in self._cookies
            if not slot.is_disposed and slot.window.isVisible()
        ]
        if not cookie_hwnds:
            return
        if not place_window_behind(int(self._present_box.winId()), cookie_hwnds):
            for slot in self._cookies:
                if not slot.is_disposed:
                    slot.window.raise_()

    def _on_scheduled_place_box_behind(self) -> None:
        self._raise_scheduled = False
        self._place_box_behind_cookies()

    def _schedule_raise_cookies_above_box(self) -> None:
        if self._shutting_down or not self._cookies:
            return
        self._place_box_behind_cookies()
        if not self._raise_scheduled:
            self._raise_scheduled = True
            QTimer.singleShot(0, self._on_scheduled_place_box_behind)

    def _on_ipc_message(self, message: str) -> None:
        if (
            not self._started
            or self._shutting_down
            or self._putting_away
            or message.strip() not in (DROP_COMMAND, WAKE_COMMAND)
        ):
            return
        if self._present_box is not None:
            if not self._present_box.isVisible():
                self._present_box.pop_in()
            else:
                self._present_box.raise_()
            self._present_box.trigger_pop()
            self._sync_ui_state()
        elif self._drop_into_tray_mode:
            self.drop_tray_cookie()
        else:
            self.drop_cookie()

    def _on_toggle_box(self) -> None:
        if self._present_box is None:
            return
        if self._present_box.isVisible() and not self._present_box.is_minimizing:
            self._present_box.start_minimize_to_tray()
        else:
            self._present_box.pop_in()
            self._sync_ui_state()

    def _on_hide_box(self) -> None:
        self._ping_pong_score = 0
        if self._box_tray is None and self.cookie_count == 0:
            self.shutdown()
            return
        self._sync_ui_state()

    def _on_paku_paku_all(self) -> None:
        # In 2A mode the gift box stays ready on screen or in the tray!
        for slot in list(self._cookies):
            slot.start_paku_paku()
        for tslot in list(self._tray_cookies):
            tslot.start_paku_paku()
        self._ensure_physics_running()

    def request_put_away(self) -> None:
        """Spin-yeet the gift box into a void portal and munch away any remaining cookies."""
        if self._shutting_down or self._putting_away:
            return
        self._putting_away = True
        self._ping_pong_score = 0
        if self._box_tray is not None:
            self._box_tray.hide()
        if self._present_box is not None and self._present_box.isVisible():
            self._present_box.start_yeet_into_void()
        if self.cookie_count > 0:
            self._on_paku_paku_all()
        self._check_empty_exit()

    def _on_yeet_finished(self) -> None:
        self._check_empty_exit()

    def _check_empty_exit(self) -> None:
        if self.cookie_count > 0:
            return
        if self._putting_away:
            if self._present_box is not None and self._present_box.is_yeeting:
                return
            self.shutdown()
            return
        has_persistent_box = (
            self._box_tray is not None
            or (self._present_box is not None and self._present_box.isVisible())
        )
        if not has_persistent_box:
            self.shutdown()

    def _on_cookie_finished(self, slot: DesktopCookieSlot) -> None:
        if slot in self._cookies:
            self._cookies.remove(slot)
        self._slots_by_id.pop(slot.cookie_id, None)
        self._physics.remove(slot.cookie_id)
        slot.deleteLater()

        if self.cookie_count == 0:
            self._check_empty_exit()
            if self._shutting_down:
                return
        self._sync_ui_state()

    def _on_tray_cookie_finished(self, slot: TrayCookieSlot) -> None:
        if slot in self._tray_cookies:
            self._tray_cookies.remove(slot)
        slot.deleteLater()

        if self.cookie_count == 0:
            self._check_empty_exit()
            if self._shutting_down:
                return
        self._sync_ui_state()

    def _sync_ui_state(self) -> None:
        total = self.cookie_count
        multi = total > 1
        for slot in self._cookies:
            slot.window.set_multi_cookie(multi)
        for tslot in self._tray_cookies:
            tslot.tray.set_exit_all_visible(multi)
        if self._present_box is not None:
            self._present_box.set_cookie_count(total)
        if self._box_tray is not None:
            box_visible = (
                self._present_box is not None
                and self._present_box.isVisible()
                and not self._present_box.is_minimizing
            )
            self._box_tray.set_state(cookie_count=total, box_visible=box_visible)

    def shutdown(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        if self._physics_timer.isActive():
            self._physics_timer.stop()
        if not self._custom_bounds:
            app_inst = QGuiApplication.instance()
            if isinstance(app_inst, QGuiApplication):
                for sig in (app_inst.screenAdded, app_inst.screenRemoved):
                    try:
                        sig.disconnect(self._on_screens_changed)
                    except (RuntimeError, TypeError):
                        pass
            self._unbind_screen_signals()
        if self._present_box is not None:
            self._present_box.hide()
            self._present_box.close()
        if self._box_tray is not None:
            self._box_tray.close()
        for slot in list(self._cookies):
            self._physics.remove(slot.cookie_id)
            slot.dispose()
            slot.deleteLater()
        self._cookies.clear()
        self._slots_by_id.clear()
        for tslot in list(self._tray_cookies):
            tslot.dispose()
            tslot.deleteLater()
        self._tray_cookies.clear()
        if self._started:
            self._single_instance.release()
            self._started = False
        self._quit_callback()


def run(argv: Sequence[str] | None = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    options = parse_cli_args(raw_args)

    if options.self_test:
        return run_self_test(options.self_test_report)

    set_app_user_model_id()

    app = QApplication([sys.argv[0], *raw_args])
    app.setQuitOnLastWindowClosed(False)

    profile = get_default_profile()
    app.setApplicationName(profile.app_name)
    app_icon = load_app_icon(profile.icon_filename)
    app.setWindowIcon(app_icon)

    def _create_cookie_window(cookie_id: int, seed: int) -> CookieWindow:
        return CookieWindow(cookie_id=cookie_id, seed=seed, profile=profile)

    present_box = PresentBoxWindow(profile=profile)
    box_tray = BoxTray(icon=app_icon, profile=profile, parent=app)
    single_instance = SingleInstance(parent=app)

    host = DeskWahHost(
        profile=profile,
        single_instance=single_instance,
        cookie_window_factory=_create_cookie_window,
        quit_callback=app.quit,
        present_box=present_box,
        box_tray=box_tray,
        stats_path=default_stats_path(),
        parent=app,
    )
    if not host.start():
        return 0
    return app.exec()
