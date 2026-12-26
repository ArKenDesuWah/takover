"""Windows AppUserModelID: makes taskbar/notifications identify as DeskWah."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

APP_USER_MODEL_ID = "ArKenDesuWah.DeskWah"


def set_app_user_model_id(app_id: str = APP_USER_MODEL_ID) -> None:
    """Call before the first window or tray notification is shown."""
    if sys.platform != "win32":
        return
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(app_id))


def current_app_user_model_id() -> str | None:
    if sys.platform != "win32":
        return None
    shell32 = ctypes.windll.shell32
    ole32 = ctypes.windll.ole32
    value = wintypes.LPWSTR()
    if shell32.GetCurrentProcessExplicitAppUserModelID(ctypes.byref(value)) != 0:
        return None
    try:
        return value.value
    finally:
        ole32.CoTaskMemFree(value)
