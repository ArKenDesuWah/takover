"""Borderless translucent desktop cookie widget with drag-throw velocity & crumb FX."""

from __future__ import annotations

import math
import random
import time
from collections import deque
from dataclasses import dataclass

from PySide6.QtCore import QPoint, QPointF, Qt, Signal
from PySide6.QtGui import QAction, QColor, QMouseEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QWidget

from deskwah.core.persona import MascotProfile
from deskwah.core.tray_state import TOTAL_BITES, status_label_for_bites
from deskwah.ui.app_icon import CHIP_DARK, DOUGH_BASE, DOUGH_LIGHT, OUTLINE, draw_cookie_icon

COOKIE_WINDOW_SIZE = 64
COOKIE_RENDER_SIZE = 48
DRAG_THRESHOLD_PX = 6
VELOCITY_WINDOW_SEC = 0.085
CRUMB_DURATION_MS = 240.0
ROTATION_REPAINT_THRESHOLD_DEG = 5.0


@dataclass(slots=True)
class _Crumb:
    vx: float
    vy: float
    radius: float
    color: QColor


class CookieWindow(QWidget):
    """Draggable, throwable, biteable desktop cookie resting above the Windows taskbar."""

    bitten = Signal(int)
    drag_started = Signal(int, float, float)
    drag_moved = Signal(int, float, float, float)
    drag_released = Signal(int, float, float, float, float)
    tray_requested = Signal(int)
    paku_requested = Signal(int)
    paku_all_requested = Signal()

    def __init__(
        self,
        cookie_id: int,
        seed: int,
        profile: MascotProfile,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._cookie_id = cookie_id
        self._seed = seed
        self._profile = profile
        self._bites = 0
        self._angle = 0.0
        self._rendered_angle = 0.0
        self._on_floor = False
        self._multi_cookie = False
        self._munching = False
        self._tray_drop_highlight = False

        self._pressed = False
        self._dragging = False
        self._press_global = QPoint()
        self._last_drag_x = 0.0
        self._vel_samples: deque[tuple[float, float, float]] = deque(maxlen=16)

        self._crumbs: list[_Crumb] = []
        self._crumb_elapsed_ms = 0.0

        self._pixmaps: list[QPixmap | None] = [None] * TOTAL_BITES
        self._pixmap_for_bites(0)

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFixedSize(COOKIE_WINDOW_SIZE, COOKIE_WINDOW_SIZE)
        self.setToolTip(status_label_for_bites(profile, 0))

    @property
    def cookie_id(self) -> int:
        return self._cookie_id

    @property
    def seed(self) -> int:
        return self._seed

    @property
    def bites(self) -> int:
        return self._bites

    @property
    def angle(self) -> float:
        return self._angle

    def set_multi_cookie(self, multi: bool) -> None:
        self._multi_cookie = multi

    def set_munching(self, munching: bool) -> None:
        self._munching = munching

    def set_tray_drop_highlight(self, active: bool) -> None:
        if self._tray_drop_highlight != active:
            self._tray_drop_highlight = active
            self.update()

    @property
    def is_tray_drop_highlighted(self) -> bool:
        return self._tray_drop_highlight

    @property
    def has_active_crumbs(self) -> bool:
        return bool(self._crumbs)

    def _pixmap_for_bites(self, bites: int) -> QPixmap:
        cached = self._pixmaps[bites]
        if cached is None:
            cached = QPixmap.fromImage(
                draw_cookie_icon(COOKIE_RENDER_SIZE, seed=self._seed, bites=bites)
            )
            self._pixmaps[bites] = cached
        return cached

    def set_bites(self, bites: int, *, show_crumbs: bool = True) -> None:
        previous = self._bites
        self._bites = max(0, min(TOTAL_BITES, bites))
        if self._bites < TOTAL_BITES:
            self.setToolTip(status_label_for_bites(self._profile, self._bites))
        if show_crumbs and 0 < self._bites < TOTAL_BITES and self._bites != previous:
            self._spawn_crumbs()
        self.update()

    def spawn_crumbs_preview(self, elapsed_ms: float = 110.0) -> None:
        """Spawn crumbs and advance to a mid-burst timestamp for visual previews."""
        self._spawn_crumbs()
        self._crumb_elapsed_ms = elapsed_ms
        self.update()

    def _spawn_crumbs(self) -> None:
        rng = random.Random(self._seed + self._bites * 97)
        palette = (DOUGH_BASE, DOUGH_LIGHT, CHIP_DARK, DOUGH_BASE, DOUGH_LIGHT)
        self._crumbs = [
            _Crumb(
                vx=rng.uniform(-110.0, 110.0),
                vy=rng.uniform(-155.0, -55.0),
                radius=rng.uniform(2.2, 3.8),
                color=palette[i % len(palette)],
            )
            for i in range(5)
        ]
        self._crumb_elapsed_ms = 0.0

    def advance_crumbs(self, dt_ms: float) -> bool:
        """Advance active bite crumbs using the host's shared timer.

        Returns True while crumbs remain active.
        """
        if not self._crumbs:
            return False
        self._crumb_elapsed_ms += dt_ms
        if self._crumb_elapsed_ms >= CRUMB_DURATION_MS:
            self._crumbs.clear()
        self.update()
        return bool(self._crumbs)

    def sync_pose_deferred(
        self,
        x: float,
        y: float,
        angle: float,
        *,
        on_floor: bool,
    ) -> tuple[int, int] | None:
        """Update rotation/floor state & schedule repaint; return `(x, y)` if window must move."""
        half = COOKIE_WINDOW_SIZE // 2
        target_x = round(x) - half
        target_y = round(y) - half

        needs_repaint = (
            abs(angle - self._rendered_angle) >= ROTATION_REPAINT_THRESHOLD_DEG
            or on_floor != self._on_floor
        )
        self._angle = angle
        self._on_floor = on_floor
        if needs_repaint:
            self._rendered_angle = angle
            self.update()

        if self.x() != target_x or self.y() != target_y:
            return (target_x, target_y)
        return None

    def sync_pose(self, x: float, y: float, angle: float, *, on_floor: bool) -> None:
        """Move widget center to `(x, y)` and repaint only when rotation/floor changes."""
        target = self.sync_pose_deferred(x, y, angle, on_floor=on_floor)
        if target is not None:
            self.move(target[0], target[1])

    def _record_sample(self, gx: float, gy: float) -> None:
        now = time.monotonic()
        self._vel_samples.append((now, gx, gy))
        cutoff = now - VELOCITY_WINDOW_SEC
        while len(self._vel_samples) > 2 and self._vel_samples[0][0] < cutoff:
            self._vel_samples.popleft()

    def current_drag_velocity(self) -> tuple[float, float]:
        """Return smoothed current drag velocity `(vx, vy)` for swatting other cookies."""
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

    def _compute_release_velocity(self, gx: float, gy: float) -> tuple[float, float]:
        self._record_sample(gx, gy)
        if len(self._vel_samples) < 2:
            return 0.0, 0.0
        t0, x0, y0 = self._vel_samples[0]
        t1, x1, y1 = self._vel_samples[-1]
        dt = t1 - t0
        if dt < 1e-4:
            return 0.0, 0.0
        return (x1 - x0) / dt, (y1 - y0) / dt

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            gpos = event.globalPosition()
            self._pressed = True
            self._dragging = False
            self._press_global = gpos.toPoint()
            self._last_drag_x = gpos.x()
            self._vel_samples.clear()
            self._record_sample(gpos.x(), gpos.y())
            event.accept()
            return
        super().mousePressEvent(event)

    def _cancel_drag_if_active(self) -> None:
        if not self._dragging:
            self._pressed = False
            return
        self._pressed = False
        self._dragging = False
        cx = float(self.x() + COOKIE_WINDOW_SIZE // 2)
        cy = float(self.y() + COOKIE_WINDOW_SIZE // 2)
        # Emit safe release coords above the tray drop zone so accidental focus loss never tucks the cookie
        self.drag_released.emit(self._cookie_id, 0.0, 0.0, cx, float(self.y()))

    def focusOutEvent(self, event) -> None:  # noqa: N802
        super().focusOutEvent(event)
        self._cancel_drag_if_active()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._dragging and not (event.buttons() & Qt.MouseButton.LeftButton):
            self._cancel_drag_if_active()
            event.accept()
            return
        if self._pressed and (event.buttons() & Qt.MouseButton.LeftButton):
            gpos = event.globalPosition()
            delta = gpos.toPoint() - self._press_global
            if not self._dragging and delta.manhattanLength() >= DRAG_THRESHOLD_PX:
                self._dragging = True
                self.drag_started.emit(self._cookie_id, gpos.x(), gpos.y())
            if self._dragging:
                dx = gpos.x() - self._last_drag_x
                self._last_drag_x = gpos.x()
                self._record_sample(gpos.x(), gpos.y())
                self.drag_moved.emit(self._cookie_id, gpos.x(), gpos.y(), dx)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            was_pressed = self._pressed
            was_dragging = self._dragging
            self._pressed = False
            self._dragging = False
            if was_dragging:
                gpos = event.globalPosition()
                vx, vy = self._compute_release_velocity(gpos.x(), gpos.y())
                self.drag_released.emit(self._cookie_id, vx, vy, gpos.x(), gpos.y())
            elif was_pressed:
                self.bitten.emit(self._cookie_id)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = QMenu(self)
        status_action = QAction(status_label_for_bites(self._profile, self._bites), menu)
        status_action.setEnabled(False)
        menu.addAction(status_action)
        menu.addSeparator()

        tray_action = QAction(self._profile.put_cookie_in_tray_label, menu)
        tray_action.setEnabled(not self._munching)
        tray_action.triggered.connect(lambda: self.tray_requested.emit(self._cookie_id))
        menu.addAction(tray_action)

        paku_action = QAction(self._profile.exit_label, menu)
        paku_action.setEnabled(not self._munching)
        paku_action.triggered.connect(lambda: self.paku_requested.emit(self._cookie_id))
        menu.addAction(paku_action)

        if self._multi_cookie:
            paku_all_action = QAction(self._profile.exit_all_label, menu)
            paku_all_action.setEnabled(not self._munching)
            paku_all_action.triggered.connect(self.paku_all_requested.emit)
            menu.addAction(paku_all_action)

        menu.exec(event.globalPos())

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.render_cookie(p)
        p.end()

    def render_cookie(self, p: QPainter) -> None:
        """Draw the cookie sprite, contact shadow, and active bite crumbs."""
        cx = COOKIE_WINDOW_SIZE / 2.0
        cy = COOKIE_WINDOW_SIZE / 2.0

        # Subtle grounded contact shadow right along the taskbar ledge
        if self._on_floor and self._bites < TOTAL_BITES:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(18, 12, 26, 78))
            shadow_w = 18.0 if self._bites <= 1 else (14.0 if self._bites == 2 else 9.0)
            p.drawEllipse(QPointF(cx, cy + 21.0), shadow_w, 3.6)

        if self._tray_drop_highlight and self._bites < TOTAL_BITES:
            p.setPen(QPen(QColor("#f3b85e"), 2.2))
            p.setBrush(QColor(253, 226, 164, 165))
            p.drawEllipse(QPointF(cx, cy), 25.0, 25.0)

        if 0 <= self._bites < TOTAL_BITES:
            pm = self._pixmap_for_bites(self._bites)
            scale = 0.78 if self._tray_drop_highlight else 1.0
            p.save()
            p.translate(cx, cy)
            p.rotate(self._angle)
            p.scale(scale, scale)
            p.drawPixmap(QPointF(-pm.width() / 2.0, -pm.height() / 2.0), pm)
            p.restore()

        if self._crumbs:
            t = min(1.0, self._crumb_elapsed_ms / CRUMB_DURATION_MS)
            sec = self._crumb_elapsed_ms / 1000.0
            alpha = int(255 * max(0.0, 1.0 - t * t))
            if alpha > 4:
                edge = QColor(OUTLINE.red(), OUTLINE.green(), OUTLINE.blue(), alpha)
                p.setPen(edge)
                for crumb in self._crumbs:
                    px = cx + crumb.vx * sec
                    py = cy - 6.0 + crumb.vy * sec + 420.0 * sec * sec
                    fill = QColor(
                        crumb.color.red(),
                        crumb.color.green(),
                        crumb.color.blue(),
                        alpha,
                    )
                    p.setBrush(fill)
                    r = crumb.radius * (1.0 - 0.25 * t)
                    p.drawEllipse(QPointF(px, py), r, r)

    def close(self) -> bool:
        self._crumbs.clear()
        return super().close()
