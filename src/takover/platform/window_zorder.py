"""Win32 O(1) z-order helper for keeping the Present Box behind all cookies."""

from __future__ import annotations

import sys
from collections.abc import Sequence

_GW_HWNDNEXT = 2
_GW_HWNDPREV = 3
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_SWP_FLAGS = _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE
_SWP_BATCH_MOVE_FLAGS = _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE
_MAX_WALK = 1000

_USER32_DWP = None


def _get_defer_window_pos_funcs():
    global _USER32_DWP
    if _USER32_DWP is not None:
        return _USER32_DWP

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    begin_dwp = user32.BeginDeferWindowPos
    begin_dwp.argtypes = [wintypes.INT]
    begin_dwp.restype = ctypes.c_void_p

    defer_wp = user32.DeferWindowPos
    defer_wp.argtypes = [
        ctypes.c_void_p,
        wintypes.HWND,
        wintypes.HWND,
        wintypes.INT,
        wintypes.INT,
        wintypes.INT,
        wintypes.INT,
        wintypes.UINT,
    ]
    defer_wp.restype = ctypes.c_void_p

    end_dwp = user32.EndDeferWindowPos
    end_dwp.argtypes = [ctypes.c_void_p]
    end_dwp.restype = wintypes.BOOL

    _USER32_DWP = (begin_dwp, defer_wp, end_dwp)
    return _USER32_DWP


def batch_move_windows(moves: Sequence[tuple[int, int, int]]) -> bool:
    """Move multiple top-level windows in a single Win32 `DeferWindowPos` batch.

    Each item is `(hwnd, x, y)` in physical screen pixels. Does not pass
    `SWP_NOSENDCHANGING` because Windows rejects it inside `DeferWindowPos`.
    Returns True on success, False on non-Windows or if Windows declined the batch.
    """
    if sys.platform != "win32" or not moves:
        return False

    begin_dwp, defer_wp, end_dwp = _get_defer_window_pos_funcs()
    hdwp = begin_dwp(len(moves))
    if not hdwp:
        return False

    for hwnd, x, y in moves:
        hdwp = defer_wp(hdwp, int(hwnd), None, int(x), int(y), 0, 0, _SWP_BATCH_MOVE_FLAGS)
        if not hdwp:
            return False

    return bool(end_dwp(hdwp))


def place_window_behind(target_hwnd: int, sibling_hwnds: Sequence[int]) -> bool:
    """Place `target_hwnd` immediately behind the lowest visible window in `sibling_hwnds`.

    Walks relative to `target_hwnd` (`GW_HWNDPREV` / `GW_HWNDNEXT`) so it avoids
    `GetTopWindow(None)` sandbox/UIPI boundaries. Moves at most one window (O(1)
    `SetWindowPos`) and performs zero calls when `target_hwnd` is already behind
    every sibling. Returns True on success or no-op on Windows, False when
    unavailable (e.g. non-Windows platforms).
    """
    if sys.platform != "win32" or target_hwnd <= 0:
        return False

    target = int(target_hwnd)
    remaining = {int(h) for h in sibling_hwnds if int(h) > 0 and int(h) != target}
    if not remaining:
        return False

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    get_window = user32.GetWindow
    get_window.argtypes = [wintypes.HWND, wintypes.UINT]
    get_window.restype = wintypes.HWND

    set_window_pos = user32.SetWindowPos
    set_window_pos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    set_window_pos.restype = wintypes.BOOL

    # Walk upward from target: remove siblings already strictly above target.
    curr = get_window(target, _GW_HWNDPREV)
    steps = 0
    while curr and remaining and steps < _MAX_WALK:
        remaining.discard(int(curr))
        curr = get_window(curr, _GW_HWNDPREV)
        steps += 1

    if not remaining:
        return True

    # Walk downward from target to find the lowest remaining sibling below it.
    lowest_below = 0
    curr = get_window(target, _GW_HWNDNEXT)
    steps = 0
    while curr and remaining and steps < _MAX_WALK:
        curr_int = int(curr)
        if curr_int in remaining:
            remaining.remove(curr_int)
            lowest_below = curr_int
        curr = get_window(curr, _GW_HWNDNEXT)
        steps += 1

    if lowest_below == 0:
        return False

    return bool(set_window_pos(target, lowest_below, 0, 0, 0, 0, _SWP_FLAGS))
