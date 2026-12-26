"""Pure-Python tests for desktop cookie and gift-box 2D physics simulation."""

from __future__ import annotations

import math
import random

from deskwah.core.cookie_physics import (
    COOKIE_RADIUS,
    MAX_THROW_SPEED,
    BoxCollider,
    CookieBody,
    CookiePhysicsWorld,
    GiftBoxPhysics,
    ScreenBounds,
    compute_tray_drop_zone_left,
    is_in_tray_drop_zone,
)


def _step_seconds(world: CookiePhysicsWorld, seconds: float, dt: float = 1.0 / 60.0) -> None:
    steps = int(round(seconds / dt))
    for _ in range(steps):
        if not world.step(dt):
            break


def test_spawn_gentle_and_bounds_bounce_settle_to_sleep() -> None:
    # 1) Standard spawn launches upward, bounces, and sleeps on the taskbar floor
    bounds = ScreenBounds(0.0, 0.0, 1280.0, 720.0)
    world = CookiePhysicsWorld(bounds)
    body = world.spawn_from_box(1100.0, 580.0, seed=123, rng=random.Random(123))
    assert body.vy < -500.0
    assert body.sleeping is False

    _step_seconds(world, 6.0)
    floor_y = bounds.bottom - COOKIE_RADIUS
    assert abs(body.y - floor_y) <= 1.0
    assert body.sleeping is True
    assert body.vx == 0.0
    assert body.vy == 0.0
    assert world.has_active_bodies() is False

    # 2) Gentle spawn uses softer symmetric arc and settles cleanly
    gentle_world = CookiePhysicsWorld(bounds)
    rng = random.Random(42)
    for idx in range(20):
        g = gentle_world.spawn_from_box(640.0, 360.0, seed=idx + 1, rng=rng, gentle=True)
        assert -220.0 <= g.vx <= 220.0
        assert -420.0 <= g.vy <= -240.0
        assert -360.0 <= g.omega <= 360.0
    _step_seconds(gentle_world, 8.0)
    assert gentle_world.has_active_bodies() is False
    assert all(b.sleeping for b in gentle_world.bodies.values())

    # 3) High-speed wall and ceiling bounces stay strictly inside screen bounds
    tight = ScreenBounds(0.0, 0.0, 400.0, 300.0)
    bounce_world = CookiePhysicsWorld(tight)
    fast = bounce_world.add_body(
        CookieBody(cookie_id=1, seed=1, x=200.0, y=150.0, vx=2000.0, vy=-1800.0)
    )
    for _ in range(180):
        bounce_world.step(1.0 / 60.0)
        assert tight.left + fast.radius - 1e-6 <= fast.x <= tight.right - fast.radius + 1e-6
        assert tight.top + fast.radius - 1e-6 <= fast.y <= tight.bottom - fast.radius + 1e-6


def test_drag_throw_and_bite_hop() -> None:
    bounds = ScreenBounds(0.0, 0.0, 1920.0, 1032.0)
    world = CookiePhysicsWorld(bounds)
    body = world.add_body(CookieBody(cookie_id=1, seed=7, x=500.0, y=1010.0, sleeping=True))

    world.begin_drag(1, 520.0, 700.0)
    assert body.dragging is True
    assert body.sleeping is False
    start_angle = body.angle

    world.move_drag(1, 560.0, 680.0, dx=40.0)
    assert body.angle != start_angle

    world.end_drag(1, 9000.0, -9000.0)
    assert body.dragging is False
    assert math.hypot(body.vx, body.vy) <= MAX_THROW_SPEED + 1e-6
    assert body.omega > 0.0

    # Bite hop wakes a sleeping cookie on the floor and launches it upward before re-settling
    hop_bounds = ScreenBounds(0.0, 0.0, 800.0, 400.0)
    hop_world = CookiePhysicsWorld(hop_bounds)
    floor_y = hop_bounds.bottom - COOKIE_RADIUS
    hopper = hop_world.add_body(CookieBody(cookie_id=1, seed=3, x=400.0, y=floor_y, sleeping=True))
    hop_world.apply_bite_hop(1, rng=random.Random(10))
    assert hopper.sleeping is False
    assert hopper.vy <= -240.0
    _step_seconds(hop_world, 2.5)
    assert hopper.sleeping is True
    assert abs(hopper.y - floor_y) <= 1.0


def test_cookie_collisions_overlap_wake_and_drag_push_stability() -> None:
    bounds = ScreenBounds(0.0, 0.0, 800.0, 400.0)
    floor_y = bounds.bottom - COOKIE_RADIUS

    # 1) Moving cookie wakes and scatters a sleeping neighbor
    wake_world = CookiePhysicsWorld(bounds)
    mover = wake_world.add_body(
        CookieBody(cookie_id=1, seed=1, x=260.0, y=floor_y, vx=650.0, vy=0.0, sleeping=False)
    )
    sleeper = wake_world.add_body(
        CookieBody(cookie_id=2, seed=2, x=320.0, y=floor_y, vx=0.0, vy=0.0, sleeping=True)
    )
    for _ in range(10):
        wake_world.step(1.0 / 60.0)
    assert sleeper.sleeping is False
    assert sleeper.x > 325.0
    assert abs(sleeper.x - mover.x) >= (mover.radius + sleeper.radius) - 1.0

    # 2) Exact center overlap separates cleanly
    overlap_world = CookiePhysicsWorld(bounds)
    a = overlap_world.add_body(CookieBody(cookie_id=1, seed=1, x=400.0, y=floor_y, vy=-10.0))
    b = overlap_world.add_body(CookieBody(cookie_id=2, seed=2, x=400.0, y=floor_y, vy=-10.0))
    overlap_world.step(1.0 / 60.0)
    assert math.hypot(b.x - a.x, b.y - a.y) > 10.0

    # 3) Dragged cookie pushing a neighbor stays bounded (no runaway levitation)
    drag_world = CookiePhysicsWorld(bounds)
    drag_world.add_body(CookieBody(cookie_id=1, seed=1, x=300.0, y=floor_y, dragging=True))
    neighbor = drag_world.add_body(
        CookieBody(cookie_id=2, seed=2, x=320.0, y=floor_y, sleeping=True)
    )
    for _ in range(60):
        drag_world.move_drag(1, 300.0, floor_y)
        drag_world.step(1.0 / 60.0)
        assert math.hypot(neighbor.vx, neighbor.vy) <= 600.0

    # 4) Fast diagonal throw onto a sleeping floor cookie (both ID orderings: ny > 0.35 and ny < -0.35)
    for incoming_id, floor_id in ((1, 2), (2, 1)):
        diag_world = CookiePhysicsWorld(bounds)
        diag_world.add_body(
            CookieBody(
                cookie_id=incoming_id,
                seed=1,
                x=370.0,
                y=floor_y - 30.0,
                vx=420.0,
                vy=360.0,
                sleeping=False,
            )
        )
        hit_floor = diag_world.add_body(
            CookieBody(cookie_id=floor_id, seed=2, x=400.0, y=floor_y, vx=0.0, vy=0.0, sleeping=True)
        )
        diag_world.step(1.0 / 60.0)
        assert hit_floor.sleeping is False
        assert hit_floor.vx > 150.0
        for _ in range(10):
            diag_world.step(1.0 / 60.0)
        assert hit_floor.x > 415.0

    # 5) Fast single-frame dragged cookie swipe jumping across a sleeping cookie (no tunneling)
    swipe_world = CookiePhysicsWorld(bounds)
    swipe_world.add_body(CookieBody(cookie_id=1, seed=1, x=220.0, y=floor_y, dragging=True))
    target = swipe_world.add_body(
        CookieBody(cookie_id=2, seed=2, x=360.0, y=floor_y, vx=0.0, vy=0.0, sleeping=True)
    )
    swipe_world.move_drag(1, 520.0, floor_y, dx=300.0, vx=900.0, vy=0.0)
    assert target.sleeping is False
    assert target.vx > 500.0
    for _ in range(10):
        swipe_world.step(1.0 / 60.0)
    assert target.x > 410.0

    # 6) Gentle horizontal tap (< MIN_BOUNCE_VY 85 px/s) wakes and nudges a sleeping floor cookie
    tap_world = CookiePhysicsWorld(bounds)
    tap_world.add_body(
        CookieBody(cookie_id=1, seed=1, x=260.0, y=floor_y, vx=60.0, vy=0.0, sleeping=False)
    )
    tap_target = tap_world.add_body(
        CookieBody(cookie_id=2, seed=2, x=305.0, y=floor_y, vx=0.0, vy=0.0, sleeping=True)
    )
    for _ in range(15):
        tap_world.step(1.0 / 60.0)
    assert tap_target.sleeping is False
    assert tap_target.x > 307.0


def test_stack_settling_shoulder_roll_and_support_removal() -> None:
    # 1) 18-cookie squeezed pile sleeps cleanly and collapses when a support is removed
    bounds = ScreenBounds(0.0, 0.0, 700.0, 600.0)
    world = CookiePhysicsWorld(bounds)
    rng = random.Random(1)
    for i in range(18):
        world.spawn_from_box(600.0, 500.0, seed=i + 1, rng=rng)

    _step_seconds(world, 10.0)
    assert world.has_active_bodies() is False
    assert all(b.sleeping for b in world.bodies.values())

    floor_y = bounds.bottom - COOKIE_RADIUS
    stacked = [b for b in world.bodies.values() if b.y < floor_y - 10.0]
    if stacked:
        target_upper = stacked[0]
        start_y = target_upper.y
        supporters = [
            b
            for b in world.bodies.values()
            if b.cookie_id != target_upper.cookie_id and b.y > target_upper.y
        ]
        supporter = min(
            supporters,
            key=lambda b: math.hypot(b.x - target_upper.x, b.y - target_upper.y),
        )
        world.remove(supporter.cookie_id)
        assert target_upper.sleeping is False
        _step_seconds(world, 2.0)
        assert target_upper.y > start_y + 10.0

    # 2) Cookie perched on a single shoulder rolls down to the floor and sleeps
    roll_bounds = ScreenBounds(0.0, 0.0, 800.0, 400.0)
    roll_world = CookiePhysicsWorld(roll_bounds)
    roll_floor_y = roll_bounds.bottom - COOKIE_RADIUS
    roll_world.add_body(CookieBody(cookie_id=1, seed=1, x=400.0, y=roll_floor_y, sleeping=True))
    upper = roll_world.add_body(
        CookieBody(cookie_id=2, seed=2, x=428.0, y=roll_floor_y - 36.0, sleeping=False)
    )
    _step_seconds(roll_world, 4.0)
    assert abs(upper.y - roll_floor_y) <= 1.0
    assert upper.sleeping is True


def test_tray_drop_zone_static_and_dynamic_icon_tracking() -> None:
    small = ScreenBounds(0.0, 0.0, 1280.0, 720.0)
    assert is_in_tray_drop_zone(small, 1200.0, 718.0) is True
    assert is_in_tray_drop_zone(small, 960.0, 708.0) is True
    assert is_in_tray_drop_zone(small, 640.0, 718.0) is False
    assert is_in_tray_drop_zone(small, 1200.0, 400.0) is False

    bounds = ScreenBounds(0.0, 0.0, 1920.0, 1032.0)
    assert compute_tray_drop_zone_left(bounds, []) == 1560.0
    assert compute_tray_drop_zone_left(bounds, [(0.0, 0.0, 0.0, 0.0)]) == 1560.0
    assert compute_tray_drop_zone_left(bounds, [(1610.0, 1032.0, 28.0, 48.0)]) == 1560.0

    # Visible pinned cookie widens left boundary with 24px padding
    left = compute_tray_drop_zone_left(bounds, [(1380.0, 1032.0, 32.0, 48.0)])
    assert left == 1356.0
    assert is_in_tray_drop_zone(bounds, 1390.0, 1025.0, tray_left=left) is True
    assert is_in_tray_drop_zone(bounds, 1300.0, 1025.0, tray_left=left) is False

    # Floating popup above taskbar, monitor-2 icons, and oversized bogus rects are ignored
    assert (
        compute_tray_drop_zone_left(
            bounds,
            [(1100.0, 920.0, 32.0, 32.0), (3400.0, 1032.0, 32.0, 48.0)],
        )
        == 1560.0
    )
    assert compute_tray_drop_zone_left(bounds, [(100.0, 1032.0, 600.0, 48.0)]) == 1560.0

    # Far-left taskbar icon (75%+ across taskbar) tracks cleanly without artificial cap
    far_left = compute_tray_drop_zone_left(bounds, [(480.0, 1032.0, 32.0, 48.0)])
    assert far_left == 456.0
    assert is_in_tray_drop_zone(bounds, 485.0, 1025.0, tray_left=far_left) is True


def test_gift_box_physics_fall_drop_and_multi_monitor_containment() -> None:
    bounds = ScreenBounds(-62.0, -92.0, 1102.0, 492.0)
    box = GiftBoxPhysics()
    box.begin_drag(400.0, 120.0)
    box.end_drag(420.0, -600.0)
    assert box.sleeping is False

    max_impact = 0.0
    for _ in range(360):
        still_active = box.step(1.0 / 60.0, bounds)
        max_impact = max(max_impact, box.last_impact_speed)
        if not still_active:
            break
    assert max_impact > 110.0
    assert abs(box.y - bounds.bottom) <= 1.0
    assert box.vx == 0.0
    assert box.vy == 0.0
    assert box.sleeping is True

    box.drop_from_air(900.0, 140.0)
    assert box.sleeping is False
    drop_impact = 0.0
    for _ in range(240):
        still_active = box.step(1.0 / 60.0, bounds)
        drop_impact = max(drop_impact, box.last_impact_speed)
        if not still_active:
            break
    assert drop_impact > 110.0
    assert abs(box.y - bounds.bottom) <= 1.0
    assert box.sleeping is True

    # Multi-monitor containment & close-button right-edge visibility
    m1 = ScreenBounds(0.0, 0.0, 1920.0, 1032.0)
    m2 = ScreenBounds(1920.0, 0.0, 3840.0, 1032.0)
    screens = (m1, m2)
    step_kwargs = dict(
        left_inset=62.0,
        top_inset=92.0,
        right_inset=176.0,
        bottom_inset=228.0,
        visual_cx=120.0,
        visual_cy=180.0,
    )

    box.begin_drag(2600.0, 200.0)
    box.end_drag(0.0, 0.0)
    for _ in range(360):
        if not box.step_multi(1.0 / 60.0, screens, **step_kwargs):
            break
    assert box.x >= 1920.0
    assert abs(box.y - (m2.bottom - 228.0)) <= 1.0
    assert box.sleeping is True

    box.begin_drag(3400.0, 400.0)
    box.end_drag(1800.0, 0.0)
    for _ in range(240):
        if not box.step_multi(1.0 / 60.0, screens, **step_kwargs):
            break
    assert box.x <= m2.right - 176.0 + 1e-6
    assert box.x + 173.0 <= m2.right

    box.begin_drag(2100.0, 400.0)
    box.end_drag(-1800.0, 0.0)
    for _ in range(240):
        if not box.step_multi(1.0 / 60.0, screens, **step_kwargs):
            break
    assert box.x >= m2.left - 62.0 - 1e-6


def test_cookie_stays_on_home_monitor_edges_and_switches_when_dragged() -> None:
    m1 = ScreenBounds(0.0, 0.0, 1920.0, 1032.0)
    m2 = ScreenBounds(1920.0, 0.0, 3840.0, 1400.0)
    world = CookiePhysicsWorld(m1, screens=(m1, m2))
    body = world.add_body(
        CookieBody(cookie_id=1, seed=5, x=1860.0, y=500.0, vx=2000.0, vy=-100.0)
    )

    for _ in range(180):
        world.step(1.0 / 60.0)
        assert m1.left + body.radius - 1e-6 <= body.x <= m1.right - body.radius + 1e-6

    world.begin_drag(body.cookie_id, 2500.0, 500.0)
    world.end_drag(body.cookie_id, 0.0, 0.0)
    _step_seconds(world, 6.0)
    assert body.screen == m2
    assert body.x >= m2.left + body.radius - 1e-6
    assert abs(body.y - (m2.bottom - body.radius)) <= 1.0
    assert body.sleeping is True

    world.begin_drag(body.cookie_id, 2000.0, 500.0)
    world.end_drag(body.cookie_id, -2000.0, 0.0)
    for _ in range(180):
        world.step(1.0 / 60.0)
        assert m2.left + body.radius - 1e-6 <= body.x <= m2.right - body.radius + 1e-6


def test_solid_gift_box_collider_lid_support_deep_eject_and_localized_wake() -> None:
    bounds = ScreenBounds(0.0, 0.0, 1280.0, 720.0)
    floor_y = bounds.bottom - COOKIE_RADIUS
    world = CookiePhysicsWorld(bounds)
    box = BoxCollider(left=900.0, top=641.0, right=996.0, bottom=720.0)
    world.set_box_collider(box)

    # 1) Side blocking
    side_cookie = world.add_body(
        CookieBody(cookie_id=1, seed=1, x=800.0, y=690.0, vx=900.0, vy=0.0)
    )
    for _ in range(30):
        world.step(1.0 / 60.0)
        assert side_cookie.x <= box.left - side_cookie.radius + 1e-6

    # 2) Lid resting, playful lid pop, spawn grace/clearance
    lid_cookie = world.add_body(CookieBody(cookie_id=2, seed=2, x=948.0, y=540.0))
    _step_seconds(world, 3.0)
    assert abs(lid_cookie.y - (box.top - lid_cookie.radius)) <= 1.0
    assert lid_cookie.sleeping is True

    world.pop_cookies_on_box_lid(rng=random.Random(3))
    assert lid_cookie.sleeping is False
    assert lid_cookie.vy <= -260.0

    spawned = world.spawn_from_box(948.0, 632.0, seed=4, rng=random.Random(4), gentle=True)
    assert spawned.y <= box.top - spawned.radius
    assert spawned.box_grace_sec > 0.0

    # Hiding box wakes lid cookie and drops it to the taskbar floor
    _step_seconds(world, 4.0)
    world.set_box_collider(None)
    assert lid_cookie.sleeping is False
    _step_seconds(world, 3.0)
    assert abs(lid_cookie.y - floor_y) <= 1.0

    # 3) Cookies strictly inside all 4 sides (including near box.bottom) eject cleanly
    eject_world = CookiePhysicsWorld(bounds)
    ebox = BoxCollider(left=500.0, top=400.0, right=600.0, bottom=500.0, dragging=True)
    eject_world.set_box_collider(ebox)
    deep_cookies = [
        eject_world.add_body(CookieBody(cookie_id=1, seed=1, x=550.0, y=408.0)),
        eject_world.add_body(CookieBody(cookie_id=2, seed=2, x=508.0, y=450.0)),
        eject_world.add_body(CookieBody(cookie_id=3, seed=3, x=592.0, y=450.0)),
        eject_world.add_body(CookieBody(cookie_id=4, seed=4, x=550.0, y=492.0)),
    ]
    eject_world.step(1.0 / 60.0)
    for c in deep_cookies:
        assert not (ebox.left < c.x < ebox.right and ebox.top < c.y < ebox.bottom)

    # 4) Moving box in mid-air does NOT wake distant floor cookies, but hiding wakes lid stack
    wake_world = CookiePhysicsWorld(bounds)
    distant = [
        wake_world.add_body(
            CookieBody(cookie_id=i, seed=i, x=150.0 + i * 80.0, y=floor_y, sleeping=True)
        )
        for i in range(1, 5)
    ]
    wake_world.set_box_collider(BoxCollider(500.0, 200.0, 596.0, 279.0, dragging=True))
    wake_world.set_box_collider(BoxCollider(520.0, 210.0, 616.0, 289.0, dragging=True))
    assert all(b.sleeping is True for b in distant)

    lbox = BoxCollider(left=800.0, top=560.0, right=896.0, bottom=639.0)
    wake_world.set_box_collider(lbox)
    lower = wake_world.add_body(
        CookieBody(cookie_id=20, seed=20, x=848.0, y=lbox.top - COOKIE_RADIUS, sleeping=True)
    )
    upper = wake_world.add_body(
        CookieBody(cookie_id=21, seed=21, x=848.0, y=lbox.top - COOKIE_RADIUS * 3.0, sleeping=True)
    )
    wake_world.set_box_collider(None)
    assert lower.sleeping is False
    assert upper.sleeping is False
    assert all(b.sleeping is True for b in distant)
    _step_seconds(wake_world, 3.0)
    assert abs(lower.y - floor_y) <= 1.0


def test_held_gift_box_acts_as_bouncy_ping_pong_paddle_with_directional_aim() -> None:
    bounds = ScreenBounds(0.0, 0.0, 1280.0, 720.0)
    world = CookiePhysicsWorld(bounds)
    world.set_box_collider(BoxCollider(500.0, 500.0, 600.0, 580.0, dragging=True))
    center = world.add_body(CookieBody(cookie_id=1, seed=1, x=550.0, y=476.0, vy=320.0))
    world.step(1.0 / 60.0)
    assert center.vy <= -460.0
    assert abs(center.vx) >= 90.0
    assert len(world.consume_paddle_hits()) == 1
    assert world.consume_paddle_hits() == []

    # Breakout left/right deflection
    left_world = CookiePhysicsWorld(bounds)
    left_world.set_box_collider(BoxCollider(500.0, 500.0, 600.0, 580.0, dragging=True))
    left_c = left_world.add_body(CookieBody(cookie_id=1, seed=2, x=512.0, y=476.0, vy=320.0))
    left_world.step(1.0 / 60.0)
    assert left_c.vx < 0.0

    right_world = CookiePhysicsWorld(bounds)
    right_world.set_box_collider(BoxCollider(500.0, 500.0, 600.0, 580.0, dragging=True))
    right_c = right_world.add_body(CookieBody(cookie_id=1, seed=3, x=588.0, y=476.0, vy=320.0))
    right_world.step(1.0 / 60.0)
    assert right_c.vx > 0.0

    # Upward swing launches faster than stationary held paddle
    swing_world = CookiePhysicsWorld(bounds)
    swing_world.set_box_collider(BoxCollider(500.0, 500.0, 600.0, 580.0, vy=-450.0, dragging=True))
    swing_c = swing_world.add_body(CookieBody(cookie_id=1, seed=4, x=550.0, y=476.0, vy=320.0))
    swing_world.step(1.0 / 60.0)
    assert swing_c.vy < center.vy

    # Swept anti-tunneling: fast horizontal gift-box jump across a sleeping floor cookie
    floor_y = bounds.bottom - COOKIE_RADIUS
    h_world = CookiePhysicsWorld(bounds)
    h_world.set_box_collider(BoxCollider(200.0, 641.0, 296.0, 720.0, vx=0.0, dragging=True))
    h_cookie = h_world.add_body(
        CookieBody(cookie_id=1, seed=5, x=450.0, y=floor_y, vx=0.0, vy=0.0, sleeping=True)
    )
    h_end = BoxCollider(620.0, 641.0, 716.0, 720.0, vx=1000.0, dragging=True)
    h_world.set_box_collider(h_end)
    assert h_cookie.sleeping is False
    assert h_cookie.x >= h_end.right + h_cookie.radius - 1e-6
    assert h_cookie.vx > 400.0

    # Swept anti-tunneling: fast upward held gift-box smash jumping across a falling cookie
    u_world = CookiePhysicsWorld(bounds)
    u_world.set_box_collider(BoxCollider(500.0, 580.0, 600.0, 660.0, vy=0.0, dragging=True))
    u_cookie = u_world.add_body(
        CookieBody(cookie_id=1, seed=6, x=550.0, y=460.0, vx=0.0, vy=260.0, sleeping=False)
    )
    u_end = BoxCollider(500.0, 320.0, 600.0, 400.0, vy=-950.0, dragging=True)
    u_world.set_box_collider(u_end)
    assert u_cookie.y <= u_end.top - u_cookie.radius + 1e-6
    assert u_cookie.vy <= -460.0
    assert u_cookie.juggled is True
    assert len(u_world.consume_paddle_hits()) == 1

    # Four-edge & corner accuracy checks:
    # A) Top edge: horizontal slide under a lid cookie must NOT teleport it sideways off the lid
    top_world = CookiePhysicsWorld(bounds)
    t_start = BoxCollider(500.0, 500.0, 600.0, 580.0, dragging=True)
    top_world.set_box_collider(t_start)
    lid_c = top_world.add_body(
        CookieBody(cookie_id=1, seed=10, x=550.0, y=500.0 - COOKIE_RADIUS, sleeping=True)
    )
    t_end = BoxCollider(540.0, 500.0, 640.0, 580.0, vx=400.0, dragging=True)
    top_world.set_box_collider(t_end)
    assert lid_c.x == 550.0

    # B) Right edge: lifting box straight up next to a side cookie must NOT teleport it onto lid or score
    lift_world = CookiePhysicsWorld(bounds)
    l_start = BoxCollider(500.0, 500.0, 600.0, 580.0, dragging=True)
    lift_world.set_box_collider(l_start)
    side_c = lift_world.add_body(
        CookieBody(cookie_id=1, seed=11, x=600.0 + COOKIE_RADIUS, y=540.0, sleeping=True)
    )
    l_end = BoxCollider(500.0, 420.0, 600.0, 500.0, vy=-500.0, dragging=True)
    lift_world.set_box_collider(l_end)
    assert side_c.y == 540.0
    assert side_c.juggled is False
    assert lift_world.consume_paddle_hits() == []

    # C) Left/Right edge slow push: smooth motion with NO forced 180 px/s jolt or upward hop
    slow_world = CookiePhysicsWorld(bounds)
    slow_world.set_box_collider(BoxCollider(300.0, 641.0, 396.0, 720.0, dragging=True))
    slow_c = slow_world.add_body(
        CookieBody(cookie_id=1, seed=12, x=425.0, y=floor_y, vx=0.0, vy=0.0, sleeping=True)
    )
    slow_world.set_box_collider(BoxCollider(320.0, 641.0, 416.0, 720.0, vx=40.0, dragging=True))
    assert slow_c.vx == 40.0
    assert slow_c.vy == 0.0

    # D) Leftward fast sweep pushes cookie left without tunneling
    left_sweep = CookiePhysicsWorld(bounds)
    left_sweep.set_box_collider(BoxCollider(700.0, 641.0, 796.0, 720.0, dragging=True))
    ls_c = left_sweep.add_body(
        CookieBody(cookie_id=1, seed=13, x=560.0, y=floor_y, vx=0.0, vy=0.0, sleeping=True)
    )
    ls_end = BoxCollider(340.0, 641.0, 436.0, 720.0, vx=-900.0, dragging=True)
    left_sweep.set_box_collider(ls_end)
    assert ls_c.sleeping is False
    assert ls_c.x <= ls_end.left - ls_c.radius + 1e-6
    assert ls_c.vx < -400.0

    # E) Bottom edge: mid-air downward hit pushes cookie down; floor pinch pops sideways (not vx=0)
    bot_air = CookiePhysicsWorld(bounds)
    bot_air.set_box_collider(BoxCollider(500.0, 200.0, 600.0, 280.0, dragging=True))
    ba_c = bot_air.add_body(
        CookieBody(cookie_id=1, seed=14, x=550.0, y=340.0, vx=0.0, vy=0.0, sleeping=False)
    )
    ba_end = BoxCollider(500.0, 400.0, 600.0, 480.0, vy=600.0, dragging=True)
    bot_air.set_box_collider(ba_end)
    assert ba_c.y >= ba_end.bottom + ba_c.radius - 1e-6
    assert ba_c.vy > 400.0

    pinch_sweep = CookiePhysicsWorld(bounds)
    pinch_sweep.set_box_collider(BoxCollider(500.0, 520.0, 600.0, 600.0, dragging=True))
    ps_c = pinch_sweep.add_body(
        CookieBody(cookie_id=1, seed=15, x=575.0, y=floor_y, vx=0.0, vy=0.0, sleeping=True)
    )
    ps_end = BoxCollider(500.0, 641.0, 600.0, 720.0, vy=500.0, dragging=True)
    pinch_sweep.set_box_collider(ps_end)
    assert ps_c.x >= ps_end.right + ps_c.radius - 1e-6
    assert ps_c.vx >= 100.0

    pinch_overlap = CookiePhysicsWorld(bounds)
    pinch_overlap.set_box_collider(BoxCollider(500.0, 641.0, 600.0, 720.0, vy=400.0, dragging=True))
    po_c = pinch_overlap.add_body(
        CookieBody(cookie_id=1, seed=16, x=530.0, y=floor_y, vx=0.0, vy=0.0, sleeping=False)
    )
    pinch_overlap.step(1.0 / 60.0)
    assert po_c.x <= 500.0 - po_c.radius + 1e-6
    assert po_c.vx <= -100.0

    # F) Corner ghost zone: cookie strictly outside rounded corner circle (dist > r) is untouched
    corner_world = CookiePhysicsWorld(bounds)
    corner_world.set_box_collider(BoxCollider(400.0, 300.0, 500.0, 380.0, dragging=True))
    # Top-right corner is (500, 300); cookie at (517, 283) has dist = 24.04 > r=22.0 (inside sharp ±r AABB).
    ghost_c = corner_world.add_body(
        CookieBody(cookie_id=1, seed=17, x=517.0, y=283.0, vx=0.0, vy=0.0, sleeping=True)
    )
    corner_world.set_box_collider(BoxCollider(360.0, 320.0, 460.0, 400.0, vx=-400.0, vy=200.0, dragging=True))
    assert ghost_c.x == 517.0 and ghost_c.y == 283.0
    assert ghost_c.vx == 0.0 and ghost_c.vy == 0.0

    # Sweeping box diagonally past top-right corner along (+40, +40) grazes at dist = 24.04 > r=22.0
    corner_pass = CookiePhysicsWorld(bounds)
    corner_pass.set_box_collider(BoxCollider(400.0, 300.0, 500.0, 380.0, dragging=True))
    cp_c = corner_pass.add_body(
        CookieBody(cookie_id=1, seed=18, x=517.0, y=283.0, vx=0.0, vy=0.0, sleeping=True)
    )
    corner_pass.set_box_collider(BoxCollider(440.0, 340.0, 540.0, 420.0, vx=400.0, vy=400.0, dragging=True))
    assert cp_c.x == 517.0 and cp_c.y == 283.0
    assert cp_c.vx == 0.0 and cp_c.vy == 0.0


def test_ping_pong_juggle_binding_cooldown_carpet_and_sleep_reset() -> None:
    bounds = ScreenBounds(0.0, 0.0, 1280.0, 720.0)
    floor_y = bounds.bottom - COOKIE_RADIUS
    world = CookiePhysicsWorld(bounds)
    paddle = BoxCollider(500.0, 500.0, 600.0, 580.0, dragging=True)
    world.set_box_collider(paddle)

    # 1) Non-juggled cookie resting on floor does not trigger reset
    world.add_body(CookieBody(cookie_id=10, seed=10, x=150.0, y=floor_y, sleeping=False))
    world.step(1.0 / 60.0)
    assert world.consume_juggle_dropped() is False

    # 2) Paddle hit binds juggled=True and enforces 0.12s cooldown against double counting
    c = world.add_body(CookieBody(cookie_id=1, seed=1, x=550.0, y=476.0, vy=320.0))
    world.step(1.0 / 60.0)
    assert c.juggled is True
    assert len(world.consume_paddle_hits()) == 1
    assert c.paddle_hit_cooldown > 0.0

    c.y = 476.0
    c.vy = 320.0
    world.step(1.0 / 60.0)
    assert world.consume_paddle_hits() == []

    world.set_box_collider(None)
    _step_seconds(world, 3.0)
    assert c.juggled is False
    assert world.consume_juggle_dropped() is True
    assert world.consume_juggle_dropped() is False

    # 3) Side bump stays bouncy but never scores or binds juggled
    world.set_box_collider(paddle)
    side = world.add_body(CookieBody(cookie_id=2, seed=2, x=480.0, y=540.0, vx=360.0))
    world.step(1.0 / 60.0)
    assert side.vx < 0.0
    assert side.juggled is False
    assert world.consume_paddle_hits() == []
    world.remove(side.cookie_id)

    # 4) Freshly spawned cookie never resets score
    world.set_box_collider(None)
    extra = world.spawn_from_box(550.0, 300.0, seed=99, rng=random.Random(99))
    assert extra.juggled is False
    _step_seconds(world, 3.0)
    assert world.consume_juggle_dropped() is False

    # 5) Dropping one of two juggled cookies clears juggled on ALL cookies
    world.set_box_collider(paddle)
    j1 = world.add_body(CookieBody(cookie_id=20, seed=20, x=520.0, y=476.0, vy=320.0))
    j2 = world.add_body(CookieBody(cookie_id=21, seed=21, x=580.0, y=476.0, vy=320.0))
    world.step(1.0 / 60.0)
    assert j1.juggled is True and j2.juggled is True
    assert len(world.consume_paddle_hits()) == 2
    world.set_box_collider(None)
    j1.y, j1.vy = floor_y, 100.0
    j2.y, j2.vy = 200.0, 0.0
    world.step(1.0 / 60.0)
    assert world.consume_juggle_dropped() is True
    assert j1.juggled is False and j2.juggled is False
    assert world.consume_juggle_dropped() is False

    # 6) Option A: cookie carpet resets, mid-air collision stays safe, lid sleep resets
    carpet_world = CookiePhysicsWorld(bounds)
    carpet_world.add_body(CookieBody(cookie_id=1, seed=1, x=600.0, y=floor_y, sleeping=True))
    falling = carpet_world.add_body(
        CookieBody(cookie_id=2, seed=2, x=600.0, y=floor_y - 120.0, vy=240.0, juggled=True)
    )
    _step_seconds(carpet_world, 0.6)
    assert falling.y < floor_y - 20.0
    assert falling.juggled is False
    assert carpet_world.consume_juggle_dropped() is True

    air_world = CookiePhysicsWorld(bounds)
    aj = air_world.add_body(
        CookieBody(cookie_id=1, seed=1, x=580.0, y=220.0, vx=220.0, vy=-40.0, juggled=True)
    )
    air_world.add_body(
        CookieBody(cookie_id=2, seed=2, x=620.0, y=220.0, vx=-220.0, vy=-40.0, juggled=False)
    )
    air_world.step(1.0 / 60.0)
    assert aj.juggled is True
    assert air_world.consume_juggle_dropped() is False

    lid_world = CookiePhysicsWorld(bounds)
    lid_world.set_box_collider(BoxCollider(500.0, 520.0, 600.0, 599.0, dragging=False))
    lid_ball = lid_world.add_body(CookieBody(cookie_id=1, seed=1, x=550.0, y=420.0, juggled=True))
    _step_seconds(lid_world, 4.0)
    assert lid_ball.y < floor_y - 50.0
    assert lid_ball.sleeping is True
    assert lid_ball.juggled is False
    assert lid_world.consume_juggle_dropped() is True
