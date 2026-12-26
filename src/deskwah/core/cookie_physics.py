"""Pure-Python 2D physics simulation for desktop cookies resting on the taskbar ledge.

Zero Qt, Win32, or ctypes imports so core physics remain fast, deterministic,
and trivially testable.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass

COOKIE_RADIUS = 22.0
GRAVITY = 1950.0  # px/s^2
FLOOR_RESTITUTION = 0.50
WALL_RESTITUTION = 0.62
COOKIE_RESTITUTION = 0.65
FLOOR_FRICTION = 0.86  # per 60Hz tick damping
AIR_DRAG = 0.18
MAX_THROW_SPEED = 2400.0  # px/s
SLEEP_SPEED_THRESHOLD = 14.0  # px/s
SLEEP_OMEGA_THRESHOLD = 12.0  # deg/s
MAX_SUBSTEP_DT = 1.0 / 60.0
MAX_FRAME_DT = 0.05
MIN_BOUNCE_VY = 85.0
WAKE_SPEED_SQ = MIN_BOUNCE_VY * MIN_BOUNCE_VY
SUPPORT_MARGIN = 0.75
MAX_OMEGA = 720.0
COLLISION_ITERATIONS = 4
STACK_SLEEP_TICKS = 18
DRAG_PUSH_SPEED = 80.0
DRAG_PUSH_MAX_SPEED = 240.0
DRAG_HIT_MAX_SPEED = 1400.0
SPAWN_BOX_GRACE_SEC = 0.14
BOX_PUSH_MAX_SPEED = 600.0
PADDLE_RESTITUTION = 0.88
PADDLE_SIDE_RESTITUTION = 0.85
PADDLE_MIN_BOUNCE_VY = 460.0
PADDLE_TRIGGER_REL_VY = 100.0
PADDLE_STEER_SPEED = 340.0
PADDLE_CENTER_NUDGE_SPEED = 95.0
PADDLE_PUSH_MAX_SPEED = 1100.0
PADDLE_HIT_COOLDOWN_SEC = 0.12
TRAY_DROP_ZONE_WIDTH = 360.0
TRAY_DROP_ZONE_MARGIN_Y = 12.0
TRAY_ICON_LEFT_PADDING = 24.0
TRAY_ICON_MAX_SIZE = 128.0
_FLOOR_EPS = 0.5
_REFERENCE_TICK_HZ = 60.0


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def compute_tray_drop_zone_left(
    bounds: ScreenBounds,
    icon_rects: Sequence[tuple[float, float, float, float]] = (),
) -> float:
    """Compute the leftmost X of the bottom-right tray drop zone.

    Uses live taskbar icon rectangles so pinned cookies extending leftward
    widen the drop zone automatically without being fooled by icons hidden
    inside the Windows overflow chevron or on another monitor.
    """
    best_left = max(bounds.left, bounds.right - TRAY_DROP_ZONE_WIDTH)

    for rx, ry, rw, rh in icon_rects:
        if rw <= 0.0 or rh <= 0.0 or rw > TRAY_ICON_MAX_SIZE or rh > TRAY_ICON_MAX_SIZE:
            continue
        if rx < bounds.left or (rx + rw) > bounds.right + 16.0:
            continue
        if ry < bounds.bottom - 4.0 or ry > bounds.bottom + 140.0:
            continue
        candidate = max(bounds.left, rx - TRAY_ICON_LEFT_PADDING)
        best_left = min(best_left, candidate)

    return max(bounds.left, best_left)


def is_in_tray_drop_zone(
    bounds: ScreenBounds,
    gx: float,
    gy: float,
    *,
    tray_left: float | None = None,
) -> bool:
    """Return True when global cursor `(gx, gy)` is inside the bottom-right tray zone."""
    min_x = (
        max(bounds.left, bounds.right - TRAY_DROP_ZONE_WIDTH)
        if tray_left is None
        else max(bounds.left, tray_left)
    )
    return gy >= (bounds.bottom - TRAY_DROP_ZONE_MARGIN_Y) and gx >= min_x


def find_screen_for_point(
    screens: Sequence[ScreenBounds],
    x: float,
    y: float,
    fallback: ScreenBounds,
) -> ScreenBounds:
    """Return the screen containing `(x, y)`, or the nearest screen by clamped distance."""
    if not screens:
        return fallback
    for s in screens:
        if s.left <= x <= s.right and s.top <= y <= s.bottom:
            return s
    best = screens[0]
    best_dist_sq = float("inf")
    for s in screens:
        cx = _clamp(x, s.left, s.right)
        cy = _clamp(y, s.top, s.bottom)
        d_sq = (x - cx) ** 2 + (y - cy) ** 2
        if d_sq < best_dist_sq:
            best_dist_sq = d_sq
            best = s
    return best


def has_adjacent_screen_left(
    screens: Sequence[ScreenBounds],
    current: ScreenBounds,
    y: float,
) -> bool:
    """Return True if another monitor borders the left edge of `current` at height `y`."""
    return any(
        s is not current
        and abs(s.right - current.left) <= 8.0
        and (s.top - 40.0) <= y <= (s.bottom + 40.0)
        for s in screens
    )


def has_adjacent_screen_right(
    screens: Sequence[ScreenBounds],
    current: ScreenBounds,
    y: float,
) -> bool:
    """Return True if another monitor borders the right edge of `current` at height `y`."""
    return any(
        s is not current
        and abs(s.left - current.right) <= 8.0
        and (s.top - 40.0) <= y <= (s.bottom + 40.0)
        for s in screens
    )


@dataclass(frozen=True, slots=True)
class ScreenBounds:
    """Global virtual bounds cookies bounce within (bottom == taskbar top edge)."""

    left: float
    top: float
    right: float
    bottom: float

    def clamp_x(self, x: float, radius: float) -> float:
        lo = self.left + radius
        hi = self.right - radius
        if hi < lo:
            return (self.left + self.right) * 0.5
        return _clamp(x, lo, hi)

    def clamp_y(self, y: float, radius: float) -> float:
        lo = self.top + radius
        hi = self.bottom - radius
        if hi < lo:
            return (self.top + self.bottom) * 0.5
        return _clamp(y, lo, hi)


@dataclass(frozen=True, slots=True)
class BoxCollider:
    """Heavy axis-aligned gift-box obstacle that cookies bounce off and sit on."""

    left: float
    top: float
    right: float
    bottom: float
    vx: float = 0.0
    vy: float = 0.0
    dragging: bool = False


@dataclass(slots=True)
class CookieBody:
    """Dynamic circular rigid body representing one desktop cookie."""

    cookie_id: int
    seed: int
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0
    angle: float = 0.0  # degrees
    omega: float = 0.0  # deg/s
    radius: float = COOKIE_RADIUS
    bites: int = 0
    dragging: bool = False
    sleeping: bool = False
    rest_ticks: int = 0
    screen: ScreenBounds | None = None
    box_grace_sec: float = 0.0
    juggled: bool = False
    paddle_hit_cooldown: float = 0.0

    def is_on_floor(self, bounds: ScreenBounds) -> bool:
        return abs(self.y - (bounds.bottom - self.radius)) <= 2.5


def _sweep_point_against_rounded_aabb(
    px: float,
    py: float,
    rx: float,
    ry: float,
    left: float,
    top: float,
    right: float,
    bottom: float,
    r: float,
) -> tuple[float, float, float] | None:
    """Return earliest `(t, nx, ny)` for point `(px, py)` moving by `(rx, ry)` over `t in [0, 1]`
    against the exact rounded Minkowski sum `[left, right] x [top, bottom] (+) Disk(r)`.
    """
    cx = _clamp(px, left, right)
    cy = _clamp(py, top, bottom)
    ox = px - cx
    oy = py - cy
    d2 = ox * ox + oy * oy
    if d2 <= r * r:
        if d2 > 1e-8:
            d = math.sqrt(d2)
            nx, ny = ox / d, oy / d
        else:
            d_left = abs(px - left)
            d_right = abs(right - px)
            d_top = abs(py - top)
            d_bottom = abs(bottom - py)
            nearest = min(d_left, d_right, d_top, d_bottom)
            if nearest == d_top:
                nx, ny = 0.0, -1.0
            elif nearest == d_left:
                nx, ny = -1.0, 0.0
            elif nearest == d_right:
                nx, ny = 1.0, 0.0
            else:
                nx, ny = 0.0, 1.0
        # Only collide at t=0 when the box is actually moving INTO this face
        if (-rx) * nx + (-ry) * ny > 0.5:
            return (0.0, nx, ny)
        return None

    best: tuple[float, float, float] | None = None

    def _consider(t: float, nx: float, ny: float) -> None:
        nonlocal best
        if 0.0 <= t <= 1.0 and (best is None or t < best[0]):
            best = (t, nx, ny)

    # 4 flat face slabs (exact spans, no inflated sharp corners)
    if rx > 1e-8:
        t = (left - r - px) / rx
        if 0.0 <= t <= 1.0 and top <= (py + ry * t) <= bottom:
            _consider(t, -1.0, 0.0)
    elif rx < -1e-8:
        t = (right + r - px) / rx
        if 0.0 <= t <= 1.0 and top <= (py + ry * t) <= bottom:
            _consider(t, 1.0, 0.0)

    if ry > 1e-8:
        t = (top - r - py) / ry
        if 0.0 <= t <= 1.0 and left <= (px + rx * t) <= right:
            _consider(t, 0.0, -1.0)
    elif ry < -1e-8:
        t = (bottom + r - py) / ry
        if 0.0 <= t <= 1.0 and left <= (px + rx * t) <= right:
            _consider(t, 0.0, 1.0)

    # 4 rounded corner circles of radius r
    a = rx * rx + ry * ry
    if a > 1e-8:
        r2 = r * r
        for kx, ky in ((left, top), (right, top), (left, bottom), (right, bottom)):
            mx = px - kx
            my = py - ky
            b = mx * rx + my * ry
            if b >= 0.0:
                continue
            c = mx * mx + my * my - r2
            disc = b * b - a * c
            if disc < 0.0:
                continue
            t = (-b - math.sqrt(disc)) / a
            if 0.0 <= t <= 1.0:
                hx = px + rx * t - kx
                hy = py + ry * t - ky
                hd = math.hypot(hx, hy)
                if hd > 1e-6:
                    _consider(t, hx / hd, hy / hd)

    return best


class CookiePhysicsWorld:
    """2D physics world managing unlimited bouncing, rolling, throwable cookies."""

    def __init__(
        self,
        bounds: ScreenBounds,
        *,
        screens: Sequence[ScreenBounds] = (),
    ) -> None:
        self._bounds = bounds
        self._screens: tuple[ScreenBounds, ...] = tuple(screens) if screens else (bounds,)
        self._bodies: dict[int, CookieBody] = {}
        self._box_collider: BoxCollider | None = None
        self._paddle_hits: list[tuple[float, float]] = []
        self._juggle_dropped = False
        self._next_id = 1
        self._rng = random.Random()

    def consume_paddle_hits(self) -> list[tuple[float, float]]:
        """Drain `(global_x, strength)` ping-pong paddle hits recorded since last call."""
        if not self._paddle_hits:
            return []
        hits = self._paddle_hits.copy()
        self._paddle_hits.clear()
        return hits

    def _mark_juggle_dropped(self) -> None:
        self._juggle_dropped = True
        for b in self._bodies.values():
            b.juggled = False

    def consume_juggle_dropped(self) -> bool:
        """Return True once if any juggled cookie hit the taskbar floor."""
        if not self._juggle_dropped:
            return False
        self._juggle_dropped = False
        return True

    @property
    def box_collider(self) -> BoxCollider | None:
        return self._box_collider

    def _wake_near_boxes(
        self,
        prev: BoxCollider | None,
        current: BoxCollider | None,
    ) -> None:
        """Wake sleeping cookies near the old or new box collider and propagate through touching stacks."""
        boxes = [b for b in (prev, current) if b is not None]
        if not boxes:
            return
        sleeping = [b for b in self._bodies.values() if b.sleeping and not b.dragging]
        if not sleeping:
            return

        queue: list[CookieBody] = []
        remaining: list[CookieBody] = []
        for body in sleeping:
            pad = body.radius + 14.0
            near = any(
                (box.left - pad) <= body.x <= (box.right + pad)
                and (box.top - pad) <= body.y <= (box.bottom + pad)
                for box in boxes
            )
            if near:
                body.sleeping = False
                body.rest_ticks = 0
                queue.append(body)
            else:
                remaining.append(body)

        idx = 0
        while idx < len(queue) and remaining:
            src = queue[idx]
            idx += 1
            still_asleep: list[CookieBody] = []
            for cand in remaining:
                dx = cand.x - src.x
                dy = cand.y - src.y
                reach = src.radius + cand.radius + 4.0
                if (dx * dx + dy * dy) <= reach * reach:
                    cand.sleeping = False
                    cand.rest_ticks = 0
                    queue.append(cand)
                else:
                    still_asleep.append(cand)
            remaining = still_asleep

    def _apply_paddle_top_bounce(
        self,
        body: CookieBody,
        box: BoxCollider,
        bvx: float,
        bvy: float,
    ) -> None:
        """Apply bouncy Breakout-style ping-pong paddle rebound & score binding."""
        box_mid_x = (box.left + box.right) * 0.5
        box_half_w = max(1.0, (box.right - box.left) * 0.5)
        rvy = body.vy - bvy
        bounce_vy = bvy - max(0.0, rvy) * PADDLE_RESTITUTION
        min_juggle_vy = -PADDLE_MIN_BOUNCE_VY + min(0.0, bvy * 0.55)
        body.vy = min(bounce_vy, min_juggle_vy)
        offset = _clamp((body.x - box_mid_x) / box_half_w, -1.0, 1.0)
        breakout_vx = offset * PADDLE_STEER_SPEED
        if abs(offset) < 0.08 and abs(body.vx) < 60.0 and abs(bvx) < 40.0:
            nudge_dir = (
                -1.0
                if (offset < 0.0 or (offset == 0.0 and self._rng.random() < 0.5))
                else 1.0
            )
            breakout_vx = nudge_dir * PADDLE_CENTER_NUDGE_SPEED
        body.vx = body.vx * 0.65 + bvx * 0.45 + breakout_vx
        speed = math.hypot(body.vx, body.vy)
        if speed > MAX_THROW_SPEED and speed > 1e-6:
            scale = MAX_THROW_SPEED / speed
            body.vx *= scale
            body.vy *= scale
        body.omega = _clamp(
            body.omega * 0.5 + (body.vx - bvx) * 0.55 + offset * 240.0,
            -MAX_OMEGA,
            MAX_OMEGA,
        )
        if body.paddle_hit_cooldown <= 0.0:
            body.juggled = True
            body.paddle_hit_cooldown = PADDLE_HIT_COOLDOWN_SEC
            strength = _clamp((max(0.0, rvy) + abs(bvy)) / 900.0, 0.35, 1.0)
            self._paddle_hits.append((body.x, strength))

    def _resolve_box_sweep(self, prev: BoxCollider, collider: BoxCollider) -> None:
        """Swept rounded-AABB collision check so fast gift-box moves never tunnel or ghost-hit."""
        dx = collider.left - prev.left
        dy = collider.top - prev.top
        move_dist = math.hypot(dx, dy)
        if move_dist <= 1.0:
            return

        max_v = PADDLE_PUSH_MAX_SPEED if collider.dragging else BOX_PUSH_MAX_SPEED
        bvx = _clamp(collider.vx, -max_v, max_v)
        bvy = _clamp(collider.vy, -max_v, max_v)
        if math.hypot(bvx, bvy) < 10.0:
            bvx = _clamp(dx / 0.016, -max_v, max_v)
            bvy = _clamp(dy / 0.016, -max_v, max_v)

        rx = -dx
        ry = -dy
        box_mid_x = (collider.left + collider.right) * 0.5

        for body in self._bodies.values():
            if body.dragging or body.box_grace_sec > 0.0:
                continue

            r = body.radius
            hit = _sweep_point_against_rounded_aabb(
                body.x,
                body.y,
                rx,
                ry,
                prev.left,
                prev.top,
                prev.right,
                prev.bottom,
                r,
            )
            if hit is None:
                continue
            _t_hit, nx, ny = hit

            bounds = self._body_screen(body)
            body.sleeping = False
            body.rest_ticks = 0

            # Bottom floor-pinch guard: eject sideways with smooth pop velocity
            if ny > 0.5 and body.y >= bounds.bottom - r - 6.0:
                squeeze = max(0.0, bvy - body.vy)
                side = -1.0 if body.x < box_mid_x else 1.0
                if side < 0.0:
                    body.x = bounds.clamp_x(min(body.x, collider.left - r), r)
                else:
                    body.x = bounds.clamp_x(max(body.x, collider.right + r), r)
                pop_mag = min(max_v, max(120.0, squeeze * 0.55))
                if side * body.vx < pop_mag:
                    body.vx = side * pop_mag
                body.omega = _clamp(
                    body.omega + math.degrees(body.vx / max(1.0, r)) * 0.35,
                    -MAX_OMEGA,
                    MAX_OMEGA,
                )
                speed = math.hypot(body.vx, body.vy)
                if speed > MAX_THROW_SPEED and speed > 1e-6:
                    scale = MAX_THROW_SPEED / speed
                    body.vx *= scale
                    body.vy *= scale
                continue

            # Resolve position against final collider face or rounded corner
            if abs(nx) > 0.9:
                if nx > 0.0:
                    body.x = bounds.clamp_x(max(body.x, collider.right + r), r)
                else:
                    body.x = bounds.clamp_x(min(body.x, collider.left - r), r)
            elif abs(ny) > 0.9:
                if ny < 0.0:
                    body.y = bounds.clamp_y(min(body.y, collider.top - r), r)
                else:
                    body.y = bounds.clamp_y(max(body.y, collider.bottom + r), r)
            else:
                cx = _clamp(body.x, collider.left, collider.right)
                cy = _clamp(body.y, collider.top, collider.bottom)
                cdx = body.x - cx
                cdy = body.y - cy
                cdist = math.hypot(cdx, cdy)
                if cdist < r:
                    pnx, pny = (cdx / cdist, cdy / cdist) if cdist > 1e-6 else (nx, ny)
                    overlap = r - cdist
                    body.x = bounds.clamp_x(body.x + pnx * overlap, r)
                    body.y = bounds.clamp_y(body.y + pny * overlap, r)

            if collider.dragging and ny < -0.5:
                self._apply_paddle_top_bounce(body, collider, bvx, bvy)
                continue

            box_vn = bvx * nx + bvy * ny
            cur_vn = body.vx * nx + body.vy * ny
            rel_vn = cur_vn - box_vn
            if rel_vn < 0.0:
                if abs(rel_vn) < MIN_BOUNCE_VY:
                    restitution = 0.0
                elif collider.dragging and abs(nx) > 0.5:
                    restitution = PADDLE_SIDE_RESTITUTION
                elif ny < -0.5:
                    restitution = FLOOR_RESTITUTION
                else:
                    restitution = WALL_RESTITUTION
                imp = -(1.0 + restitution) * rel_vn
                body.vx += nx * imp
                body.vy += ny * imp
                if abs(nx) > 0.5:
                    body.omega = _clamp(
                        body.omega + math.degrees(body.vx / max(1.0, r)) * 0.35,
                        -MAX_OMEGA,
                        MAX_OMEGA,
                    )
                speed = math.hypot(body.vx, body.vy)
                if speed > MAX_THROW_SPEED and speed > 1e-6:
                    scale = MAX_THROW_SPEED / speed
                    body.vx *= scale
                    body.vy *= scale

    def set_box_collider(self, collider: BoxCollider | None) -> None:
        """Update the solid gift-box obstacle and wake nearby cookies when it moves or hides."""
        if collider == self._box_collider:
            return
        prev = self._box_collider
        self._box_collider = collider
        moved = (
            collider is None
            or prev is None
            or abs(collider.left - prev.left) > 0.5
            or abs(collider.top - prev.top) > 0.5
            or abs(collider.right - prev.right) > 0.5
            or abs(collider.bottom - prev.bottom) > 0.5
        )
        if moved:
            if prev is not None and collider is not None:
                self._resolve_box_sweep(prev, collider)
            self._wake_near_boxes(prev, collider)

    def pop_cookies_on_box_lid(self, *, rng: random.Random | None = None) -> None:
        """Playfully bounce cookies resting on the gift-box lid when it pops open."""
        box = self._box_collider
        if box is None:
            return
        gen = self._rng if rng is None else rng
        for body in self._bodies.values():
            if body.dragging:
                continue
            on_lid_x = (box.left - body.radius * 0.5) <= body.x <= (box.right + body.radius * 0.5)
            on_lid_y = abs(body.y - (box.top - body.radius)) <= 8.0
            if on_lid_x and on_lid_y:
                body.sleeping = False
                body.rest_ticks = 0
                body.vy = min(body.vy, -260.0)
                body.vx += gen.uniform(-110.0, 110.0)
                body.omega = _clamp(
                    body.omega + gen.uniform(-240.0, 240.0),
                    -MAX_OMEGA,
                    MAX_OMEGA,
                )

    @property
    def bounds(self) -> ScreenBounds:
        return self._bounds

    @property
    def screens(self) -> tuple[ScreenBounds, ...]:
        return self._screens

    @property
    def bodies(self) -> dict[int, CookieBody]:
        return self._bodies

    def screen_for(self, x: float, y: float) -> ScreenBounds:
        return find_screen_for_point(self._screens, x, y, self._bounds)

    def _body_screen(self, body: CookieBody) -> ScreenBounds:
        if body.screen is not None and body.screen in self._screens:
            return body.screen
        return self.screen_for(body.x, body.y)

    def is_body_on_floor(self, body: CookieBody) -> bool:
        return body.is_on_floor(self._body_screen(body))

    def wake_all(self) -> None:
        """Wake all non-dragging bodies so removing/moving a support collapses stacks."""
        for body in self._bodies.values():
            if not body.dragging:
                body.sleeping = False
                body.rest_ticks = 0

    def set_screens(self, screens: Sequence[ScreenBounds]) -> None:
        """Update available monitor bounds and wake cookies outside their screen."""
        resolved = tuple(screens)
        if not resolved:
            return
        self._screens = resolved
        self._bounds = resolved[0]
        for body in self._bodies.values():
            s = self.screen_for(body.x, body.y)
            body.screen = s
            min_x = s.left + body.radius
            max_x = s.right - body.radius
            min_y = s.top + body.radius
            max_y = s.bottom - body.radius
            outside = (
                body.x < min_x - _FLOOR_EPS
                or body.x > max_x + _FLOOR_EPS
                or body.y < min_y - _FLOOR_EPS
                or body.y > max_y + _FLOOR_EPS
            )
            if outside or abs(body.y - max_y) > 2.5:
                body.sleeping = False
                body.rest_ticks = 0

    def set_bounds(self, bounds: ScreenBounds) -> None:
        """Update single-screen bounds and wake any cookie currently outside."""
        self.set_screens((bounds,))

    def spawn_from_box(
        self,
        mouth_x: float,
        mouth_y: float,
        *,
        seed: int,
        rng: random.Random | None = None,
        radius: float = COOKIE_RADIUS,
        gentle: bool = False,
    ) -> CookieBody:
        """Spawn a new cookie launched upward & outward from the Present Box mouth."""
        gen = self._rng if rng is None else rng
        cookie_id = self._next_id
        self._next_id += 1

        if gentle:
            vx = gen.uniform(-220.0, 220.0)
            vy = gen.uniform(-420.0, -240.0)
            omega = gen.uniform(-360.0, 360.0)
        else:
            if gen.random() < 0.85:
                vx = gen.uniform(-520.0, -120.0)
            else:
                vx = gen.uniform(-560.0, 220.0)
            vy = gen.uniform(-820.0, -560.0)
            omega = gen.uniform(-420.0, 420.0)

        spawn_screen = self.screen_for(mouth_x, mouth_y)
        x = spawn_screen.clamp_x(mouth_x, radius)
        launch_y = mouth_y
        if self._box_collider is not None:
            launch_y = min(launch_y, self._box_collider.top - radius - 1.0)
        y = spawn_screen.clamp_y(launch_y, radius)

        body = CookieBody(
            cookie_id=cookie_id,
            seed=seed,
            x=x,
            y=y,
            vx=vx,
            vy=vy,
            angle=gen.uniform(-25.0, 25.0),
            omega=omega,
            radius=radius,
            bites=0,
            dragging=False,
            sleeping=False,
            rest_ticks=0,
            screen=spawn_screen,
            box_grace_sec=SPAWN_BOX_GRACE_SEC,
            juggled=False,
        )
        self._bodies[cookie_id] = body
        return body

    def add_body(self, body: CookieBody) -> CookieBody:
        """Insert a pre-configured body (useful for deterministic scenarios & tests)."""
        if body.screen is None:
            body.screen = self.screen_for(body.x, body.y)
        self._bodies[body.cookie_id] = body
        if body.cookie_id >= self._next_id:
            self._next_id = body.cookie_id + 1
        return body

    def remove(self, cookie_id: int) -> None:
        if self._bodies.pop(cookie_id, None) is not None:
            self.wake_all()

    def begin_drag(self, cookie_id: int, x: float, y: float) -> None:
        body = self._bodies.get(cookie_id)
        if body is None:
            return
        body.dragging = True
        body.sleeping = False
        body.rest_ticks = 0
        body.vx = 0.0
        body.vy = 0.0
        body.omega = 0.0
        target = self.screen_for(x, y)
        body.screen = target
        body.x = target.clamp_x(x, body.radius)
        body.y = target.clamp_y(y, body.radius)
        self.wake_all()

    def move_drag(
        self,
        cookie_id: int,
        x: float,
        y: float,
        dx: float = 0.0,
        vx: float = 0.0,
        vy: float = 0.0,
    ) -> None:
        body = self._bodies.get(cookie_id)
        if body is None:
            return
        old_x, old_y = body.x, body.y
        body.dragging = True
        body.sleeping = False
        body.rest_ticks = 0
        target = self.screen_for(x, y)
        body.screen = target
        body.x = target.clamp_x(x, body.radius)
        body.y = target.clamp_y(y, body.radius)
        body.angle += _clamp(dx * 0.35, -18.0, 18.0)
        speed = math.hypot(vx, vy)
        if speed > DRAG_HIT_MAX_SPEED and speed > 1e-6:
            scale = DRAG_HIT_MAX_SPEED / speed
            vx *= scale
            vy *= scale
        body.vx = vx
        body.vy = vy
        self._resolve_drag_sweep(body, old_x, old_y)

    def _resolve_drag_sweep(self, body: CookieBody, old_x: float, old_y: float) -> None:
        """Swept circle-vs-segment collision check so fast drags cannot tunnel past cookies."""
        seg_x = body.x - old_x
        seg_y = body.y - old_y
        seg_len_sq = seg_x * seg_x + seg_y * seg_y
        if seg_len_sq <= 1e-8 and math.hypot(body.vx, body.vy) <= 1e-4:
            return

        for other in self._bodies.values():
            if other is body or other.dragging:
                continue
            min_dist = body.radius + other.radius
            ox = old_x - other.x
            oy = old_y - other.y
            c = ox * ox + oy * oy - min_dist * min_dist

            t_hit: float | None = None
            if c <= 0.0:
                t_hit = 0.0
            elif seg_len_sq > 1e-8:
                b = 2.0 * (ox * seg_x + oy * seg_y)
                if b < 0.0:
                    disc = b * b - 4.0 * seg_len_sq * c
                    if disc >= 0.0:
                        t_cand = (-b - math.sqrt(disc)) / (2.0 * seg_len_sq)
                        if 0.0 <= t_cand <= 1.0:
                            t_hit = t_cand
            if t_hit is None:
                continue

            hit_x = old_x + seg_x * t_hit
            hit_y = old_y + seg_y * t_hit
            dx = other.x - hit_x
            dy = other.y - hit_y
            dist = math.hypot(dx, dy)
            if dist < 1e-4:
                if seg_len_sq > 1e-8:
                    seg_len = math.sqrt(seg_len_sq)
                    nx, ny = seg_x / seg_len, seg_y / seg_len
                else:
                    sign = 1.0 if ((body.cookie_id + other.cookie_id) % 2 == 0) else -1.0
                    nx, ny = sign, -0.05
                    norm_len = math.hypot(nx, ny)
                    nx /= norm_len
                    ny /= norm_len
            else:
                nx = dx / dist
                ny = dy / dist

            other.sleeping = False
            other.rest_ticks = 0

            # Push out if still overlapping the dragged cookie at its end position
            fdx = other.x - body.x
            fdy = other.y - body.y
            fdist = math.hypot(fdx, fdy)
            if fdist < min_dist:
                if fdist < 1e-4:
                    pnx, pny = nx, ny
                else:
                    pnx, pny = fdx / fdist, fdy / fdist
                overlap = min_dist - fdist
                ob = self._body_screen(other)
                other.x = ob.clamp_x(other.x + pnx * overlap, other.radius)
                other.y = ob.clamp_y(other.y + pny * overlap, other.radius)

            drag_vn = body.vx * nx + body.vy * ny
            if drag_vn > 0.0:
                target_vn = min(DRAG_HIT_MAX_SPEED, max(DRAG_PUSH_SPEED, drag_vn * 1.05))
                cur_vn = other.vx * nx + other.vy * ny
                if target_vn > cur_vn:
                    dv = target_vn - cur_vn
                    other.vx += nx * dv
                    other.vy += ny * dv
                tx, ty = -ny, nx
                drag_vt = body.vx * tx + body.vy * ty
                other.vx += tx * (drag_vt * 0.22)
                other.vy += ty * (drag_vt * 0.22)
                speed = math.hypot(other.vx, other.vy)
                if speed > MAX_THROW_SPEED and speed > 1e-6:
                    scale = MAX_THROW_SPEED / speed
                    other.vx *= scale
                    other.vy *= scale
                other.omega = _clamp(
                    other.omega + _clamp(drag_vt * 0.12 + nx * drag_vn * 0.35, -360.0, 360.0),
                    -MAX_OMEGA,
                    MAX_OMEGA,
                )

    def end_drag(self, cookie_id: int, vx: float, vy: float) -> None:
        body = self._bodies.get(cookie_id)
        if body is None:
            return
        speed = math.hypot(vx, vy)
        if speed > MAX_THROW_SPEED and speed > 1e-6:
            scale = MAX_THROW_SPEED / speed
            vx *= scale
            vy *= scale
        body.dragging = False
        body.sleeping = False
        body.rest_ticks = 0
        body.vx = vx
        body.vy = vy
        body.omega = _clamp(vx * 0.45, -MAX_OMEGA, MAX_OMEGA)

    def apply_bite_hop(self, cookie_id: int, *, rng: random.Random | None = None) -> None:
        body = self._bodies.get(cookie_id)
        if body is None:
            return
        gen = self._rng if rng is None else rng
        body.sleeping = False
        body.rest_ticks = 0
        body.vy = min(body.vy, -240.0)
        body.vx += gen.uniform(-90.0, 90.0)
        body.omega = _clamp(body.omega + gen.uniform(-240.0, 240.0), -MAX_OMEGA, MAX_OMEGA)
        self.wake_all()

    def has_active_bodies(self) -> bool:
        return any((not b.sleeping) or b.dragging for b in self._bodies.values())

    def step(self, dt: float) -> bool:
        """Advance the physics simulation by `dt` seconds.

        Returns True while at least one body remains active or dragged.
        """
        if dt <= 0.0:
            return self.has_active_bodies()

        remaining = min(dt, MAX_FRAME_DT)
        while remaining > 1e-6:
            sub_dt = min(remaining, MAX_SUBSTEP_DT)
            self._substep(sub_dt)
            remaining -= sub_dt
        return self.has_active_bodies()

    def _substep(self, dt: float) -> None:
        prev_pos: dict[int, tuple[float, float]] = {
            b.cookie_id: (b.x, b.y)
            for b in self._bodies.values()
            if not b.dragging and not b.sleeping
        }
        air_factor = math.exp(-AIR_DRAG * dt)
        for body in self._bodies.values():
            if body.dragging:
                body.vx *= 0.75
                body.vy *= 0.75
                continue
            if body.sleeping:
                continue
            if body.box_grace_sec > 0.0:
                body.box_grace_sec = max(0.0, body.box_grace_sec - dt)
            if body.paddle_hit_cooldown > 0.0:
                body.paddle_hit_cooldown = max(0.0, body.paddle_hit_cooldown - dt)
            body.vy += GRAVITY * dt
            body.vx *= air_factor
            body.vy *= air_factor
            body.x += body.vx * dt
            body.y += body.vy * dt
            body.angle += body.omega * dt

        supported_ids: set[int] = set()
        floor_ids: set[int] = {
            b.cookie_id
            for b in self._bodies.values()
            if b.y >= self._body_screen(b).bottom - b.radius - _FLOOR_EPS
        }
        for iteration in range(COLLISION_ITERATIONS):
            apply_impulse = iteration == 0
            self._resolve_cookie_collisions(
                supported_ids,
                floor_ids,
                apply_impulse=apply_impulse,
            )
            self._resolve_box_collisions(
                dt,
                supported_ids,
                floor_ids,
                apply_impulse=apply_impulse,
            )
            self._resolve_bounds(dt, supported_ids, floor_ids, apply_impulse=apply_impulse)

        omega_damp = math.pow(FLOOR_FRICTION, dt * _REFERENCE_TICK_HZ * 0.5)
        saddle_damp = math.pow(FLOOR_FRICTION, dt * _REFERENCE_TICK_HZ)
        # Clean XPBD-style post-relaxation velocity sync & sleep logic
        for body in self._bodies.values():
            if body.dragging or body.sleeping:
                continue
            is_supported = body.cookie_id in supported_ids
            if not is_supported:
                body.rest_ticks = 0
                continue

            if body.cookie_id in prev_pos:
                px, py = prev_pos[body.cookie_id]
                eff_vx = (body.x - px) / dt
                eff_vy = (body.y - py) / dt
                eff_speed = math.hypot(eff_vx, eff_vy)
            else:
                eff_vx = body.vx
                eff_vy = body.vy
                eff_speed = math.hypot(eff_vx, eff_vy)

            if body.cookie_id not in floor_ids:
                body.omega *= omega_damp
                if abs(body.vy) < MIN_BOUNCE_VY:
                    body.vx = eff_vx * saddle_damp
                    body.vy = 0.0 if abs(eff_vy) < SLEEP_SPEED_THRESHOLD else min(body.vy, max(0.0, eff_vy))

            is_slow = (
                eff_speed < SLEEP_SPEED_THRESHOLD
                and abs(body.vx) < SLEEP_SPEED_THRESHOLD
                and abs(body.vy) < SLEEP_SPEED_THRESHOLD
                and abs(body.omega) < SLEEP_OMEGA_THRESHOLD
            )
            if is_slow:
                body.rest_ticks += 1
                if body.rest_ticks >= STACK_SLEEP_TICKS:
                    body.vx = 0.0
                    body.vy = 0.0
                    body.omega = 0.0
                    body.sleeping = True
                    if body.juggled:
                        self._mark_juggle_dropped()
            else:
                body.rest_ticks = 0

    def _resolve_cookie_collisions(
        self,
        supported_ids: set[int],
        floor_ids: set[int],
        *,
        apply_impulse: bool,
    ) -> None:
        body_list = list(self._bodies.values())
        count = len(body_list)
        if count < 2:
            return

        for i in range(count):
            a = body_list[i]
            for j in range(i + 1, count):
                b = body_list[j]
                if a.sleeping and b.sleeping:
                    continue
                if a.dragging and b.dragging:
                    continue

                dx = b.x - a.x
                dy = b.y - a.y
                min_dist = a.radius + b.radius
                dist_sq = dx * dx + dy * dy
                support_dist = min_dist + SUPPORT_MARGIN
                if dist_sq >= support_dist * support_dist:
                    continue
                if dist_sq >= min_dist * min_dist:
                    dist = math.sqrt(dist_sq)
                    ny = dy / dist
                    if ny > 0.35:
                        supported_ids.add(a.cookie_id)
                    elif ny < -0.35:
                        supported_ids.add(b.cookie_id)
                    continue

                dist = math.sqrt(dist_sq)
                if dist < 1e-4:
                    sign = 1.0 if ((a.cookie_id + b.cookie_id) % 2 == 0) else -1.0
                    nx, ny = sign, -0.05
                    norm_len = math.hypot(nx, ny)
                    nx /= norm_len
                    ny /= norm_len
                    overlap = min_dist
                else:
                    nx = dx / dist
                    ny = dy / dist
                    overlap = min_dist - dist

                # Track vertical support (center-to-center normal tilted upward/downward)
                if ny > 0.35:
                    supported_ids.add(a.cookie_id)
                elif ny < -0.35:
                    supported_ids.add(b.cookie_id)

                if a.dragging:
                    b.sleeping = False
                    b.rest_ticks = 0
                    b.x += nx * overlap
                    b.y += ny * overlap
                    if apply_impulse:
                        vn = b.vx * nx + b.vy * ny
                        drag_vn = a.vx * nx + a.vy * ny
                        if drag_vn > DRAG_PUSH_SPEED:
                            target = min(DRAG_HIT_MAX_SPEED, drag_vn * 1.05)
                            if vn < target:
                                dv = target - vn
                                b.vx += nx * dv
                                b.vy += ny * dv
                                b.omega = _clamp(
                                    b.omega + math.degrees((nx * dv) / max(1.0, b.radius)) * 0.35,
                                    -MAX_OMEGA,
                                    MAX_OMEGA,
                                )
                        elif vn < DRAG_PUSH_SPEED:
                            target = min(DRAG_PUSH_MAX_SPEED, max(DRAG_PUSH_SPEED, vn + 60.0))
                            dv = target - vn
                            b.vx += nx * dv
                            b.vy += ny * dv
                    continue
                if b.dragging:
                    a.sleeping = False
                    a.rest_ticks = 0
                    a.x -= nx * overlap
                    a.y -= ny * overlap
                    if apply_impulse:
                        vn = -(a.vx * nx + a.vy * ny)
                        drag_vn = -(b.vx * nx + b.vy * ny)
                        if drag_vn > DRAG_PUSH_SPEED:
                            target = min(DRAG_HIT_MAX_SPEED, drag_vn * 1.05)
                            if vn < target:
                                dv = target - vn
                                a.vx -= nx * dv
                                a.vy -= ny * dv
                                a.omega = _clamp(
                                    a.omega - math.degrees((nx * dv) / max(1.0, a.radius)) * 0.35,
                                    -MAX_OMEGA,
                                    MAX_OMEGA,
                                )
                        elif vn < DRAG_PUSH_SPEED:
                            target = min(DRAG_PUSH_MAX_SPEED, max(DRAG_PUSH_SPEED, vn + 60.0))
                            dv = target - vn
                            a.vx -= nx * dv
                            a.vy -= ny * dv
                    continue

                # Option A: landing on a sleeping/floor non-juggled cookie counts as a drop
                if a.juggled and not b.juggled and (b.sleeping or b.cookie_id in floor_ids):
                    self._mark_juggle_dropped()
                elif b.juggled and not a.juggled and (a.sleeping or a.cookie_id in floor_ids):
                    self._mark_juggle_dropped()

                # Wake sleeping partner on energetic hits, meaningful overlap, or gentle horizontal taps
                rvx = b.vx - a.vx
                rvy = b.vy - a.vy
                vn = rvx * nx + rvy * ny
                rel_speed_sq = rvx * rvx + rvy * rvy
                if rel_speed_sq > WAKE_SPEED_SQ or overlap > 2.0 or (abs(ny) <= 0.35 and vn < -25.0):
                    a.sleeping = False
                    b.sleeping = False
                    a.rest_ticks = 0
                    b.rest_ticks = 0

                # Treat floor-resting or sleeping supporters as heavier vertically so stacks settle cleanly
                a_heavy = (a.cookie_id in floor_ids) or a.sleeping
                b_heavy = (b.cookie_id in floor_ids) or b.sleeping
                if ny > 0.35 and b_heavy and not a_heavy:
                    if apply_impulse and vn < -MIN_BOUNCE_VY:
                        b.sleeping = False
                        b.rest_ticks = 0
                        a.x -= nx * overlap * 0.5
                        b.x += nx * overlap * 0.5
                        a.y -= ny * overlap
                        full_imp = -(1.0 + COOKIE_RESTITUTION) * vn
                        ix = full_imp * 0.5 * nx
                        a.vx -= ix
                        b.vx += ix
                        a.vy -= full_imp * ny
                        b.omega = _clamp(
                            b.omega + math.degrees(ix / max(1.0, b.radius)) * 0.55,
                            -MAX_OMEGA,
                            MAX_OMEGA,
                        )
                        continue
                    a.x -= nx * overlap
                    a.y -= ny * overlap
                    if vn < 0.0 and (apply_impulse or abs(vn) < MIN_BOUNCE_VY):
                        restitution = (
                            COOKIE_RESTITUTION
                            if (apply_impulse and abs(vn) >= MIN_BOUNCE_VY)
                            else 0.0
                        )
                        imp = -(1.0 + restitution) * vn
                        a.vx -= imp * nx
                        a.vy -= imp * ny
                        if 0.0 < a.vy < 40.0:
                            a.vy = 0.0
                    continue
                if ny < -0.35 and a_heavy and not b_heavy:
                    if apply_impulse and vn < -MIN_BOUNCE_VY:
                        a.sleeping = False
                        a.rest_ticks = 0
                        a.x -= nx * overlap * 0.5
                        b.x += nx * overlap * 0.5
                        b.y += ny * overlap
                        full_imp = -(1.0 + COOKIE_RESTITUTION) * vn
                        ix = full_imp * 0.5 * nx
                        a.vx -= ix
                        b.vx += ix
                        b.vy += full_imp * ny
                        a.omega = _clamp(
                            a.omega - math.degrees(ix / max(1.0, a.radius)) * 0.55,
                            -MAX_OMEGA,
                            MAX_OMEGA,
                        )
                        continue
                    b.x += nx * overlap
                    b.y += ny * overlap
                    if vn < 0.0 and (apply_impulse or abs(vn) < MIN_BOUNCE_VY):
                        restitution = (
                            COOKIE_RESTITUTION
                            if (apply_impulse and abs(vn) >= MIN_BOUNCE_VY)
                            else 0.0
                        )
                        imp = -(1.0 + restitution) * vn
                        b.vx += imp * nx
                        b.vy += imp * ny
                        if 0.0 < b.vy < 40.0:
                            b.vy = 0.0
                    continue

                half = overlap * 0.5
                a.x -= nx * half
                a.y -= ny * half
                b.x += nx * half
                b.y += ny * half

                vel_along_normal = rvx * nx + rvy * ny
                if vel_along_normal > 0.0:
                    continue
                if not apply_impulse and abs(vel_along_normal) >= MIN_BOUNCE_VY:
                    continue

                # Suppress micro-bounce so squeezed stacks settle peacefully
                restitution = (
                    COOKIE_RESTITUTION
                    if (apply_impulse and abs(vel_along_normal) >= MIN_BOUNCE_VY)
                    else 0.0
                )
                impulse = -(1.0 + restitution) * vel_along_normal * 0.5
                ix = impulse * nx
                iy = impulse * ny
                a.vx -= ix
                a.vy -= iy
                b.vx += ix
                b.vy += iy

                if apply_impulse:
                    tx, ty = -ny, nx
                    vt = rvx * tx + rvy * ty
                    if abs(vt) > 25.0:
                        spin_kick = _clamp(vt * 0.08, -60.0, 60.0)
                        a.omega = _clamp(a.omega + spin_kick, -MAX_OMEGA, MAX_OMEGA)
                        b.omega = _clamp(b.omega - spin_kick, -MAX_OMEGA, MAX_OMEGA)

    def _resolve_box_collisions(
        self,
        dt: float,
        supported_ids: set[int],
        floor_ids: set[int],
        *,
        apply_impulse: bool,
    ) -> None:
        box = self._box_collider
        if box is None:
            return

        max_v = PADDLE_PUSH_MAX_SPEED if box.dragging else BOX_PUSH_MAX_SPEED
        bvx = _clamp(box.vx, -max_v, max_v)
        bvy = _clamp(box.vy, -max_v, max_v)
        floor_damp = math.pow(FLOOR_FRICTION, dt * _REFERENCE_TICK_HZ)
        omega_damp = math.pow(FLOOR_FRICTION, dt * _REFERENCE_TICK_HZ * 0.5)
        box_mid_x = (box.left + box.right) * 0.5
        box_half_w = max(1.0, (box.right - box.left) * 0.5)

        for body in self._bodies.values():
            if body.dragging or body.sleeping or body.box_grace_sec > 0.0:
                continue

            cx = _clamp(body.x, box.left, box.right)
            cy = _clamp(body.y, box.top, box.bottom)
            dx = body.x - cx
            dy = body.y - cy
            dist_sq = dx * dx + dy * dy
            r = body.radius

            if dist_sq >= r * r:
                if (
                    (box.left - r * 0.35) <= body.x <= (box.right + r * 0.35)
                    and 0.0 <= (box.top - body.y) - r <= SUPPORT_MARGIN
                ):
                    supported_ids.add(body.cookie_id)
                continue

            if dist_sq > 1e-8:
                dist = math.sqrt(dist_sq)
                nx = dx / dist
                ny = dy / dist
                overlap = r - dist
            elif box.dragging and bvy < -80.0 and body.y < box.top + 38.0:
                # Upward paddle smash bias: launch skyward instead of popping sideways
                nx, ny, overlap = 0.0, -1.0, (body.y - box.top) + r
            else:
                d_left = abs(body.x - box.left)
                d_right = abs(box.right - body.x)
                d_top = abs(body.y - box.top)
                d_bottom = abs(box.bottom - body.y)
                nearest = min(d_left, d_right, d_top, d_bottom)
                if nearest == d_top:
                    nx, ny, overlap = 0.0, -1.0, d_top + r
                elif nearest == d_left:
                    nx, ny, overlap = -1.0, 0.0, d_left + r
                elif nearest == d_right:
                    nx, ny, overlap = 1.0, 0.0, d_right + r
                else:
                    nx, ny, overlap = 0.0, 1.0, d_bottom + r

            # Floor pinch guard: eject horizontally instead of crushing under a falling box
            bounds = self._body_screen(body)
            pinched = False
            squeeze = 0.0
            pinch_side = 1.0
            if ny > 0.5 and body.y >= bounds.bottom - r - 6.0:
                pinched = True
                squeeze = max(0.0, bvy - body.vy)
                pinch_side = -1.0 if body.x < box_mid_x else 1.0
                norm_len = math.hypot(pinch_side, -0.15)
                nx = pinch_side / norm_len
                ny = -0.15 / norm_len
                overlap = max(overlap, box_half_w + r - abs(body.x - box_mid_x))

            body.x = bounds.clamp_x(body.x + nx * overlap, r)
            body.y = bounds.clamp_y(body.y + ny * overlap, r)

            if pinched:
                pop_mag = min(max_v, max(120.0, squeeze * 0.55))
                if pinch_side * body.vx < pop_mag:
                    body.vx = pinch_side * pop_mag
                body.omega = _clamp(
                    body.omega + math.degrees(body.vx / max(1.0, r)) * 0.35,
                    -MAX_OMEGA,
                    MAX_OMEGA,
                )
                speed = math.hypot(body.vx, body.vy)
                if speed > MAX_THROW_SPEED and speed > 1e-6:
                    scale = MAX_THROW_SPEED / speed
                    body.vx *= scale
                    body.vy *= scale
                continue

            rvx = body.vx - bvx
            rvy = body.vy - bvy
            if box.dragging and ny < -0.5 and apply_impulse and (rvy >= PADDLE_TRIGGER_REL_VY or bvy < -40.0):
                self._apply_paddle_top_bounce(body, box, bvx, bvy)
                continue

            if ny < -0.5:
                supported_ids.add(body.cookie_id)

            vn = rvx * nx + rvy * ny
            if vn < 0.0 and (apply_impulse or abs(vn) < MIN_BOUNCE_VY):
                if box.dragging and abs(nx) > 0.5:
                    base_rest = PADDLE_SIDE_RESTITUTION
                else:
                    base_rest = FLOOR_RESTITUTION if ny < -0.5 else WALL_RESTITUTION
                restitution = base_rest if (apply_impulse and abs(vn) >= MIN_BOUNCE_VY) else 0.0
                imp = -(1.0 + restitution) * vn
                body.vx += imp * nx
                body.vy += imp * ny
                speed = math.hypot(body.vx, body.vy)
                if speed > MAX_THROW_SPEED and speed > 1e-6:
                    scale = MAX_THROW_SPEED / speed
                    body.vx *= scale
                    body.vy *= scale

            if apply_impulse and ny < -0.5:
                body.vx *= floor_damp
                if abs(bvy) < 10.0 and abs(body.vy) < MIN_BOUNCE_VY:
                    body.vy = 0.0
                    if abs(body.vx) < 1.0:
                        body.vx = 0.0
                    target_omega = math.degrees(body.vx / max(1.0, r))
                    body.omega += (target_omega - body.omega) * 0.45
                    body.omega *= omega_damp

    def _resolve_bounds(
        self,
        dt: float,
        supported_ids: set[int],
        floor_ids: set[int],
        *,
        apply_impulse: bool,
    ) -> None:
        floor_damp = math.pow(FLOOR_FRICTION, dt * _REFERENCE_TICK_HZ)
        omega_damp = math.pow(FLOOR_FRICTION, dt * _REFERENCE_TICK_HZ * 0.5)

        for body in self._bodies.values():
            if body.dragging or body.sleeping:
                continue

            bounds = self._body_screen(body)
            min_x = bounds.left + body.radius
            max_x = bounds.right - body.radius
            min_y = bounds.top + body.radius
            max_y = bounds.bottom - body.radius

            if max_x < min_x:
                body.x = (bounds.left + bounds.right) * 0.5
                body.vx = 0.0
            elif body.x < min_x:
                body.x = min_x
                if apply_impulse and body.vx < 0.0:
                    body.vx = -body.vx * WALL_RESTITUTION
                    body.omega = _clamp(-body.omega * 0.75 + body.vy * 0.15, -MAX_OMEGA, MAX_OMEGA)
            elif body.x > max_x:
                body.x = max_x
                if apply_impulse and body.vx > 0.0:
                    body.vx = -body.vx * WALL_RESTITUTION
                    body.omega = _clamp(-body.omega * 0.75 - body.vy * 0.15, -MAX_OMEGA, MAX_OMEGA)

            if max_y < min_y:
                body.y = (bounds.top + bounds.bottom) * 0.5
                body.vy = 0.0
                continue

            if body.y < min_y:
                body.y = min_y
                if apply_impulse and body.vy < 0.0:
                    body.vy = -body.vy * WALL_RESTITUTION

            if body.y >= max_y - _FLOOR_EPS:
                body.y = max_y
                if body.juggled:
                    self._mark_juggle_dropped()
                supported_ids.add(body.cookie_id)
                floor_ids.add(body.cookie_id)
                if apply_impulse:
                    if body.vy > 0.0:
                        if abs(body.vy) < MIN_BOUNCE_VY:
                            body.vy = 0.0
                        else:
                            body.vy = -body.vy * FLOOR_RESTITUTION

                    body.vx *= floor_damp
                    if body.vy == 0.0:
                        if abs(body.vx) < 1.0:
                            body.vx = 0.0
                        target_omega = math.degrees(body.vx / max(1.0, body.radius))
                        body.omega += (target_omega - body.omega) * 0.45
                        body.omega *= omega_damp
                    else:
                        body.omega *= 0.94


BOX_GRAVITY = 2200.0
BOX_FLOOR_RESTITUTION = 0.28
BOX_WALL_RESTITUTION = 0.45
BOX_FLOOR_FRICTION = 0.78
BOX_MIN_BOUNCE_VY = 90.0
BOX_MAX_THROW_SPEED = 1800.0
BOX_SLEEP_SPEED = 12.0


@dataclass(slots=True)
class GiftBoxPhysics:
    """Weighty 2D gravity & toss physics for the floating Present Box widget."""

    x: float = 0.0
    y: float = 0.0
    vx: float = 0.0
    vy: float = 0.0
    dragging: bool = False
    sleeping: bool = True
    last_impact_speed: float = 0.0
    screen: ScreenBounds | None = None

    def set_resting_position(self, x: float, y: float) -> None:
        self.x = x
        self.y = y
        self.vx = 0.0
        self.vy = 0.0
        self.dragging = False
        self.sleeping = True
        self.last_impact_speed = 0.0
        self.screen = None

    def drop_from_air(
        self,
        x: float,
        y: float,
        *,
        vx: float = 0.0,
        vy: float = 140.0,
    ) -> None:
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.dragging = False
        self.sleeping = False
        self.last_impact_speed = 0.0
        self.screen = None

    def begin_drag(self, x: float, y: float) -> None:
        self.x = x
        self.y = y
        self.vx = 0.0
        self.vy = 0.0
        self.dragging = True
        self.sleeping = False
        self.last_impact_speed = 0.0
        self.screen = None

    def move_drag(self, x: float, y: float) -> None:
        self.x = x
        self.y = y

    def end_drag(self, vx: float, vy: float) -> None:
        speed = math.hypot(vx, vy)
        if speed > BOX_MAX_THROW_SPEED and speed > 1e-6:
            scale = BOX_MAX_THROW_SPEED / speed
            vx *= scale
            vy *= scale
        self.vx = vx
        self.vy = vy
        self.dragging = False
        self.sleeping = False
        self.last_impact_speed = 0.0
        self.screen = None

    def step(self, dt: float, bounds: ScreenBounds) -> bool:
        """Advance box physics by `dt` seconds inside valid top-left `bounds`."""
        self.last_impact_speed = 0.0
        if self.dragging or self.sleeping or dt <= 0.0:
            return not self.sleeping

        remaining = min(dt, MAX_FRAME_DT)
        while remaining > 1e-6:
            sub_dt = min(remaining, MAX_SUBSTEP_DT)
            self._substep(sub_dt, bounds)
            remaining -= sub_dt
            if self.sleeping:
                break
        return not self.sleeping

    def step_multi(
        self,
        dt: float,
        screens: Sequence[ScreenBounds],
        *,
        left_inset: float,
        top_inset: float,
        right_inset: float,
        bottom_inset: float,
        visual_cx: float,
        visual_cy: float,
    ) -> bool:
        """Advance box physics contained within its latched home monitor."""
        self.last_impact_speed = 0.0
        if self.dragging or self.sleeping or dt <= 0.0 or not screens:
            return not self.sleeping

        if self.screen is None or self.screen not in screens:
            self.screen = find_screen_for_point(
                screens,
                self.x + visual_cx,
                self.y + visual_cy,
                screens[0],
            )

        box_bounds = ScreenBounds(
            left=self.screen.left - left_inset,
            top=self.screen.top - top_inset,
            right=self.screen.right - right_inset,
            bottom=self.screen.bottom - bottom_inset,
        )
        remaining = min(dt, MAX_FRAME_DT)
        while remaining > 1e-6:
            sub_dt = min(remaining, MAX_SUBSTEP_DT)
            self._substep(sub_dt, box_bounds)
            remaining -= sub_dt
            if self.sleeping:
                break
        return not self.sleeping

    def _substep(self, dt: float, bounds: ScreenBounds) -> None:
        air_factor = math.exp(-AIR_DRAG * dt)
        self.vy += BOX_GRAVITY * dt
        self.vx *= air_factor
        self.vy *= air_factor
        self.x += self.vx * dt
        self.y += self.vy * dt

        if self.x < bounds.left:
            self.x = bounds.left
            if self.vx < 0.0:
                self.vx = -self.vx * BOX_WALL_RESTITUTION
        elif self.x > bounds.right:
            self.x = bounds.right
            if self.vx > 0.0:
                self.vx = -self.vx * BOX_WALL_RESTITUTION

        if self.y < bounds.top:
            self.y = bounds.top
            if self.vy < 0.0:
                self.vy = -self.vy * BOX_WALL_RESTITUTION

        if self.y >= bounds.bottom - _FLOOR_EPS:
            self.y = bounds.bottom
            if self.vy > 0.0:
                self.last_impact_speed = max(self.last_impact_speed, self.vy)
                if abs(self.vy) < BOX_MIN_BOUNCE_VY:
                    self.vy = 0.0
                else:
                    self.vy = -self.vy * BOX_FLOOR_RESTITUTION

            damp = math.pow(BOX_FLOOR_FRICTION, dt * _REFERENCE_TICK_HZ)
            self.vx *= damp
            if self.vy == 0.0 and abs(self.vx) < BOX_SLEEP_SPEED:
                self.vx = 0.0
                self.vy = 0.0
                self.sleeping = True
