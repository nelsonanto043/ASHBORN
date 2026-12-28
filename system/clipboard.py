"""On-demand clipboard and active window title readers for ASHBORN.

Privacy rule:
- Never monitors the clipboard or active window continuously in the background.
- Reads only when explicitly requested by the user (button click or direct query).
"""

from __future__ import annotations

import ctypes
import sys


def get_active_window_title() -> str:
    """Return the title of the currently focused desktop window on Windows."""
    if sys.platform != "win32":
        return "Unavailable (non-Windows)"
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return "No active window"
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return "Untitled window"
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value.strip() or "Untitled window"
    except Exception as exc:
        return f"Unavailable ({exc})"


def read_clipboard_text(max_chars: int = 4000) -> str:
    """Read current plain text from the system clipboard via Qt."""
    try:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        if app is None:
            return ""
        clip = app.clipboard()
        if clip is None:
            return ""
        text = (clip.text() or "").strip()
        if len(text) > max_chars:
            return text[:max_chars] + "\n...[truncated]"
        return text
    except Exception:
        return ""
