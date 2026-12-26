"""Floating borderless purple-and-gold gacha Present Box cookie dispenser UI."""

from __future__ import annotations

import math
import random
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QImage,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QMenu, QWidget

from deskwah.core.cookie_physics import (
    GiftBoxPhysics,
    ScreenBounds,
    find_screen_for_point,
    is_in_tray_drop_zone,
)
from deskwah.core.persona import MascotProfile
from deskwah.ui.app_icon import (
    GIFT_BOX_BASE,
    GIFT_BOX_LIGHT,
    GIFT_BOX_SHADE,
    GIFT_OUTLINE,
    GIFT_RIBBON_BASE,
    GIFT_RIBBON_LIGHT,
    GIFT_RIBBON_SHADE,
    draw_cookie_icon,
    pick_random_cookie_seed,
)

BOX_CANVAS_W = 240
BOX_CANVAS_H = 288
BOX_BASE_Y = 228.0
BOX_WIDTH = 88.0
BOX_HEIGHT = 56.0
# Visual insets inside the 240x288 canvas so the gift box AND hover × button stay flush & visible
BOX_VISUAL_LEFT_INSET = 62.0
BOX_VISUAL_TOP_INSET = 92.0
BOX_VISUAL_RIGHT_INSET = 176.0  # lid & × outer right edge = 173.0 + 3px clean margin
BOX_VISUAL_BOTTOM_INSET = 228.0
BOX_COLLIDER_LEFT_INSET = 72.0
BOX_COLLIDER_TOP_INSET = 149.0
BOX_COLLIDER_RIGHT_INSET = 168.0
BOX_COLLIDER_BOTTOM_INSET = 228.0
BOX_VISUAL_CX = 120.0
BOX_VISUAL_CY = 180.0
SPAWN_MARGIN_RIGHT = 48.0
SCREEN_MARGIN_RIGHT = 12
SCREEN_MARGIN_BOTTOM = 10
DRAG_THRESHOLD_PX = 6
VELOCITY_WINDOW_SEC = 0.085
POP_DURATION_MS = 620.0
MINIMIZE_DURATION_MS = 220.0
YEET_DURATION_MS = 460.0
ARRIVE_DURATION_MS = 420.0
ARRIVE_INITIAL_VY = 560.0
ARRIVE_DROP_HEIGHT_PX = 0.0  # Align arrival Void Portal (local y=66) with grounded YEET portal
SCORE_PULSE_DURATION_MS = 180.0
SCORE_RESET_FADE_MS = 550.0
PING_PONG_COLD_THRESHOLD = 5
PING_PONG_WARM_THRESHOLD = 2
PING_PONG_WARM_COOLDOWN_MS = 12_000.0
POPIN_DURATION_MS = 200.0
DROP_FADE_DURATION_MS = 160.0
LAND_DURATION_MS = 280.0
PADDLE_HIT_DURATION_MS = 180.0
LAND_IMPACT_MIN_VY = 110.0
FRAME_INTERVAL_MS = 20
HOLD_RAIN_INITIAL_DELAY_MS = 220.0
HOLD_RAIN_INTERVAL_MS = 140.0

TRAY_BTN_CENTER = QPointF(128.0, 100.0)
CLOSE_BTN_CENTER = QPointF(158.0, 100.0)
BTN_RADIUS = 13.0
HOVER_LEAVE_DELAY_MS = 350
HOVER_BRIDGE_RECT = QRectF(72.0, 84.0, 104.0, 76.0)
HOVER_KEEP_RECT = QRectF(64.0, 82.0, 114.0, 156.0)

BOX_INTERIOR = QColor("#2c1f3a")
STAR_LAVENDER = QColor("#dcd0f8")
BTN_HOVER_CLOSE = QColor("#f28b82")


@dataclass(slots=True)
class _PopBurst:
    seed: int
    start_ms: float
    particles: list[tuple[float, float, float, float, QColor]]
    cookie_img: QImage | None = None
    elapsed_ms: float = 0.0

    @property
    def progress(self) -> float:
        return min(1.0, max(0.0, self.elapsed_ms / POP_DURATION_MS))

    @property
    def done(self) -> bool:
        return self.elapsed_ms >= POP_DURATION_MS


def _four_point_star(cx: float, cy: float, outer_r: float, inner_r: float, angle: float = 0.0) -> QPainterPath:
    path = QPainterPath()
    for i in range(8):
        r = outer_r if i % 2 == 0 else inner_r
        theta = angle + (i * math.pi / 4.0)
        pt = QPointF(cx + r * math.cos(theta), cy + r * math.sin(theta))
        if i == 0:
            path.moveTo(pt)
        else:
            path.lineTo(pt)
    path.closeSubpath()
    return path


def _ease_out_cubic(t: float) -> float:
    inv = 1.0 - max(0.0, min(1.0, t))
    return 1.0 - inv * inv * inv


def _ease_in_cubic(t: float) -> float:
    x = max(0.0, min(1.0, t))
    return x * x * x


def _ease_out_back(t: float) -> float:
    c1 = 1.70158
    c3 = c1 + 1.0
    x = max(0.0, min(1.0, t)) - 1.0
    return 1.0 + c3 * x * x * x + c1 * x * x


def _make_particles(seed: int) -> list[tuple[float, float, float, float, QColor]]:
    rng = random.Random(seed)
    particles: list[tuple[float, float, float, float, QColor]] = []
    # Fan stars mostly upward & sideways so it reads like a juicy gacha chest burst
    base_angles = (-150, -128, -106, -86, -64, -44, -22, -168)
    for idx, deg in enumerate(base_angles):
        angle = math.radians(deg + rng.uniform(-9.0, 9.0))
        dist = rng.uniform(50.0, 84.0)
        size = rng.uniform(8.5, 13.5) if idx % 2 == 0 else rng.uniform(5.5, 8.5)
        spin = rng.uniform(-0.8, 0.8)
        color = GIFT_RIBBON_LIGHT if idx % 3 != 0 else STAR_LAVENDER
        particles.append((angle, dist, size, spin, color))
    return particles


class PresentBoxWindow(QWidget):
    """Borderless translucent purple-and-gold gacha gift box sitting above the tray."""

    cookie_popped = Signal(int)
    cookie_dropped_from_hold = Signal(int)
    tray_cookie_popped = Signal(int)
    drop_into_tray_toggled = Signal(bool)
    front_touched = Signal()
    box_geometry_changed = Signal()
    hide_requested = Signal()
    yeet_finished = Signal()
    put_away_requested = Signal()
    eat_all_requested = Signal()

    def __init__(self, profile: MascotProfile, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._profile = profile
        self._cookie_count = 0
        self._drop_into_tray_mode = False
        self._pressed = False
        self._dragging = False
        self._dropped_during_hold = False
        self._suppress_next_context_menu = False
        self._right_holding = False
        self._right_hold_countdown_ms = 0.0
        self._hovered = False
        self._hover_btn: str | None = None
        self._pressed_btn: str | None = None
        self._press_global = QPoint()
        self._press_pos = QPoint()
        self._box_physics = GiftBoxPhysics()
        self._vel_samples: deque[tuple[float, float, float]] = deque(maxlen=16)
        self._bursts: list[_PopBurst] = []
        self._idle_phase = 0.0
        self._minimizing = False
        self._minimize_progress = 0.0
        self._yeeting = False
        self._yeet_progress = 0.0
        self._arriving = False
        self._arrive_progress = 0.0
        self._ping_pong_score = 0
        self._ping_pong_best = 0
        self._last_dropped_score = 0
        self._ping_pong_warm = False
        self._score_hud_visible = False
        self._warm_idle_ms = 0.0
        self._score_pulse_ms = SCORE_PULSE_DURATION_MS
        self._score_reset_fade_ms = SCORE_RESET_FADE_MS
        self._popping_in = False
        self._popin_progress = 1.0
        self._drop_fade_progress = 1.0
        self._land_active = False
        self._land_elapsed_ms = 0.0
        self._land_strength = 0.0
        self._land_puffs: list[tuple[float, float, float, QColor]] = []
        self._paddle_hit_active = False
        self._paddle_hit_elapsed_ms = 0.0
        self._paddle_hit_strength = 0.0
        self._paddle_sparks: list[tuple[float, float, float, float, float, QColor]] = []
        self._tray_drop_highlight = False
        self._tray_drop_left_provider: Callable[[ScreenBounds], float] | None = None
        self._drag_tray_left_cache: dict[ScreenBounds, float] = {}
        self._last_tick = time.monotonic()

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFixedSize(BOX_CANVAS_W, BOX_CANVAS_H)
        self.setMouseTracking(True)
        self.setToolTip(profile.gift_idle_label)

        self._anim_timer = QTimer(self)
        self._anim_timer.setTimerType(Qt.TimerType.CoarseTimer)
        self._anim_timer.setInterval(FRAME_INTERVAL_MS)
        self._anim_timer.timeout.connect(self._on_anim_tick)

        self._leave_timer = QTimer(self)
        self._leave_timer.setSingleShot(True)
        self._leave_timer.setInterval(HOVER_LEAVE_DELAY_MS)
        self._leave_timer.timeout.connect(self._on_leave_timeout)

    @property
    def cookie_count(self) -> int:
        return self._cookie_count

    @property
    def active_burst_count(self) -> int:
        return len(self._bursts)

    @property
    def is_hovered(self) -> bool:
        return self._hovered

    @property
    def is_minimizing(self) -> bool:
        return self._minimizing

    @property
    def is_yeeting(self) -> bool:
        return self._yeeting

    @property
    def is_arriving(self) -> bool:
        return self._arriving

    def _finish_arrival_immediately(self) -> None:
        if not self._arriving:
            return
        self._arriving = False
        self._arrive_progress = 0.0
        self.box_geometry_changed.emit()

    @property
    def ping_pong_score(self) -> int:
        return self._ping_pong_score

    @property
    def ping_pong_best(self) -> int:
        return self._ping_pong_best

    @property
    def is_ping_pong_warm(self) -> bool:
        return self._ping_pong_warm

    @property
    def is_score_hud_visible(self) -> bool:
        return self._score_hud_visible

    @property
    def is_right_holding(self) -> bool:
        return self._right_holding

    def set_ping_pong_best(self, best: int) -> None:
        self._ping_pong_best = max(0, best)

    def set_ping_pong_score(self, score: int, best: int) -> None:
        self._ping_pong_score = max(0, score)
        self._ping_pong_best = max(0, best)
        self._warm_idle_ms = 0.0
        threshold = (
            PING_PONG_WARM_THRESHOLD if self._ping_pong_warm else PING_PONG_COLD_THRESHOLD
        )
        if self._ping_pong_score >= threshold:
            self._ping_pong_warm = True
            self._score_hud_visible = True
            self._score_pulse_ms = 0.0
            self._score_reset_fade_ms = SCORE_RESET_FADE_MS
            self._last_tick = time.monotonic()
            if not self._anim_timer.isActive():
                self._anim_timer.start()
            self.update()

    def reset_ping_pong_score(self, best: int) -> None:
        show_fade = self._score_hud_visible and self._ping_pong_score > 0
        if show_fade:
            self._last_dropped_score = self._ping_pong_score
            self._score_reset_fade_ms = 0.0
        self._score_hud_visible = False
        self._ping_pong_score = 0
        self._ping_pong_best = max(0, best)
        self._warm_idle_ms = 0.0
        if show_fade:
            self._last_tick = time.monotonic()
            if not self._anim_timer.isActive():
                self._anim_timer.start()
            self.update()

    def start_yeet_into_void(self) -> None:
        """Squash, spin, and YEET the gift box up into a spinning purple-and-gold void vortex."""
        self._stop_right_hold()
        self._pressed = False
        self._dragging = False
        self._pressed_btn = None
        self._hover_btn = None
        self._tray_drop_highlight = False
        self._ping_pong_score = 0
        self._ping_pong_warm = False
        self._score_hud_visible = False
        self._warm_idle_ms = 0.0
        self._score_reset_fade_ms = SCORE_RESET_FADE_MS
        self._minimizing = False
        self._minimize_progress = 0.0
        self._arriving = False
        self._arrive_progress = 0.0
        self._popping_in = False
        self._yeeting = True
        self._yeet_progress = 0.0
        self.box_geometry_changed.emit()
        self._last_tick = time.monotonic()
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()

    @property
    def box_physics(self) -> GiftBoxPhysics:
        return self._box_physics

    @property
    def is_landing_active(self) -> bool:
        return self._land_active

    @property
    def is_tray_drop_highlighted(self) -> bool:
        return self._tray_drop_highlight

    @property
    def drop_into_tray_mode(self) -> bool:
        return self._drop_into_tray_mode

    def set_drop_into_tray_mode(self, enabled: bool) -> None:
        self._drop_into_tray_mode = bool(enabled)

    def set_tray_drop_left_provider(
        self,
        provider: Callable[[ScreenBounds], float] | None,
    ) -> None:
        self._tray_drop_left_provider = provider
        self._drag_tray_left_cache.clear()

    def _resolve_tray_drop_left(self, bounds: ScreenBounds) -> float | None:
        if self._tray_drop_left_provider is None:
            return None
        cached = self._drag_tray_left_cache.get(bounds)
        if cached is not None:
            return cached
        resolved = self._tray_drop_left_provider(bounds)
        self._drag_tray_left_cache[bounds] = resolved
        return resolved

    def tray_button_center(self) -> QPointF:
        return QPointF(TRAY_BTN_CENTER)

    def close_button_center(self) -> QPointF:
        return QPointF(CLOSE_BTN_CENTER)

    def hit_test_button(self, pos: QPoint | QPointF) -> str | None:
        pt = QPointF(pos)
        if math.hypot(pt.x() - TRAY_BTN_CENTER.x(), pt.y() - TRAY_BTN_CENTER.y()) <= BTN_RADIUS + 2.0:
            return "tray"
        if math.hypot(pt.x() - CLOSE_BTN_CENTER.x(), pt.y() - CLOSE_BTN_CENTER.y()) <= BTN_RADIUS + 2.0:
            return "close"
        return None

    def mouth_global_pos(self) -> QPointF:
        """Return global screen coordinates at the center of the open box mouth."""
        cx = BOX_CANVAS_W / 2.0
        base_y = BOX_BASE_Y
        local = QPointF(cx, base_y - BOX_HEIGHT - 10.0)
        return QPointF(self.x() + local.x(), self.y() + local.y())

    def collider_rect(self) -> tuple[float, float, float, float]:
        """Return global `(left, top, right, bottom)` bounds of the solid gift-box body & lid."""
        return (
            float(self.x()) + BOX_COLLIDER_LEFT_INSET,
            float(self.y()) + BOX_COLLIDER_TOP_INSET,
            float(self.x()) + BOX_COLLIDER_RIGHT_INSET,
            float(self.y()) + BOX_COLLIDER_BOTTOM_INSET,
        )

    def set_cookie_count(self, count: int) -> None:
        self._cookie_count = max(0, count)
        self._update_tooltip()

    def set_pressed_preview(self, pressed: bool) -> None:
        """Set squash state for deterministic visual previews or tests."""
        self._pressed = pressed
        self.update()

    def set_hovered_preview(self, hovered: bool, active_btn: str | None = None) -> None:
        """Set hover buttons state for deterministic visual previews or tests."""
        self._hovered = hovered
        self._hover_btn = active_btn
        self.update()

    def _put_away_text(self) -> str:
        if self._cookie_count > 0:
            return self._profile.put_away_with_cookies_label
        return self._profile.put_away_label

    def _update_tooltip(self) -> None:
        if self._hover_btn == "tray":
            self.setToolTip(self._profile.keep_in_tray_label)
        elif self._hover_btn == "close":
            self.setToolTip(self._put_away_text())
        else:
            self.setToolTip(self._status_text())

    def _all_screen_bounds(self) -> tuple[ScreenBounds, ...]:
        screens = QGuiApplication.screens()
        if not screens:
            primary = QGuiApplication.primaryScreen()
            if primary is None:
                return (ScreenBounds(0.0, 0.0, 1920.0, 1032.0),)
            screens = [primary]
        primary = QGuiApplication.primaryScreen()
        ordered = (
            [primary, *[s for s in screens if s is not primary]]
            if primary in screens
            else list(screens)
        )
        return tuple(
            ScreenBounds(
                left=float(s.availableGeometry().left()),
                top=float(s.availableGeometry().top()),
                right=float(s.availableGeometry().left() + s.availableGeometry().width()),
                bottom=float(s.availableGeometry().top() + s.availableGeometry().height()),
            )
            for s in ordered
        )

    def _screen_bounds(self) -> ScreenBounds:
        all_screens = self._all_screen_bounds()
        cx = float(self.x()) + BOX_VISUAL_CX
        cy = float(self.y()) + BOX_VISUAL_CY
        return find_screen_for_point(all_screens, cx, cy, all_screens[0])

    def _widget_bounds(self) -> ScreenBounds:
        s = self._screen_bounds()
        return ScreenBounds(
            left=s.left - BOX_VISUAL_LEFT_INSET,
            top=s.top - BOX_VISUAL_TOP_INSET,
            right=s.right - BOX_VISUAL_RIGHT_INSET,
            bottom=s.bottom - BOX_VISUAL_BOTTOM_INSET,
        )

    def _primary_bottom_right_pos(self) -> tuple[float, float]:
        primary_screen = self._all_screen_bounds()[0]
        x = primary_screen.right - BOX_VISUAL_RIGHT_INSET - SPAWN_MARGIN_RIGHT
        y = primary_screen.bottom - BOX_VISUAL_BOTTOM_INSET
        return x, y

    def place_bottom_right(self) -> None:
        self._finish_arrival_immediately()
        x, y = self._primary_bottom_right_pos()
        self.move(int(round(x)), int(round(y)))
        self._box_physics.set_resting_position(float(self.x()), float(self.y()))

    def drop_from_above(self) -> None:
        """Spawn the gift box mid-air out of a spinning purple-and-gold Void Portal."""
        primary_screen = self._all_screen_bounds()[0]
        x, target_y = self._primary_bottom_right_pos()
        start_y = max(primary_screen.top + 8.0, target_y - ARRIVE_DROP_HEIGHT_PX)
        self._minimizing = False
        self._minimize_progress = 0.0
        self._yeeting = False
        self._yeet_progress = 0.0
        self._arriving = True
        self._arrive_progress = 0.0
        self._ping_pong_score = 0
        self._last_dropped_score = 0
        self._ping_pong_warm = False
        self._score_hud_visible = False
        self._warm_idle_ms = 0.0
        self._score_pulse_ms = SCORE_PULSE_DURATION_MS
        self._score_reset_fade_ms = SCORE_RESET_FADE_MS
        self._popping_in = False
        self._popin_progress = 1.0
        self._pressed = False
        self._dragging = False
        self._pressed_btn = None
        self._land_active = False
        self._land_puffs.clear()
        self._drop_fade_progress = 1.0
        self.move(int(round(x)), int(round(start_y)))
        self._box_physics.drop_from_air(
            float(self.x()),
            float(self.y()),
            vx=0.0,
            vy=ARRIVE_INITIAL_VY,
        )
        self.show()
        self.box_geometry_changed.emit()
        self.front_touched.emit()
        self._last_tick = time.monotonic()
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()

    def current_drag_velocity(self) -> tuple[float, float]:
        """Return smoothed current drag velocity `(vx, vy)` for ping-pong paddle hits."""
        if not self._dragging or len(self._vel_samples) < 2:
            return 0.0, 0.0
        if time.monotonic() - self._vel_samples[-1][0] > VELOCITY_WINDOW_SEC:
            return 0.0, 0.0
        t0, x0, y0 = self._vel_samples[0]
        t1, x1, y1 = self._vel_samples[-1]
        dt = t1 - t0
        if dt < 1e-4:
            return 0.0, 0.0
        return (x1 - x0) / dt, (y1 - y0) / dt

    def trigger_paddle_hit(self, global_x: float, strength: float = 0.6) -> None:
        """Play a snappy spring bounce & star spark burst where a cookie hit the lid."""
        local_x = max(
            BOX_COLLIDER_LEFT_INSET,
            min(BOX_COLLIDER_RIGHT_INSET, global_x - float(self.x())),
        )
        s = min(1.0, max(0.3, strength))
        self._paddle_hit_active = True
        self._paddle_hit_elapsed_ms = 0.0
        self._paddle_hit_strength = s
        angles = (-145.0, -110.0, -70.0, -35.0)
        palette = (GIFT_RIBBON_LIGHT, STAR_LAVENDER)
        self._paddle_sparks = [
            (
                local_x,
                math.radians(deg),
                24.0 + 18.0 * s + (6.0 if idx % 2 == 0 else 0.0),
                6.0 + 3.0 * s,
                0.7 if idx % 2 == 0 else -0.7,
                palette[idx % len(palette)],
            )
            for idx, deg in enumerate(angles)
        ]
        self._last_tick = time.monotonic()
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()

    def _trigger_landing_squash(self, impact_speed: float) -> None:
        strength = min(1.0, max(0.30, impact_speed / 950.0))
        self._land_active = True
        self._land_elapsed_ms = 0.0
        self._land_strength = strength
        palette = (GIFT_RIBBON_LIGHT, STAR_LAVENDER, QColor("#efe6ff"))
        self._land_puffs = [
            (-1.0, 22.0 + 14.0 * i * strength, 4.5 + 2.2 * strength, palette[i % len(palette)])
            for i in range(3)
        ] + [
            (1.0, 22.0 + 14.0 * i * strength, 4.5 + 2.2 * strength, palette[i % len(palette)])
            for i in range(3)
        ]

    def _record_vel_sample(self, gx: float, gy: float) -> None:
        now = time.monotonic()
        self._vel_samples.append((now, gx, gy))
        cutoff = now - VELOCITY_WINDOW_SEC
        while len(self._vel_samples) > 2 and self._vel_samples[0][0] < cutoff:
            self._vel_samples.popleft()

    def _compute_release_velocity(self, gx: float, gy: float) -> tuple[float, float]:
        self._record_vel_sample(gx, gy)
        if len(self._vel_samples) < 2:
            return 0.0, 0.0
        t0, x0, y0 = self._vel_samples[0]
        t1, x1, y1 = self._vel_samples[-1]
        dt = t1 - t0
        if dt < 1e-4:
            return 0.0, 0.0
        return (x1 - x0) / dt, (y1 - y0) / dt

    def _start_right_hold(self) -> None:
        self._right_holding = True
        self._right_hold_countdown_ms = HOLD_RAIN_INITIAL_DELAY_MS

    def _stop_right_hold(self) -> None:
        self._right_holding = False
        self._right_hold_countdown_ms = 0.0

    def _cancel_drag_if_active(self) -> None:
        self._stop_right_hold()
        if not self._dragging:
            self._pressed = False
            return
        self._pressed = False
        self._dragging = False
        self._dropped_during_hold = False
        self._tray_drop_highlight = False
        self._drag_tray_left_cache.clear()
        self._box_physics.end_drag(0.0, 0.0)
        self._last_tick = time.monotonic()
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()

    def start_minimize_to_tray(self, *, immediate: bool = False) -> None:
        """Shrink and fly toward the bottom-right tray corner before hiding."""
        self._stop_right_hold()
        self._pressed = False
        self._dragging = False
        self._pressed_btn = None
        self._hover_btn = None
        self._tray_drop_highlight = False
        self._ping_pong_score = 0
        self._ping_pong_warm = False
        self._score_hud_visible = False
        self._warm_idle_ms = 0.0
        self._score_reset_fade_ms = SCORE_RESET_FADE_MS
        self._finish_arrival_immediately()
        self._popping_in = False
        if immediate:
            self._minimizing = False
            self._minimize_progress = 0.0
            self.hide()
            self.hide_requested.emit()
            return
        if self._minimizing:
            return
        self._minimizing = True
        self._minimize_progress = 0.0
        self.box_geometry_changed.emit()
        self._last_tick = time.monotonic()
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()

    def pop_in(self) -> None:
        """Show the gift box rising back from the bottom-right tray corner."""
        self._finish_arrival_immediately()
        self._minimizing = False
        self._minimize_progress = 0.0
        self._popping_in = True
        self._popin_progress = 0.0
        self._pressed = False
        self._dragging = False
        self._pressed_btn = None
        if not self.isVisible():
            self.place_bottom_right()
        self.show()
        self.front_touched.emit()
        self._last_tick = time.monotonic()
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        self.box_geometry_changed.emit()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.front_touched.emit()
        self.box_geometry_changed.emit()
        self._last_tick = time.monotonic()
        if not self._anim_timer.isActive():
            self._anim_timer.start()

    def focusInEvent(self, event) -> None:  # noqa: N802
        super().focusInEvent(event)
        self.front_touched.emit()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._stop_right_hold()
        self._leave_timer.stop()
        self._hovered = False
        self._hover_btn = None
        self._pressed_btn = None
        self._tray_drop_highlight = False
        self.box_geometry_changed.emit()
        if not self._bursts and not self._minimizing and self._anim_timer.isActive():
            self._anim_timer.stop()

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        self._leave_timer.stop()
        self._hovered = True
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self._leave_timer.start()

    def _on_leave_timeout(self) -> None:
        if self.isVisible():
            local_pos = self.mapFromGlobal(QCursor.pos())
            if HOVER_KEEP_RECT.contains(QPointF(local_pos)):
                self._leave_timer.start()
                return
        self._hovered = False
        self._hover_btn = None
        self._update_tooltip()
        self.update()

    def trigger_pop(self, seed: int | None = None, *, emit_signal: bool = True) -> int:
        """Trigger a stackable gacha POP! burst and optionally emit `cookie_popped`."""
        resolved_seed = pick_random_cookie_seed() if seed is None else seed
        cookie_img = (
            draw_cookie_icon(48, seed=resolved_seed, bites=0)
            if self._drop_into_tray_mode
            else None
        )
        burst = _PopBurst(
            seed=resolved_seed,
            start_ms=time.monotonic() * 1000.0,
            particles=_make_particles(resolved_seed),
            cookie_img=cookie_img,
        )
        self._bursts.append(burst)
        self._last_tick = time.monotonic()
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()
        if emit_signal:
            self.cookie_popped.emit(resolved_seed)
        return resolved_seed

    def trigger_hold_pop(self, seed: int | None = None, *, emit_signal: bool = True) -> int:
        """Trigger a gentle POP! burst while holding the box and emit `cookie_dropped_from_hold`."""
        resolved_seed = pick_random_cookie_seed() if seed is None else seed
        cookie_img = (
            draw_cookie_icon(48, seed=resolved_seed, bites=0)
            if self._drop_into_tray_mode
            else None
        )
        burst = _PopBurst(
            seed=resolved_seed,
            start_ms=time.monotonic() * 1000.0,
            particles=_make_particles(resolved_seed),
            cookie_img=cookie_img,
        )
        self._bursts.append(burst)
        self._last_tick = time.monotonic()
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()
        if emit_signal:
            self.cookie_dropped_from_hold.emit(resolved_seed)
        return resolved_seed

    def trigger_tray_pop(self, seed: int | None = None, *, emit_signal: bool = True) -> int:
        """Always trigger a gacha POP! with flying cookie arc straight into the system tray."""
        resolved_seed = pick_random_cookie_seed() if seed is None else seed
        burst = _PopBurst(
            seed=resolved_seed,
            start_ms=time.monotonic() * 1000.0,
            particles=_make_particles(resolved_seed),
            cookie_img=draw_cookie_icon(48, seed=resolved_seed, bites=0),
        )
        self._bursts.append(burst)
        self._last_tick = time.monotonic()
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()
        if emit_signal:
            self.tray_cookie_popped.emit(resolved_seed)
        return resolved_seed

    def advance_animation_ms(self, delta_ms: float) -> None:
        """Advance idle twinkle, bursts, right-hold rain, physics, landing squash, minimize, and pop-in."""
        if self._right_holding:
            if self._minimizing or not self.isVisible() or not (self._pressed or self._dragging):
                self._stop_right_hold()
            else:
                self._right_hold_countdown_ms -= delta_ms
                while self._right_holding and self._right_hold_countdown_ms <= 0.0:
                    self.trigger_hold_pop()
                    self._right_hold_countdown_ms += HOLD_RAIN_INTERVAL_MS

        self._idle_phase += delta_ms * 0.004
        for burst in self._bursts:
            burst.elapsed_ms += delta_ms
        self._bursts = [b for b in self._bursts if not b.done]

        if self._drop_fade_progress < 1.0:
            self._drop_fade_progress = min(
                1.0,
                self._drop_fade_progress + delta_ms / DROP_FADE_DURATION_MS,
            )

        if self._arriving:
            self._arrive_progress += delta_ms / ARRIVE_DURATION_MS
            if self._arrive_progress >= 1.0:
                self._arrive_progress = 0.0
                self._arriving = False
                self.box_geometry_changed.emit()

        if (
            not self._arriving
            and not self._yeeting
            and not self._minimizing
            and not self._box_physics.dragging
            and not self._box_physics.sleeping
        ):
            self._box_physics.step_multi(
                delta_ms / 1000.0,
                self._all_screen_bounds(),
                left_inset=BOX_VISUAL_LEFT_INSET,
                top_inset=BOX_VISUAL_TOP_INSET,
                right_inset=BOX_VISUAL_RIGHT_INSET,
                bottom_inset=BOX_VISUAL_BOTTOM_INSET,
                visual_cx=BOX_VISUAL_CX,
                visual_cy=BOX_VISUAL_CY,
            )
            self.move(int(round(self._box_physics.x)), int(round(self._box_physics.y)))
            if self._box_physics.last_impact_speed >= LAND_IMPACT_MIN_VY:
                self._trigger_landing_squash(self._box_physics.last_impact_speed)

        if self._land_active:
            self._land_elapsed_ms += delta_ms
            if self._land_elapsed_ms >= LAND_DURATION_MS:
                self._land_active = False
                self._land_elapsed_ms = 0.0
                self._land_puffs.clear()

        if self._paddle_hit_active:
            self._paddle_hit_elapsed_ms += delta_ms
            if self._paddle_hit_elapsed_ms >= PADDLE_HIT_DURATION_MS:
                self._paddle_hit_active = False
                self._paddle_hit_elapsed_ms = 0.0
                self._paddle_sparks.clear()

        if self._score_pulse_ms < SCORE_PULSE_DURATION_MS:
            self._score_pulse_ms = min(SCORE_PULSE_DURATION_MS, self._score_pulse_ms + delta_ms)
        if self._score_reset_fade_ms < SCORE_RESET_FADE_MS:
            self._score_reset_fade_ms = min(
                SCORE_RESET_FADE_MS,
                self._score_reset_fade_ms + delta_ms,
            )
        if self._ping_pong_warm and self._ping_pong_score == 0:
            self._warm_idle_ms += delta_ms
            if self._warm_idle_ms >= PING_PONG_WARM_COOLDOWN_MS:
                self._ping_pong_warm = False
                self._warm_idle_ms = 0.0

        if self._popping_in:
            self._popin_progress += delta_ms / POPIN_DURATION_MS
            if self._popin_progress >= 1.0:
                self._popin_progress = 1.0
                self._popping_in = False

        emit_hidden = False
        if self._minimizing:
            self._minimize_progress += delta_ms / MINIMIZE_DURATION_MS
            if self._minimize_progress >= 1.0:
                self._minimize_progress = 0.0
                self._minimizing = False
                self.hide()
                emit_hidden = True

        emit_yeeted = False
        if self._yeeting:
            self._yeet_progress += delta_ms / YEET_DURATION_MS
            if self._yeet_progress >= 1.0:
                self._yeet_progress = 0.0
                self._yeeting = False
                self.hide()
                emit_yeeted = True

        self.update()
        if emit_hidden:
            self.hide_requested.emit()
        if emit_yeeted:
            self.yeet_finished.emit()

    def _on_anim_tick(self) -> None:
        now = time.monotonic()
        dt_ms = min(80.0, max(1.0, (now - self._last_tick) * 1000.0))
        self._last_tick = now
        self.advance_animation_ms(dt_ms)
        if (
            not self.isVisible()
            and not self._bursts
            and not self._minimizing
            and not self._yeeting
            and not self._arriving
            and not self._popping_in
            and self._anim_timer.isActive()
        ):
            self._anim_timer.stop()

    def focusOutEvent(self, event) -> None:  # noqa: N802
        super().focusOutEvent(event)
        self._cancel_drag_if_active()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self.front_touched.emit()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._yeeting:
            event.accept()
            return
        self._finish_arrival_immediately()
        if event.button() == Qt.MouseButton.MiddleButton and not self._minimizing:
            self.front_touched.emit()
            self.trigger_tray_pop()
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton and not self._minimizing:
            if self._pressed or self._dragging:
                self._suppress_next_context_menu = True
                self._dropped_during_hold = True
                self._start_right_hold()
                self.trigger_hold_pop()
                event.accept()
                return
            self._suppress_next_context_menu = False
            self.front_touched.emit()
        if event.button() == Qt.MouseButton.LeftButton and not self._minimizing:
            self.front_touched.emit()
            hit = self.hit_test_button(event.position())
            if self._hovered and hit is not None:
                self._pressed_btn = hit
                self._hover_btn = hit
                self.update()
                event.accept()
                return
            self._pressed_btn = None
            self._pressed = True
            self._dragging = False
            self._dropped_during_hold = False
            self._suppress_next_context_menu = False
            gpos = event.globalPosition()
            self._press_global = gpos.toPoint()
            self._press_pos = self.pos()
            self._vel_samples.clear()
            self._record_vel_sample(gpos.x(), gpos.y())
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._yeeting:
            event.accept()
            return
        if (
            event.button() == Qt.MouseButton.RightButton
            and (self._pressed or self._dragging)
            and not self._minimizing
        ):
            self._suppress_next_context_menu = True
            self._dropped_during_hold = True
            self._start_right_hold()
            self.trigger_hold_pop()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._yeeting:
            event.accept()
            return
        if self._pressed_btn is not None:
            hit = self.hit_test_button(event.position())
            if hit != self._hover_btn:
                self._hover_btn = hit
                self._update_tooltip()
                self.update()
            event.accept()
            return

        if self._right_holding and not (event.buttons() & Qt.MouseButton.RightButton):
            self._stop_right_hold()

        if self._dragging and not (event.buttons() & Qt.MouseButton.LeftButton):
            self._cancel_drag_if_active()
            event.accept()
            return

        if (self._pressed or self._dragging) and (event.buttons() & Qt.MouseButton.LeftButton):
            gpos = event.globalPosition()
            delta = gpos.toPoint() - self._press_global
            if not self._dragging and delta.manhattanLength() >= DRAG_THRESHOLD_PX:
                self._dragging = True
                self._pressed = False
                self._hover_btn = None
                self._drag_tray_left_cache.clear()
                self._box_physics.begin_drag(float(self.x()), float(self.y()))
                self.update()
            if self._dragging:
                target = self._press_pos + delta
                self._record_vel_sample(gpos.x(), gpos.y())
                self._box_physics.move_drag(float(target.x()), float(target.y()))
                self.move(target)
                sb = self._screen_bounds()
                in_zone = is_in_tray_drop_zone(
                    sb,
                    gpos.x(),
                    gpos.y(),
                    tray_left=self._resolve_tray_drop_left(sb),
                )
                if in_zone != self._tray_drop_highlight:
                    self._tray_drop_highlight = in_zone
                    self.update()
            event.accept()
            return

        if self._hovered and not self._minimizing:
            hit = self.hit_test_button(event.position())
            if hit != self._hover_btn:
                self._hover_btn = hit
                self._update_tooltip()
                self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._yeeting:
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton:
            self._stop_right_hold()
            if self._suppress_next_context_menu:
                event.accept()
                return
            super().mouseReleaseEvent(event)
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._stop_right_hold()
            if self._pressed_btn is not None:
                pressed_btn = self._pressed_btn
                self._pressed_btn = None
                hit = self.hit_test_button(event.position())
                self.update()
                if hit == pressed_btn:
                    if pressed_btn == "tray":
                        self.start_minimize_to_tray()
                    elif pressed_btn == "close":
                        self.put_away_requested.emit()
                event.accept()
                return

            was_dragging = self._dragging
            was_pressed = self._pressed
            was_dropped_during_hold = self._dropped_during_hold
            self._pressed = False
            self._dragging = False
            self._dropped_during_hold = False
            self._tray_drop_highlight = False
            self.update()
            if was_dragging:
                gpos = event.globalPosition()
                sb = self._screen_bounds()
                in_zone = is_in_tray_drop_zone(
                    sb,
                    gpos.x(),
                    gpos.y(),
                    tray_left=self._resolve_tray_drop_left(sb),
                )
                self._drag_tray_left_cache.clear()
                if in_zone:
                    self.start_minimize_to_tray()
                else:
                    vx, vy = self._compute_release_velocity(gpos.x(), gpos.y())
                    self._box_physics.end_drag(vx, vy)
                    self._last_tick = time.monotonic()
                    if not self._anim_timer.isActive():
                        self._anim_timer.start()
            elif was_pressed and not was_dropped_during_hold:
                self.trigger_pop()
            self.front_touched.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        if self._yeeting or self._pressed or self._dragging or self._suppress_next_context_menu:
            self._suppress_next_context_menu = False
            event.accept()
            return
        menu = QMenu(self)
        status_action = QAction(self._status_text(), menu)
        status_action.setEnabled(False)
        menu.addAction(status_action)
        menu.addSeparator()

        keep_action = QAction(self._profile.keep_in_tray_label, menu)
        keep_action.triggered.connect(lambda: self.start_minimize_to_tray())
        menu.addAction(keep_action)

        drop_mode_action = QAction(self._profile.drop_into_tray_mode_label, menu)
        drop_mode_action.setCheckable(True)
        drop_mode_action.setChecked(self._drop_into_tray_mode)
        drop_mode_action.triggered.connect(
            lambda checked: self.drop_into_tray_toggled.emit(bool(checked))
        )
        menu.addAction(drop_mode_action)

        if self._cookie_count > 0:
            eat_label = (
                self._profile.exit_label
                if self._cookie_count == 1
                else self._profile.exit_all_label
            )
            eat_action = QAction(eat_label, menu)
            eat_action.triggered.connect(self.eat_all_requested.emit)
            menu.addAction(eat_action)

        menu.addSeparator()
        put_away = QAction(self._put_away_text(), menu)
        put_away.triggered.connect(self.put_away_requested.emit)
        menu.addAction(put_away)

        menu.exec(event.globalPos())
        self.front_touched.emit()

    def _status_text(self) -> str:
        if self._cookie_count <= 0:
            return self._profile.gift_idle_label
        if self._cookie_count == 1:
            return self._profile.status_label
        return self._profile.gift_multi_status_template.format(count=self._cookie_count)

    def _current_pose(self) -> tuple[float, float, float, float, float]:
        """Return (scale_x, scale_y, lid_lift_px, lid_tilt_deg, glow_alpha)."""
        if self._pressed and not self._bursts:
            return 1.13, 0.85, 0.0, 0.0, 0.0

        if self._bursts:
            # Use the newest burst for springy squash/stretch & lid bounce
            t = self._bursts[-1].progress
            if t < 0.16:
                u = _ease_out_back(t / 0.16)
                sx = 1.0 - 0.14 * u
                sy = 1.0 + 0.18 * u
                lid_lift = 36.0 * u
                lid_tilt = -16.0 * u
                glow = min(1.0, t / 0.12)
            else:
                u = (t - 0.16) / 0.84
                damp = math.exp(-4.5 * u) * math.cos(u * math.pi * 2.5)
                sx = 1.0 - 0.10 * damp
                sy = 1.0 + 0.12 * damp
                lid_env = (
                    1.0
                    if u < 0.25
                    else max(0.0, 1.0 - _ease_out_cubic(min(1.0, (u - 0.25) / 0.55)))
                )
                lid_lift = 36.0 * lid_env
                lid_tilt = -16.0 * lid_env
                glow = max(0.0, 1.0 - u * 1.45)
            return sx, sy, lid_lift, lid_tilt, glow

        if self._land_active:
            t = min(1.0, self._land_elapsed_ms / LAND_DURATION_MS)
            s = self._land_strength
            if t < 0.30:
                u = _ease_out_cubic(t / 0.30)
                sx = 1.0 + 0.22 * s * u
                sy = 1.0 - 0.20 * s * u
                lid_lift = 0.0
            else:
                u = (t - 0.30) / 0.70
                damp = math.exp(-4.8 * u) * math.cos(u * math.pi * 2.0)
                sx = 1.0 + 0.22 * s * damp
                sy = 1.0 - 0.20 * s * damp
                lid_lift = max(0.0, 6.0 * s * math.sin(u * math.pi) * (1.0 - u))
            return sx, sy, lid_lift, 0.0, 0.0

        if self._paddle_hit_active:
            t = min(1.0, self._paddle_hit_elapsed_ms / PADDLE_HIT_DURATION_MS)
            s = self._paddle_hit_strength
            damp = math.exp(-5.0 * t) * math.cos(t * math.pi * 2.0)
            sx = 1.0 + 0.14 * s * damp
            sy = 1.0 - 0.12 * s * damp
            lid_lift = 4.0 * s * max(0.0, math.sin(t * math.pi))
            glow = 0.35 * (1.0 - t)
            return sx, sy, lid_lift, 0.0, glow

        if (
            not self._box_physics.dragging
            and not self._box_physics.sleeping
            and self._box_physics.vy > 220.0
        ):
            stretch = min(1.0, (self._box_physics.vy - 220.0) / 1000.0)
            return 1.0 - 0.07 * stretch, 1.0 + 0.09 * stretch, 0.0, 0.0, 0.0

        return 1.0, 1.0, 0.0, 0.0, 0.0

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.render_scene(p)
        p.end()

    def _draw_hover_buttons(self, p: QPainter) -> None:
        if (
            not self._hovered
            or self._dragging
            or self._minimizing
            or self._yeeting
            or self._arriving
            or self._popping_in
        ):
            return

        # Invisible (alpha=1) hit-test bridge so Win32 WS_EX_LAYERED does not
        # click-through the transparent gap between the gift box and ▾ / ×.
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 1))
        p.drawRect(HOVER_BRIDGE_RECT)

        buttons = (
            ("tray", TRAY_BTN_CENTER, GIFT_RIBBON_LIGHT),
            ("close", CLOSE_BTN_CENTER, BTN_HOVER_CLOSE),
        )
        for btn_id, center, hover_fill in buttons:
            active = self._hover_btn == btn_id
            fill = hover_fill if active else GIFT_BOX_SHADE
            glyph_color = GIFT_OUTLINE if active else GIFT_RIBBON_LIGHT

            p.setPen(QPen(GIFT_OUTLINE, 2.2))
            p.setBrush(fill)
            p.drawEllipse(center, BTN_RADIUS, BTN_RADIUS)

            gpen = QPen(
                glyph_color,
                2.2,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            p.setPen(gpen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            if btn_id == "tray":
                # Crisp downward chevron ▾ indicating minimize/keep in tray
                chev = QPainterPath()
                chev.moveTo(center.x() - 4.2, center.y() - 1.6)
                chev.lineTo(center.x(), center.y() + 2.8)
                chev.lineTo(center.x() + 4.2, center.y() - 1.6)
                p.drawPath(chev)
            else:
                # Crisp cross × indicating yeet into the void / exit
                d = 3.6
                p.drawLine(QPointF(center.x() - d, center.y() - d), QPointF(center.x() + d, center.y() + d))
                p.drawLine(QPointF(center.x() + d, center.y() - d), QPointF(center.x() - d, center.y() + d))

    def _draw_void_vortex(
        self,
        p: QPainter,
        vx: float,
        vy: float,
        t: float,
        *,
        reverse: bool = False,
    ) -> None:
        """Draw the spinning purple-and-gold void portal above the gift box during YEET or arrival."""
        if reverse:
            if t < 0.22:
                scale = _ease_out_back(t / 0.22)
            elif t < 0.76:
                scale = 1.0 + 0.06 * math.sin((t - 0.22) * math.pi * 6.0)
            else:
                scale = max(0.0, 1.0 - _ease_in_cubic((t - 0.76) / 0.24))
            spin_deg = -t * 540.0
            flash_start = 0.76
            flash_span = 0.24
        else:
            if t < 0.05:
                return
            if t < 0.28:
                scale = _ease_out_back((t - 0.05) / 0.23)
            elif t < 0.80:
                scale = 1.0 + 0.06 * math.sin((t - 0.28) * math.pi * 6.0)
            else:
                scale = max(0.0, 1.0 - _ease_in_cubic((t - 0.80) / 0.20))
            spin_deg = t * 540.0
            flash_start = 0.80
            flash_span = 0.20

        rx = 52.0 * scale
        ry = 26.0 * scale

        p.save()
        p.translate(vx, vy)

        # Outer purple-lavender glow halo
        halo = QRadialGradient(QPointF(0.0, 0.0), max(4.0, rx * 1.45))
        halo.setColorAt(0.0, QColor(125, 91, 201, 220))
        halo.setColorAt(0.55, QColor(125, 91, 201, 120))
        halo.setColorAt(1.0, QColor(125, 91, 201, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(0.0, 0.0), rx * 1.45, ry * 1.55)

        # Deep void core
        p.setBrush(QColor("#12081e"))
        p.setPen(QPen(QColor("#dcd0f8"), max(1.2, 2.6 * scale)))
        p.drawEllipse(QPointF(0.0, 0.0), rx, ry)

        # Spinning spiral arcs inside the vortex
        arc_colors = (
            QColor("#7d5bc9"),
            QColor("#dcd0f8"),
            QColor("#ffd17a"),
            QColor("#7d5bc9"),
        )
        p.save()
        p.scale(1.0, 0.52)
        p.rotate(spin_deg)
        for idx, color in enumerate(arc_colors):
            r = max(4.0, rx * (0.34 + 0.17 * idx))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(
                QPen(
                    color,
                    max(1.2, 3.2 * scale),
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                )
            )
            start_angle = int((idx * 90.0) * 16)
            p.drawArc(QRectF(-r, -r, r * 2.0, r * 2.0), start_angle, int(135 * 16))
        p.restore()

        # Orbiting rim sparkle stars
        for idx in range(4):
            ang = math.radians(spin_deg * 0.9 + idx * 90.0)
            sx = rx * 1.12 * math.cos(ang)
            sy = ry * 1.12 * math.sin(ang)
            star_color = GIFT_RIBBON_LIGHT if idx % 2 == 0 else STAR_LAVENDER
            p.setBrush(star_color)
            p.setPen(QPen(GIFT_OUTLINE, 1.1))
            p.drawPath(_four_point_star(sx, sy, max(1.5, 6.2 * scale), max(0.6, 2.2 * scale), angle=ang))

        # Snap-shut golden flash at the very end
        if t >= flash_start:
            ft = (t - flash_start) / flash_span
            flash_r = 12.0 + 34.0 * _ease_out_cubic(ft)
            flash_alpha = int(255 * max(0.0, 1.0 - ft))
            p.setBrush(QColor(255, 224, 130, flash_alpha))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawPath(_four_point_star(0.0, 0.0, flash_r, flash_r * 0.30, angle=ft * 1.1))

        p.restore()

    def _draw_ping_pong_score(self, p: QPainter, cx: float) -> None:
        """Render the floating purple-and-gold juggle score pill below the gift box."""
        if self._score_hud_visible and self._ping_pong_score > 0:
            text = f"×{self._ping_pong_score}"
            pulse_t = min(1.0, self._score_pulse_ms / SCORE_PULSE_DURATION_MS)
            scale = 1.0 + 0.26 * (1.0 - _ease_out_cubic(pulse_t))
            alpha = 1.0
            border = QColor("#f3b85e")
            fg = QColor("#ffd17a")
            show_best = self._ping_pong_best >= 2
            y_offset = 0.0
        elif self._score_reset_fade_ms < SCORE_RESET_FADE_MS and self._last_dropped_score > 0:
            text = f"{self._last_dropped_score} → 0"
            ft = min(1.0, self._score_reset_fade_ms / SCORE_RESET_FADE_MS)
            scale = 1.0 - 0.08 * ft
            alpha = max(0.0, 1.0 - ft * ft)
            border = QColor("#f28b82")
            fg = QColor("#f28b82")
            show_best = False
            y_offset = 8.0 * ft
        else:
            return

        score_font = QFont("Segoe UI", 13, QFont.Weight.Bold)
        fm = QFontMetricsF(score_font)
        pill_w = max(54.0, fm.horizontalAdvance(text) + 24.0)
        pill_h = 28.0
        pill_y = BOX_BASE_Y + 22.0 + y_offset

        p.save()
        p.setOpacity(alpha)
        p.translate(cx, pill_y)
        p.scale(scale, scale)

        rect = QRectF(-pill_w / 2.0, -pill_h / 2.0, pill_w, pill_h)
        p.setPen(QPen(border, 2.2))
        p.setBrush(QColor(44, 31, 58, 232))
        p.drawRoundedRect(rect, 13.0, 13.0)

        p.setFont(score_font)
        p.setPen(fg)
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

        if show_best:
            best_font = QFont("Segoe UI", 7, QFont.Weight.Bold)
            p.setFont(best_font)
            p.setPen(QColor("#dcd0f8"))
            p.drawText(
                QRectF(-56.0, pill_h / 2.0 + 1.0, 112.0, 14.0),
                Qt.AlignmentFlag.AlignCenter,
                f"BEST {self._ping_pong_best}",
            )

        p.restore()

    def render_scene(self, p: QPainter) -> None:
        """Draw the present box, gacha bursts, idle twinkle, score pill, void yeet, and hover buttons."""
        cx = BOX_CANVAS_W / 2.0
        base_y = BOX_BASE_Y
        box_w = BOX_WIDTH
        box_h = BOX_HEIGHT
        lid_w = 102.0
        lid_h = 26.0
        rib_w = 21.0
        outline_w = 4.2

        if self._yeeting:
            t = min(1.0, max(0.0, self._yeet_progress))
            self._draw_void_vortex(p, cx, 66.0, t)
            if t >= 0.82:
                return
        if self._arriving:
            t = min(1.0, max(0.0, self._arrive_progress))
            self._draw_void_vortex(p, cx, 66.0, t, reverse=True)
            if 0.20 <= t < 0.50:
                bt = (t - 0.20) / 0.30
                ring_r = 18.0 + 46.0 * _ease_out_cubic(bt)
                ring_alpha = int(190 * (1.0 - bt) * (1.0 - bt))
                if ring_alpha > 2:
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.setPen(QPen(QColor(220, 208, 248, ring_alpha), max(1.2, 4.0 * (1.0 - bt))))
                    p.drawEllipse(QPointF(cx, 66.0), ring_r, ring_r * 0.65)
            if t < 0.20:
                return

        # Apply fly-to-tray minimize, void yeet, or pop-in window transition transform
        p.save()
        if self._yeeting:
            t = min(1.0, max(0.0, self._yeet_progress))
            if t < 0.20:
                u = _ease_out_cubic(t / 0.20)
                p.translate(cx, base_y + 6.0 * u)
                p.scale(1.0 + 0.24 * u, 1.0 - 0.28 * u)
                p.translate(-cx, -base_y)
            else:
                u = (t - 0.20) / 0.62
                fly_x = cx + 16.0 * math.sin(u * math.pi)
                fly_y = 195.0 + (66.0 - 195.0) * _ease_in_cubic(u)
                spin_deg = 540.0 * (u ** 1.15)
                shrink = max(0.05, (1.0 - u) ** 1.35)
                opacity = 1.0 if u < 0.72 else max(0.0, 1.0 - (u - 0.72) / 0.28)
                p.setOpacity(opacity)
                p.translate(fly_x, fly_y)
                p.rotate(spin_deg)
                p.scale(shrink, shrink)
                p.translate(-cx, -195.0)
        elif self._arriving:
            t = min(1.0, max(0.0, self._arrive_progress))
            u = (t - 0.20) / 0.80
            fly_x = cx - 14.0 * math.sin(u * math.pi)
            fly_y = 66.0 + (195.0 - 66.0) * (0.25 * u + 0.75 * u * u)
            spin_deg = -540.0 * ((1.0 - u) ** 1.25)
            pop_scale = 0.10 + 0.90 * _ease_out_back(min(1.0, u / 0.68))
            opacity = min(1.0, u / 0.22)
            p.setOpacity(opacity)
            p.translate(fly_x, fly_y)
            p.rotate(spin_deg)
            p.scale(max(0.05, pop_scale), max(0.05, pop_scale))
            p.translate(-cx, -195.0)
        elif self._minimizing:
            t = _ease_in_cubic(self._minimize_progress)
            scale = 1.0 - 0.88 * t
            tx = cx + 68.0 * t
            ty = base_y + 24.0 * t
            p.setOpacity(max(0.0, 1.0 - t))
            p.translate(tx, ty)
            p.scale(scale, scale)
            p.translate(-cx, -base_y)
        elif self._popping_in:
            t = min(1.0, max(0.0, self._popin_progress))
            eased = _ease_out_back(t)
            scale = 0.25 + 0.75 * eased
            tx = cx + 48.0 * (1.0 - _ease_out_cubic(t))
            ty = base_y + 18.0 * (1.0 - _ease_out_cubic(t))
            p.setOpacity(min(1.0, t * 2.2))
            p.translate(tx, ty)
            p.scale(max(0.1, scale), max(0.1, scale))
            p.translate(-cx, -base_y)
        elif self._drop_fade_progress < 1.0:
            p.setOpacity(self._drop_fade_progress)
        elif self._tray_drop_highlight:
            center_y = base_y - box_h * 0.55
            p.setPen(QPen(GIFT_RIBBON_BASE, 2.4))
            p.setBrush(QColor(253, 226, 164, 150))
            p.drawEllipse(QPointF(cx, center_y), 66.0, 66.0)
            p.translate(cx, center_y)
            p.scale(0.82, 0.82)
            p.translate(-cx, -center_y)

        sx, sy, lid_lift, lid_tilt, glow_alpha = self._current_pose()

        # Soft height-responsive grounded shadow under the box (hidden during portal spins)
        if not self._arriving and not self._yeeting:
            bounds = self._widget_bounds()
            height_above = max(0.0, bounds.bottom - float(self.y()))
            shadow_factor = max(0.32, 1.0 - height_above / 360.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(18, 12, 26, int(85 * shadow_factor)))
            p.drawEllipse(
                QPointF(cx, base_y + 3.0),
                (box_w * 0.56) * sx * shadow_factor,
                9.0 * shadow_factor,
            )

        # Back shockwave rings & warm gacha aura
        mouth_y = base_y - box_h * sy
        if glow_alpha > 0.01:
            aura_r = 56.0 + 28.0 * glow_alpha
            aura = QRadialGradient(QPointF(cx, mouth_y), aura_r)
            aura.setColorAt(0.0, QColor(253, 226, 164, int(195 * glow_alpha)))
            aura.setColorAt(0.45, QColor(243, 184, 94, int(115 * glow_alpha)))
            aura.setColorAt(1.0, QColor(243, 184, 94, 0))
            p.setBrush(aura)
            p.drawEllipse(QPointF(cx, mouth_y), aura_r, aura_r)

        for burst in self._bursts:
            t = burst.progress
            ring_r = 24.0 + 68.0 * _ease_out_cubic(t)
            ring_alpha = int(215 * (1.0 - t) * (1.0 - t))
            if ring_alpha > 2:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(253, 226, 164, ring_alpha), max(1.5, 6.0 * (1.0 - t))))
                p.drawEllipse(QPointF(cx, mouth_y - 12.0), ring_r, ring_r)

        pen = QPen(
            GIFT_OUTLINE,
            outline_w,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )

        # ── Box Body (scaled around bottom center for squash & stretch) ──
        p.save()
        p.translate(cx, base_y)
        p.scale(sx, sy)

        body_rect = QRectF(-box_w / 2.0, -box_h, box_w, box_h)
        body_path = QPainterPath()
        body_path.addRoundedRect(body_rect, 8.0, 8.0)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(GIFT_BOX_BASE)
        p.drawPath(body_path)

        p.save()
        p.setClipPath(body_path)
        p.setBrush(GIFT_BOX_LIGHT)
        p.drawRect(QRectF(-box_w / 2.0, -box_h, box_w * 0.16, box_h))
        p.setBrush(GIFT_BOX_SHADE)
        p.drawRect(QRectF(box_w * 0.30, -box_h, box_w * 0.24, box_h))
        p.drawRect(QRectF(-box_w / 2.0, -box_h * 0.18, box_w, box_h * 0.22))
        p.drawRect(QRectF(-box_w / 2.0, -box_h, box_w, box_h * 0.22))

        # Horizontal cross-wrap ribbon
        hrib_h = 16.0
        hrib_y = -box_h * 0.44 - hrib_h / 2.0
        p.setBrush(GIFT_RIBBON_BASE)
        p.drawRect(QRectF(-box_w / 2.0, hrib_y, box_w, hrib_h))
        p.setBrush(GIFT_RIBBON_LIGHT)
        p.drawRect(QRectF(-box_w / 2.0, hrib_y, box_w, hrib_h * 0.30))
        p.setBrush(GIFT_RIBBON_SHADE)
        p.drawRect(QRectF(-box_w / 2.0, hrib_y + hrib_h * 0.72, box_w, hrib_h * 0.30))
        p.setPen(QPen(GIFT_OUTLINE, 2.8))
        p.drawLine(QPointF(-box_w / 2.0, hrib_y), QPointF(box_w / 2.0, hrib_y))
        p.drawLine(QPointF(-box_w / 2.0, hrib_y + hrib_h), QPointF(box_w / 2.0, hrib_y + hrib_h))

        # Vertical ribbon band
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(GIFT_RIBBON_BASE)
        p.drawRect(QRectF(-rib_w / 2.0, -box_h, rib_w, box_h))
        p.setBrush(GIFT_RIBBON_LIGHT)
        p.drawRect(QRectF(-rib_w / 2.0, -box_h, rib_w * 0.30, box_h))
        p.setBrush(GIFT_RIBBON_SHADE)
        p.drawRect(QRectF(-rib_w / 2.0, -box_h, rib_w, box_h * 0.20))
        p.drawRect(QRectF(rib_w * 0.20, -box_h, rib_w * 0.30, box_h))
        p.setPen(QPen(GIFT_OUTLINE, 2.9))
        p.drawLine(QPointF(-rib_w / 2.0, -box_h), QPointF(-rib_w / 2.0, 0.0))
        p.drawLine(QPointF(rib_w / 2.0, -box_h), QPointF(rib_w / 2.0, 0.0))
        p.restore()

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(pen)
        p.drawPath(body_path)

        # Dark interior mouth peeking open whenever lid lifts
        if lid_lift > 1.5:
            p.setPen(QPen(GIFT_OUTLINE, 3.0))
            p.setBrush(BOX_INTERIOR)
            inner_h = min(13.0, lid_lift * 0.55)
            p.drawRoundedRect(
                QRectF(-box_w / 2.0 + 3.0, -box_h - inner_h * 0.35, box_w - 6.0, inner_h),
                5.0,
                5.0,
            )
        p.restore()

        # ── Separated Overhanging Lid & Bow (flies up & tilts on POP!) ───
        p.save()
        p.translate(cx, base_y - box_h * sy - lid_lift + 5.0)
        p.rotate(lid_tilt)
        p.scale(sx, sy)

        def _loop_path(side: int) -> QPainterPath:
            path = QPainterPath()
            ax = side * 4.0
            ay = -lid_h + 3.0
            path.moveTo(ax, ay)
            path.cubicTo(side * 9.0, -lid_h - 28.0, side * 44.0, -lid_h - 26.0, side * 39.0, -lid_h - 8.0)
            path.cubicTo(side * 34.0, -lid_h + 4.0, side * 14.0, -lid_h + 2.0, ax, ay)
            path.closeSubpath()
            return path

        for side in (-1, 1):
            loop = _loop_path(side)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(GIFT_RIBBON_BASE)
            p.drawPath(loop)
            p.save()
            p.setClipPath(loop)
            p.setBrush(GIFT_RIBBON_LIGHT)
            p.drawEllipse(QPointF(side * 22.0, -lid_h - 20.0), 15.0, 8.0)
            p.setBrush(GIFT_RIBBON_SHADE)
            p.drawEllipse(QPointF(side * 19.0, -lid_h + 0.0), 14.0, 7.5)
            p.restore()
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(pen)
            p.drawPath(loop)

            p.setPen(QPen(GIFT_OUTLINE, 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(side * 13.0, -lid_h - 7.0), QPointF(side * 26.0, -lid_h - 11.0))

        # Lid slab
        lid_rect = QRectF(-lid_w / 2.0, -lid_h, lid_w, lid_h)
        lid_path = QPainterPath()
        lid_path.addRoundedRect(lid_rect, 7.0, 7.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(GIFT_BOX_BASE)
        p.drawPath(lid_path)

        p.save()
        p.setClipPath(lid_path)
        p.setBrush(GIFT_BOX_LIGHT)
        p.drawRect(QRectF(-lid_w / 2.0, -lid_h, lid_w, lid_h * 0.34))
        p.setBrush(GIFT_BOX_SHADE)
        p.drawRect(QRectF(lid_w * 0.32, -lid_h, lid_w * 0.22, lid_h))
        p.drawRect(QRectF(-lid_w / 2.0, -lid_h * 0.26, lid_w, lid_h * 0.30))

        rib_lid_w = rib_w * 1.06
        p.setBrush(GIFT_RIBBON_BASE)
        p.drawRect(QRectF(-rib_lid_w / 2.0, -lid_h, rib_lid_w, lid_h))
        p.setBrush(GIFT_RIBBON_LIGHT)
        p.drawRect(QRectF(-rib_lid_w / 2.0, -lid_h, rib_lid_w * 0.32, lid_h))
        p.setBrush(GIFT_RIBBON_SHADE)
        p.drawRect(QRectF(rib_lid_w * 0.20, -lid_h, rib_lid_w * 0.32, lid_h))
        p.setPen(QPen(GIFT_OUTLINE, 2.9))
        p.drawLine(QPointF(-rib_lid_w / 2.0, -lid_h), QPointF(-rib_lid_w / 2.0, 0.0))
        p.drawLine(QPointF(rib_lid_w / 2.0, -lid_h), QPointF(rib_lid_w / 2.0, 0.0))
        p.restore()

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(pen)
        p.drawPath(lid_path)

        # Center bow knot
        knot_rect = QRectF(-10.5, -lid_h - 8.5, 21.0, 15.0)
        knot_path = QPainterPath()
        knot_path.addRoundedRect(knot_rect, 6.2, 6.2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(GIFT_RIBBON_BASE)
        p.drawPath(knot_path)
        p.save()
        p.setClipPath(knot_path)
        p.setBrush(GIFT_RIBBON_LIGHT)
        p.drawRect(QRectF(knot_rect.x(), knot_rect.y(), knot_rect.width(), 6.0))
        p.setBrush(GIFT_RIBBON_SHADE)
        p.drawRect(QRectF(knot_rect.x(), knot_rect.y() + 10.0, knot_rect.width(), 6.0))
        p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(pen)
        p.drawPath(knot_path)
        p.restore()

        # ── Flying Cookie Arc (shown when popping directly into tray mode) ──
        for burst in self._bursts:
            cimg = burst.cookie_img
            if cimg is None:
                continue
            t = burst.progress
            if t < 0.05:
                continue
            ct = (t - 0.05) / 0.95
            cookie_x = cx + 82.0 * (ct ** 0.92)
            cookie_y = (mouth_y - 16.0) - 180.0 * ct + 235.0 * (ct * ct)
            cookie_scale = 0.62 + 0.52 * _ease_out_back(min(1.0, ct * 2.6))
            if ct > 0.68:
                cookie_scale *= max(0.38, 1.0 - (ct - 0.68) * 1.8)
            cookie_alpha = 1.0 if ct < 0.76 else max(0.0, 1.0 - (ct - 0.76) / 0.24)
            cookie_rot = -24.0 + 68.0 * ct

            p.save()
            p.setOpacity(cookie_alpha)
            p.translate(cookie_x, cookie_y)
            p.rotate(cookie_rot)
            p.scale(cookie_scale, cookie_scale)
            p.drawImage(QPointF(-cimg.width() / 2.0, -cimg.height() / 2.0), cimg)
            p.restore()

        # ── Gacha Starburst FX Particles (real CookieWindow bursts out!) ──
        for burst in self._bursts:
            t = burst.progress
            for angle, dist, size, spin, color in burst.particles:
                pt_dist = dist * _ease_out_cubic(t)
                px = cx + pt_dist * math.cos(angle)
                py = (mouth_y - 12.0) + pt_dist * math.sin(angle) + 18.0 * (t * t)
                scale = (1.15 - 0.85 * t) * (1.0 if t > 0.08 else t / 0.08)
                alpha = int(255 * max(0.0, 1.0 - max(0.0, t - 0.35) / 0.65))
                if alpha <= 2:
                    continue
                fill = QColor(color.red(), color.green(), color.blue(), alpha)
                edge = QColor(GIFT_OUTLINE.red(), GIFT_OUTLINE.green(), GIFT_OUTLINE.blue(), alpha)
                star = _four_point_star(px, py, size * scale, size * 0.34 * scale, angle=spin * t * 3.0)
                p.setBrush(fill)
                p.setPen(QPen(edge, max(1.0, 1.8 * scale), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                p.drawPath(star)

        # ── Subtle Idle Gacha Twinkle ────────────────────────────────────
        if not self._bursts and not self._pressed:
            twinkle = 0.55 + 0.45 * math.sin(self._idle_phase)
            p.setPen(QPen(GIFT_OUTLINE, 1.6))
            p.setBrush(GIFT_RIBBON_LIGHT)
            s1 = _four_point_star(cx + 50.0, mouth_y - 44.0, 8.5 * twinkle, 2.8 * twinkle, angle=0.1)
            p.drawPath(s1)
            twinkle2 = 0.55 + 0.45 * math.sin(self._idle_phase + 2.2)
            p.setBrush(STAR_LAVENDER)
            s2 = _four_point_star(cx - 52.0, mouth_y - 24.0, 6.2 * twinkle2, 2.1 * twinkle2, angle=-0.2)
            p.drawPath(s2)

        # ── Ping-Pong Paddle Hit Sparkles ─────────────────────────────────
        if self._paddle_hit_active and self._paddle_sparks:
            pt = min(1.0, self._paddle_hit_elapsed_ms / PADDLE_HIT_DURATION_MS)
            spark_alpha = int(255 * max(0.0, 1.0 - pt * pt))
            if spark_alpha > 4:
                eased = _ease_out_cubic(pt)
                edge = QColor(GIFT_OUTLINE.red(), GIFT_OUTLINE.green(), GIFT_OUTLINE.blue(), spark_alpha)
                for origin_x, angle, dist, size, spin, color in self._paddle_sparks:
                    sx_pos = origin_x + dist * eased * math.cos(angle)
                    sy_pos = BOX_COLLIDER_TOP_INSET + dist * eased * math.sin(angle)
                    scale = 1.05 - 0.65 * pt
                    star = _four_point_star(
                        sx_pos,
                        sy_pos,
                        size * scale,
                        size * 0.34 * scale,
                        angle=spin * pt * 2.5,
                    )
                    p.setBrush(QColor(color.red(), color.green(), color.blue(), spark_alpha))
                    p.setPen(QPen(edge, max(1.0, 1.5 * scale), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                    p.drawPath(star)

        # ── Horizontal Ground Dust/Sparkle Puffs on Landing ──────────────
        if self._land_active and self._land_puffs:
            lt = min(1.0, self._land_elapsed_ms / LAND_DURATION_MS)
            puff_alpha = int(235 * max(0.0, 1.0 - lt * lt))
            if puff_alpha > 4:
                eased = _ease_out_cubic(lt)
                edge = QColor(GIFT_OUTLINE.red(), GIFT_OUTLINE.green(), GIFT_OUTLINE.blue(), puff_alpha)
                p.setPen(QPen(edge, 1.5))
                for idx, (dir_x, dist, radius, color) in enumerate(self._land_puffs):
                    px = cx + dir_x * (box_w * 0.36 + dist * eased)
                    py = base_y - 4.0 - (6.0 + 4.0 * (idx % 3)) * math.sin(lt * math.pi * 0.85)
                    r = radius * (1.0 - 0.35 * lt)
                    p.setBrush(QColor(color.red(), color.green(), color.blue(), puff_alpha))
                    p.drawEllipse(QPointF(px, py), r, r * 0.85)

        p.restore()

        if not self._yeeting and not self._minimizing and not self._arriving:
            self._draw_ping_pong_score(p, cx)

        # ── Hover-only Cel-Shaded Mini Buttons (▾ Keep in tray, × Yeet) ─────
        self._draw_hover_buttons(p)
