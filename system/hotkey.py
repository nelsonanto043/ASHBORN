"""Native Windows global hotkey filter (`Ctrl + Alt + A`) for ASHBORN.

Uses Win32 `RegisterHotKey` so ASHBORN can be summoned from anywhere on the
laptop without polling the keyboard or installing background keyloggers.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import sys
from collections.abc import Callable

from PySide6.QtCore import QAbstractNativeEventFilter

logger = logging.getLogger("ashborn.hotkey")

_WM_HOTKEY = 0x0312
_MOD_ALT = 0x0001
_MOD_CONTROL = 0x0002
_MOD_NOREPEAT = 0x4000
_VK_A = 0x41
_HOTKEY_ID = 0x4153  # "AS"


class GlobalHotkeyFilter(QAbstractNativeEventFilter):
    """Listens for `Ctrl + Alt + A` system-wide on Windows and invokes callback."""

    def __init__(self, on_triggered: Callable[[], None]) -> None:
        super().__init__()
        self._on_triggered = on_triggered
        self._registered = False

    @property
    def is_registered(self) -> bool:
        return self._registered

    def register(self) -> bool:
        if sys.platform != "win32" or self._registered:
            return self._registered
        try:
            ok = ctypes.windll.user32.RegisterHotKey(
                None,
                _HOTKEY_ID,
                _MOD_CONTROL | _MOD_ALT | _MOD_NOREPEAT,
                _VK_A,
            )
            self._registered = bool(ok)
            if not self._registered:
                logger.warning("Global hotkey Ctrl+Alt+A could not be registered (already in use?).")
            return self._registered
        except Exception as exc:
            logger.warning("RegisterHotKey failed: %s", exc)
            return False

    def unregister(self) -> None:
        if sys.platform == "win32" and self._registered:
            try:
                ctypes.windll.user32.UnregisterHotKey(None, _HOTKEY_ID)
            except Exception:
                pass
            self._registered = False

    def nativeEventFilter(self, event_type, message) -> tuple[bool, int]:  # noqa: N802
        if sys.platform == "win32" and event_type in (b"windows_generic_MSG", "windows_generic_MSG"):
            try:
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == _WM_HOTKEY and msg.wParam == _HOTKEY_ID:
                    self._on_triggered()
                    return (True, 0)
            except Exception:
                return (False, 0)
        return (False, 0)
