"""Tests for the programmatic multi-size and randomized cookie and gift-box icons."""

from __future__ import annotations

from pathlib import Path

from deskwah.ui.app_icon import (
    ICON_SIZES,
    build_cookie_icon,
    draw_cookie_icon,
    draw_present_icon,
    icon_path,
    read_ico_sizes,
    write_ico,
)


def _image_bytes(image) -> bytes:
    return bytes(image.constBits())[: image.sizeInBytes()]


def _opaque_pixel_count(image) -> int:
    count = 0
    for y in range(image.height()):
        for x in range(image.width()):
            if image.pixelColor(x, y).alpha() > 0:
                count += 1
    return count


def test_draw_cookie_and_present_icons_render_all_sizes(qapp) -> None:
    for drawer in (draw_cookie_icon, draw_present_icon):
        for size in ICON_SIZES:
            image = drawer(size)
            assert not image.isNull()
            assert image.width() == size
            assert image.height() == size
            # Corner stays transparent, center is opaque artwork
            assert image.pixelColor(0, 0).alpha() == 0
            assert image.pixelColor(size // 2, size // 2).alpha() == 255


def test_seeded_random_cookies_are_deterministic_and_varied(qapp) -> None:
    a1 = draw_cookie_icon(64, seed=101)
    a2 = draw_cookie_icon(64, seed=101)
    b = draw_cookie_icon(64, seed=202)

    assert _image_bytes(a1) == _image_bytes(a2)
    assert _image_bytes(a1) != _image_bytes(b)
    assert a1.pixelColor(0, 0).alpha() == 0
    assert a1.pixelColor(32, 32).alpha() == 255
    assert b.pixelColor(0, 0).alpha() == 0
    assert b.pixelColor(32, 32).alpha() == 255


def test_build_cookie_icon_returns_valid_multi_dpi_qicon(qapp) -> None:
    for icon in (build_cookie_icon(), build_cookie_icon(seed=42)):
        assert not icon.isNull()
        assert not icon.pixmap(16, 16).isNull()
        assert not icon.pixmap(32, 32).isNull()


def test_cookie_bite_stages_shrink_cleanly_to_gone(qapp) -> None:
    stages = [draw_cookie_icon(48, seed=101, bites=b) for b in range(5)]
    counts = [_opaque_pixel_count(img) for img in stages]

    assert counts[0] > counts[1] > counts[2] > counts[3] > 0
    assert counts[4] == 0
    assert len({_image_bytes(img) for img in stages}) == 5


def test_ico_roundtrip_and_bundled_asset_sizes(qapp, tmp_path: Path) -> None:
    out = tmp_path / "cookie.ico"
    write_ico(out, [draw_cookie_icon(size) for size in ICON_SIZES])
    assert out.exists()
    assert read_ico_sizes(out) == ICON_SIZES

    bundled = icon_path()
    assert bundled.exists(), f"Run `uv run python -m deskwah.ui.app_icon` to generate {bundled}"
    assert read_ico_sizes(bundled) == ICON_SIZES
