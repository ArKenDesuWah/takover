"""Original programmatic cel-shaded icons for DeskWah (Episode Zero).

- `draw_present_icon()` renders the purple-and-gold mystery gift box saved in
  `assets/deskwah.ico` as the `DeskWah.exe` icon.
- `draw_cookie_icon()` renders the warm caramel chocolate-chip cookie (bold
  espresso ink outline, crisp cream rim highlight, toasted shadow crescent,
  and rounded-triangle dark chocolate chunks) plus 4 iconic bite stages
  (`bites=0` whole, `1` top-right scalloped bite, `2` diagonal bottom-right
  crescent, `3` last bottom wedge piece; `4` eaten completely).
- `pick_random_cookie_seed()` + `build_cookie_icon(seed=..., bites=...)` lets
  each launch drop a slightly unique cookie and eat that exact cookie bite by bite.

Run `uv run python -m deskwah.ui.app_icon` to regenerate `assets/deskwah.ico`.
"""

from __future__ import annotations

import math
import random
import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
DEFAULT_ICON_FILENAME = "deskwah.ico"
ICON_SIZES = [16, 20, 24, 32, 48, 64, 128, 256]
RUNTIME_TRAY_SIZES = (16, 20, 24, 32, 48, 64)

# Warm cel-shaded cookie palette
OUTLINE = QColor("#221611")      # thick espresso-black ink outline
DOUGH_BASE = QColor("#d39763")   # flat warm caramel dough
DOUGH_LIGHT = QColor("#f6d6a6")  # crisp left/rim cream highlight
DOUGH_SHADE = QColor("#be7f4d")  # bottom-right toasted shadow band
CHIP_DARK = QColor("#261914")    # bold rounded-triangle espresso chunk
CHIP_SHADOW = QColor("#b37444")  # subtle cast shadow under chunks

# Purple & gold mystery gift-box palette (DeskWah.exe icon)
GIFT_OUTLINE = QColor("#24192c")
GIFT_BOX_BASE = QColor("#6c5a86")
GIFT_BOX_LIGHT = QColor("#8e7aad")
GIFT_BOX_SHADE = QColor("#50406a")
GIFT_RIBBON_BASE = QColor("#f3b85e")
GIFT_RIBBON_LIGHT = QColor("#fde2a4")
GIFT_RIBBON_SHADE = QColor("#cf8c36")

# Curated seed=0 layout: (dx, dy, rx, ry, angle_deg, hero_highlight, is_oval)
ChunkSpec = tuple[float, float, float, float, float, bool, bool]

CEL_LARGE_CHUNKS: tuple[ChunkSpec, ...] = (
    (-0.44, -0.44, 0.21, 0.20, 28.0, True, False),
    (0.24, -0.66, 0.11, 0.10, -28.0, False, False),
    (0.54, -0.28, 0.16, 0.15, 78.0, False, False),
    (-0.70, 0.00, 0.09, 0.09, 14.0, False, False),
    (0.76, 0.08, 0.13, 0.12, -16.0, False, False),
    (-0.04, 0.26, 0.09, 0.08, -32.0, False, False),
    (0.36, 0.28, 0.19, 0.18, -12.0, True, False),
    (-0.56, 0.48, 0.18, 0.17, 16.0, False, False),
    (0.36, 0.60, 0.10, 0.09, 8.0, False, True),
    (0.04, 0.72, 0.07, 0.06, -10.0, False, True),
)

CEL_SMALL_CHUNKS: tuple[ChunkSpec, ...] = (
    (-0.42, -0.40, 0.24, 0.22, 26.0, True, False),
    (0.30, -0.58, 0.14, 0.13, -24.0, False, False),
    (0.56, -0.14, 0.19, 0.17, 74.0, False, False),
    (0.34, 0.36, 0.23, 0.21, -12.0, True, False),
    (-0.44, 0.42, 0.20, 0.18, 16.0, False, False),
)


def pick_random_cookie_seed() -> int:
    """Return a fresh positive random seed for a newly dropped tray cookie."""
    return random.SystemRandom().randrange(1, 2**31)


def _organic_cookie_path(
    cx: float,
    cy: float,
    radius: float,
    *,
    organic: bool,
    phase_a: float = 0.5,
    phase_b: float = -0.8,
) -> QPainterPath:
    path = QPainterPath()
    if not organic:
        path.addEllipse(QPointF(cx, cy), radius, radius)
        return path

    steps = 96
    pts: list[QPointF] = []
    for i in range(steps):
        theta = (2.0 * math.pi * i) / steps
        wobble = (
            1.0
            + 0.018 * math.sin(3 * theta + phase_a)
            + 0.014 * math.cos(5 * theta + phase_b)
            + 0.008 * math.sin(7 * theta + phase_a - phase_b)
        )
        r = radius * wobble
        pts.append(QPointF(cx + r * math.cos(theta), cy + r * math.sin(theta)))
    path.moveTo(pts[0])
    for pt in pts[1:]:
        path.lineTo(pt)
    path.closeSubpath()
    return path


def _bite_cutout_path(cx: float, cy: float, radius: float, bites: int) -> QPainterPath:
    """Build scalloped bite cutout paths matching the iconic 4-stage progression.

    - bites == 1: Wide scalloped top/upper-right chomp (rounded upper-left shoulder intact).
    - bites == 2: Upper-left & center bitten diagonally, leaving the bottom-right half.
    - bites == 3: Both sides and top chomped away, leaving the tiny bottom crust wedge.
    """
    cut = QPainterPath()
    if bites <= 0:
        return cut

    # Stage 1: wide twin-scallop bite across the top-center-right
    bite_1_circles = (
        (0.06, -0.78, 0.54),
        (0.56, -0.66, 0.50),
        (0.32, -1.04, 0.56),
    )
    for dx, dy, r_scale in bite_1_circles:
        c = QPainterPath()
        c.addEllipse(
            QPointF(cx + dx * radius, cy + dy * radius),
            r_scale * radius,
            r_scale * radius,
        )
        cut = cut.united(c)

    if bites >= 2:
        # Stage 2: diagonal bite removing upper-left and center, leaving bottom-right piece
        bite_2_circles = (
            (-0.66, -0.50, 0.72),
            (-0.18, -0.34, 0.54),
            (-0.92, 0.04, 0.62),
            (-0.46, 0.06, 0.42),
            (0.24, -0.58, 0.48),
        )
        for dx, dy, r_scale in bite_2_circles:
            c = QPainterPath()
            c.addEllipse(
                QPointF(cx + dx * radius, cy + dy * radius),
                r_scale * radius,
                r_scale * radius,
            )
            cut = cut.united(c)

    if bites >= 3:
        # Stage 3: tiny final bottom-center wedge piece (flared crust along bottom rim)
        bite_3_circles = (
            (0.76, -0.06, 0.72),
            (0.68, 0.36, 0.48),
            (-0.66, 0.22, 0.46),
            (0.20, -0.18, 0.46),
            (-0.14, -0.16, 0.40),
            (0.90, 0.66, 0.42),
        )
        for dx, dy, r_scale in bite_3_circles:
            c = QPainterPath()
            c.addEllipse(
                QPointF(cx + dx * radius, cy + dy * radius),
                r_scale * radius,
                r_scale * radius,
            )
            cut = cut.united(c)

    return cut


def _rounded_triangle_path(rx: float, ry: float, roundness: float = 0.40) -> QPainterPath:
    angles = (-math.pi / 2.0, math.pi / 6.0, 5.0 * math.pi / 6.0)
    verts = [QPointF(rx * math.cos(a), ry * math.sin(a)) for a in angles]
    path = QPainterPath()
    for i in range(3):
        prev = verts[(i - 1) % 3]
        curr = verts[i]
        nxt = verts[(i + 1) % 3]
        p_in = QPointF(
            curr.x() + (prev.x() - curr.x()) * roundness,
            curr.y() + (prev.y() - curr.y()) * roundness,
        )
        p_out = QPointF(
            curr.x() + (nxt.x() - curr.x()) * roundness,
            curr.y() + (nxt.y() - curr.y()) * roundness,
        )
        if i == 0:
            path.moveTo(p_in)
        else:
            path.lineTo(p_in)
        path.quadTo(curr, p_out)
    path.closeSubpath()
    return path


def _tint_shift(color: QColor, delta_r: int, delta_g: int, delta_b: int) -> QColor:
    return QColor(
        max(0, min(255, color.red() + delta_r)),
        max(0, min(255, color.green() + delta_g)),
        max(0, min(255, color.blue() + delta_b)),
    )


def generate_cookie_spec(
    seed: int,
) -> tuple[float, float, QColor, QColor, QColor, list[ChunkSpec]]:
    """Generate deterministic wobble phases, subtle bake tone, and non-overlapping chunks."""
    if seed == 0:
        return 0.5, -0.8, DOUGH_BASE, DOUGH_LIGHT, DOUGH_SHADE, list(CEL_LARGE_CHUNKS)

    rng = random.Random(seed)
    phase_a = rng.uniform(0.0, math.tau)
    phase_b = rng.uniform(0.0, math.tau)

    # Subtle natural freshly-baked warmth variation around caramel dough
    warmth = rng.randint(-12, 10)
    dough_base = _tint_shift(DOUGH_BASE, warmth, int(warmth * 0.72), int(warmth * 0.42))
    dough_light = _tint_shift(DOUGH_LIGHT, warmth // 2, warmth // 3, warmth // 4)
    dough_shade = _tint_shift(DOUGH_SHADE, warmth, int(warmth * 0.72), int(warmth * 0.42))

    # Rejection-sampled non-overlapping chunks: 2-3 hero + 3-4 medium + 2-3 small
    placed: list[ChunkSpec] = []
    targets: list[tuple[float, float, bool]] = []

    hero_count = rng.randint(2, 3)
    for i in range(hero_count):
        targets.append((rng.uniform(0.18, 0.22), rng.uniform(0.17, 0.21), i < 2))

    medium_count = rng.randint(3, 4)
    for _ in range(medium_count):
        targets.append((rng.uniform(0.12, 0.16), rng.uniform(0.11, 0.15), False))

    small_count = rng.randint(2, 3)
    for _ in range(small_count):
        targets.append((rng.uniform(0.08, 0.11), rng.uniform(0.07, 0.10), False))

    for rx, ry, hero_hl in targets:
        max_r = max(0.28, 0.74 - max(rx, ry) * 0.65)
        for _attempt in range(120):
            angle_pos = rng.uniform(0.0, math.tau)
            dist = math.sqrt(rng.uniform(0.04, 1.0)) * max_r
            dx = dist * math.cos(angle_pos)
            dy = dist * math.sin(angle_pos)
            ok = True
            for ex, ey, erx, ery, *_ in placed:
                min_sep = (max(rx, ry) + max(erx, ery)) * 1.18 + 0.08
                if math.hypot(dx - ex, dy - ey) < min_sep:
                    ok = False
                    break
            if ok:
                rot = rng.uniform(-180.0, 180.0)
                is_oval = (not hero_hl) and rx < 0.12 and rng.random() < 0.45
                placed.append((dx, dy, rx, ry, rot, hero_hl, is_oval))
                break

    return phase_a, phase_b, dough_base, dough_light, dough_shade, placed


def draw_cookie_icon(size: int, *, seed: int = 0, bites: int = 0) -> QImage:
    """Render the DeskWah cel-shaded cookie icon at `size x size` ARGB32.

    `bites` controls the eating state:
    0=whole, 1=top-right bite, 2=bottom-right diagonal piece,
    3=tiny last bottom crust wedge, 4+=empty transparent image (completely eaten).
    """
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)

    if bites >= 4:
        return img

    phase_a, phase_b, dough_base, dough_light, dough_shade, large_chunks = generate_cookie_spec(seed)

    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    cx = size / 2.0
    cy = size / 2.0
    outline_w = max(1.3, size * 0.058) if size >= 24 else 1.2
    radius = (size * 0.445) - (outline_w * 0.42)

    whole_cookie = _organic_cookie_path(
        cx,
        cy,
        radius,
        organic=size >= 24,
        phase_a=phase_a,
        phase_b=phase_b,
    )
    bite_cut = _bite_cutout_path(cx, cy, radius, bites)
    cookie = whole_cookie.subtracted(bite_cut) if bites > 0 else whole_cookie

    # 1. Flat caramel dough base
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(dough_base)
    p.drawPath(cookie)

    # 2. Clipped cel-shaded cream rim (left/top-left), toasted shadow band, and chunks
    p.save()
    p.setClipPath(cookie)

    p.setBrush(dough_shade)
    shadow_offset = radius * 0.14
    p.drawEllipse(QPointF(cx + radius * 0.02, cy + radius * 0.02), radius * 1.15, radius * 1.15)
    p.setBrush(dough_base)
    p.drawEllipse(
        QPointF(cx - shadow_offset * 0.65, cy - shadow_offset * 0.85),
        radius * 0.98,
        radius * 0.96,
    )

    p.setBrush(dough_light)
    rim_path = QPainterPath()
    rim_path.addEllipse(QPointF(cx, cy), radius * 1.04, radius * 1.04)
    inner_cut = QPainterPath()
    inner_cut.addEllipse(
        QPointF(cx + radius * 0.14, cy + radius * 0.12),
        radius * 0.97,
        radius * 0.97,
    )
    p.drawPath(rim_path.subtracted(inner_cut))

    # Soft inner-crumb highlight along the freshly bitten edge
    if bites > 0 and size >= 24:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(dough_light, max(1.5, outline_w * 1.65)))
        p.drawPath(bite_cut)

    # Bold rounded-triangle dark chocolate chunks (clipped cleanly by the bite!)
    if size <= 20:
        if seed == 0:
            chunks = list(CEL_SMALL_CHUNKS)
        else:
            top_chunks = sorted(large_chunks, key=lambda c: c[2] * c[3], reverse=True)[:5]
            chunks = [
                (dx, dy, rx * 1.18, ry * 1.18, rot, hero_hl, is_oval)
                for dx, dy, rx, ry, rot, hero_hl, is_oval in top_chunks
            ]
    else:
        chunks = large_chunks

    for dx, dy, rx, ry, angle, hero_hl, is_oval in chunks:
        px = cx + dx * radius
        py = cy + dy * radius
        crx = max(1.35, rx * radius)
        cry = max(1.25, ry * radius)

        p.save()
        p.translate(px, py)
        p.rotate(angle)

        shape = QPainterPath()
        if is_oval:
            shape.addEllipse(QPointF(0.0, 0.0), crx, cry)
        else:
            shape = _rounded_triangle_path(crx, cry, roundness=0.40)

        p.setPen(Qt.PenStyle.NoPen)

        if hero_hl and size >= 32:
            p.setBrush(dough_light)
            p.save()
            p.translate(-crx * 0.22, -cry * 0.20)
            p.scale(1.16, 1.14)
            p.drawPath(shape)
            p.restore()

        if size >= 24:
            p.setBrush(CHIP_SHADOW)
            p.save()
            p.translate(crx * 0.14, cry * 0.16)
            p.drawPath(shape)
            p.restore()

        p.setBrush(CHIP_DARK)
        p.drawPath(shape)
        p.restore()

    p.restore()

    # 3. Bold espresso-black ink outline tracing both outer rim and bite curve
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(
        QPen(
            OUTLINE,
            outline_w,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
    )
    p.drawPath(cookie)

    p.end()
    return img


def draw_present_icon(size: int) -> QImage:
    """Render the purple-and-gold cel-shaded mystery gift-box icon at `size x size`."""
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)

    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    s = float(size)
    cx = s / 2.0
    outline_w = max(1.15, s * 0.052) if s >= 24 else 1.05
    pen = QPen(
        GIFT_OUTLINE,
        outline_w,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )

    box_w = s * 0.68
    box_h = s * 0.44
    box_x = cx - box_w / 2.0
    box_y = s * 0.45
    box_r = max(1.5, s * 0.065)

    lid_w = s * 0.78
    lid_h = s * 0.20
    lid_x = cx - lid_w / 2.0
    lid_y = s * 0.30
    lid_r = max(1.4, s * 0.055)

    rib_w = max(2.2, s * 0.165)

    def _loop_path(side: int) -> QPainterPath:
        path = QPainterPath()
        anchor_x = cx + side * s * 0.03
        anchor_y = lid_y + s * 0.025
        path.moveTo(anchor_x, anchor_y)
        path.cubicTo(
            cx + side * s * 0.07,
            s * 0.08,
            cx + side * s * 0.34,
            s * 0.09,
            cx + side * s * 0.30,
            s * 0.24,
        )
        path.cubicTo(
            cx + side * s * 0.26,
            s * 0.33,
            cx + side * s * 0.11,
            s * 0.31,
            anchor_x,
            anchor_y,
        )
        path.closeSubpath()
        return path

    # 1. Fluffy twin-loop bow behind lid top
    for side in (-1, 1):
        loop = _loop_path(side)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(GIFT_RIBBON_BASE)
        p.drawPath(loop)

        p.save()
        p.setClipPath(loop)
        p.setBrush(GIFT_RIBBON_LIGHT)
        p.drawEllipse(QPointF(cx + side * s * 0.17, s * 0.14), s * 0.12, s * 0.065)
        p.setBrush(GIFT_RIBBON_SHADE)
        p.drawEllipse(QPointF(cx + side * s * 0.15, s * 0.295), s * 0.11, s * 0.06)
        p.restore()

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(pen)
        p.drawPath(loop)

    if s >= 32:
        inner_pen = QPen(
            GIFT_OUTLINE,
            max(1.0, outline_w * 0.62),
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
        )
        p.setPen(inner_pen)
        for side in (-1, 1):
            p.drawLine(
                QPointF(cx + side * s * 0.10, s * 0.235),
                QPointF(cx + side * s * 0.20, s * 0.205),
            )

    # 2. Box body with cross-wrap ribbon
    body_path = QPainterPath()
    body_path.addRoundedRect(QRectF(box_x, box_y, box_w, box_h), box_r, box_r)

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(GIFT_BOX_BASE)
    p.drawPath(body_path)

    p.save()
    p.setClipPath(body_path)
    p.setBrush(GIFT_BOX_LIGHT)
    p.drawRect(QRectF(box_x, box_y, box_w * 0.16, box_h))
    p.setBrush(GIFT_BOX_SHADE)
    p.drawRect(QRectF(box_x + box_w * 0.80, box_y, box_w * 0.22, box_h))
    p.drawRect(QRectF(box_x, box_y + box_h * 0.82, box_w, box_h * 0.20))
    p.drawRect(QRectF(box_x, box_y, box_w, box_h * 0.22))

    # Horizontal ribbon wrap
    hrib_h = max(2.0, s * 0.125)
    hrib_y = box_y + (box_h - hrib_h) * 0.54
    p.setBrush(GIFT_RIBBON_BASE)
    p.drawRect(QRectF(box_x, hrib_y, box_w, hrib_h))
    p.setBrush(GIFT_RIBBON_LIGHT)
    p.drawRect(QRectF(box_x, hrib_y, box_w, hrib_h * 0.30))
    p.setBrush(GIFT_RIBBON_SHADE)
    p.drawRect(QRectF(box_x, hrib_y + hrib_h * 0.72, box_w, hrib_h * 0.30))

    if s >= 24:
        rib_edge_pen = QPen(GIFT_OUTLINE, max(1.0, outline_w * 0.68))
        p.setPen(rib_edge_pen)
        p.drawLine(QPointF(box_x, hrib_y), QPointF(box_x + box_w, hrib_y))
        p.drawLine(QPointF(box_x, hrib_y + hrib_h), QPointF(box_x + box_w, hrib_y + hrib_h))

    # Vertical ribbon band
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(GIFT_RIBBON_BASE)
    p.drawRect(QRectF(cx - rib_w / 2.0, box_y, rib_w, box_h))
    p.setBrush(GIFT_RIBBON_LIGHT)
    p.drawRect(QRectF(cx - rib_w / 2.0, box_y, rib_w * 0.30, box_h))
    p.setBrush(GIFT_RIBBON_SHADE)
    p.drawRect(QRectF(cx - rib_w / 2.0, box_y, rib_w, box_h * 0.20))
    p.drawRect(QRectF(cx + rib_w * 0.22, box_y, rib_w * 0.30, box_h))

    if s >= 24:
        rib_edge_pen = QPen(GIFT_OUTLINE, max(1.0, outline_w * 0.72))
        p.setPen(rib_edge_pen)
        p.drawLine(QPointF(cx - rib_w / 2.0, box_y), QPointF(cx - rib_w / 2.0, box_y + box_h))
        p.drawLine(QPointF(cx + rib_w / 2.0, box_y), QPointF(cx + rib_w / 2.0, box_y + box_h))
    p.restore()

    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(pen)
    p.drawPath(body_path)

    # 3. Overhanging lid
    lid_path = QPainterPath()
    lid_path.addRoundedRect(QRectF(lid_x, lid_y, lid_w, lid_h), lid_r, lid_r)

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(GIFT_BOX_BASE)
    p.drawPath(lid_path)

    p.save()
    p.setClipPath(lid_path)
    p.setBrush(GIFT_BOX_LIGHT)
    p.drawRect(QRectF(lid_x, lid_y, lid_w, lid_h * 0.34))
    p.setBrush(GIFT_BOX_SHADE)
    p.drawRect(QRectF(lid_x + lid_w * 0.82, lid_y, lid_w * 0.20, lid_h))
    p.drawRect(QRectF(lid_x, lid_y + lid_h * 0.74, lid_w, lid_h * 0.28))

    rib_lid_w = rib_w * 1.06
    p.setBrush(GIFT_RIBBON_BASE)
    p.drawRect(QRectF(cx - rib_lid_w / 2.0, lid_y, rib_lid_w, lid_h))
    p.setBrush(GIFT_RIBBON_LIGHT)
    p.drawRect(QRectF(cx - rib_lid_w / 2.0, lid_y, rib_lid_w * 0.32, lid_h))
    p.setBrush(GIFT_RIBBON_SHADE)
    p.drawRect(QRectF(cx + rib_lid_w * 0.20, lid_y, rib_lid_w * 0.32, lid_h))

    if s >= 24:
        rib_edge_pen = QPen(GIFT_OUTLINE, max(1.0, outline_w * 0.72))
        p.setPen(rib_edge_pen)
        p.drawLine(QPointF(cx - rib_lid_w / 2.0, lid_y), QPointF(cx - rib_lid_w / 2.0, lid_y + lid_h))
        p.drawLine(QPointF(cx + rib_lid_w / 2.0, lid_y), QPointF(cx + rib_lid_w / 2.0, lid_y + lid_h))
    p.restore()

    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(pen)
    p.drawPath(lid_path)

    # 4. Center bow knot
    knot_w = s * 0.16
    knot_h = s * 0.115
    knot_rect = QRectF(cx - knot_w / 2.0, lid_y - knot_h * 0.56, knot_w, knot_h)
    knot_path = QPainterPath()
    knot_path.addRoundedRect(knot_rect, knot_h * 0.42, knot_h * 0.42)

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(GIFT_RIBBON_BASE)
    p.drawPath(knot_path)

    p.save()
    p.setClipPath(knot_path)
    p.setBrush(GIFT_RIBBON_LIGHT)
    p.drawRect(QRectF(knot_rect.x(), knot_rect.y(), knot_w, knot_h * 0.40))
    p.setBrush(GIFT_RIBBON_SHADE)
    p.drawRect(QRectF(knot_rect.x(), knot_rect.y() + knot_h * 0.68, knot_w, knot_h * 0.35))
    p.restore()

    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(pen)
    p.drawPath(knot_path)

    p.end()
    return img


def build_cookie_icon(*, seed: int | None = None, bites: int = 0) -> QIcon:
    """Build a multi-DPI runtime tray QIcon (picks a fresh random seed when omitted)."""
    resolved_seed = pick_random_cookie_seed() if seed is None else seed
    icon = QIcon()
    for size in RUNTIME_TRAY_SIZES:
        icon.addPixmap(QPixmap.fromImage(draw_cookie_icon(size, seed=resolved_seed, bites=bites)))
    return icon


def _png_bytes(image: QImage) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data.data())


def write_ico(path: Path, images: list[QImage]) -> None:
    """Write a multi-size PNG-compressed .ico file (supported since Windows Vista)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pngs = [_png_bytes(image) for image in images]
    header = struct.pack("<HHH", 0, 1, len(pngs))
    offset = len(header) + 16 * len(pngs)
    entries = b""
    for image, png in zip(images, pngs, strict=True):
        side = image.width() if image.width() < 256 else 0
        entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(png), offset)
        offset += len(png)
    path.write_bytes(header + entries + b"".join(pngs))


def read_ico_sizes(path: Path) -> list[int]:
    """Read icon dimensions stored in a .ico file."""
    data = path.read_bytes()
    _, _, count = struct.unpack_from("<HHH", data, 0)
    sizes = [struct.unpack_from("<B", data, 6 + 16 * i)[0] or 256 for i in range(count)]
    return sorted(sizes)


def icon_path(filename: str = DEFAULT_ICON_FILENAME) -> Path:
    return ASSETS_DIR / filename


def load_app_icon(filename: str = DEFAULT_ICON_FILENAME) -> QIcon:
    path = icon_path(filename)
    if path.exists():
        return QIcon(str(path))
    icon = QIcon()
    for size in RUNTIME_TRAY_SIZES:
        icon.addPixmap(QPixmap.fromImage(draw_present_icon(size)))
    return icon


def generate_default_ico(path: Path | None = None) -> Path:
    target = path or icon_path(DEFAULT_ICON_FILENAME)
    images = [draw_present_icon(size) for size in ICON_SIZES]
    write_ico(target, images)
    return target


if __name__ == "__main__":
    from PySide6.QtGui import QGuiApplication

    _app = QGuiApplication(sys.argv)
    written = generate_default_ico()
    print(f"wrote {written}")
