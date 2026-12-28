"""Safe system notifications for ASHBORN with graceful fallback.

Uses an injected UI/tray notifier callback when running inside PySide6 so
notifications appear natively without fragile third-party toast libraries.
Falls back cleanly to logging when no tray icon is active.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

logger = logging.getLogger("ashborn.notifications")

NotifyCallback = Callable[[str, str, int], None]


@dataclass(frozen=True)
class NotificationRecord:
    """Record of a notification dispatched by ASHBORN."""

    title: str
    message: str
    duration_ms: int
    delivered_via: str


class NotificationService:
    """Dispatches desktop notifications via tray icon or safe log fallback."""

    def __init__(self, tray_callback: NotifyCallback | None = None) -> None:
        self._tray_callback = tray_callback
        self.history: list[NotificationRecord] = []

    def set_tray_callback(self, callback: NotifyCallback | None) -> None:
        self._tray_callback = callback

    def notify(
        self,
        title: str,
        message: str,
        duration_ms: int = 4000,
    ) -> NotificationRecord:
        clean_title = title.strip() or "ASHBORN"
        clean_message = message.strip()
        clamped_ms = max(1000, min(15000, int(duration_ms)))

        delivered_via = "log"
        if self._tray_callback is not None:
            try:
                self._tray_callback(clean_title, clean_message, clamped_ms)
                delivered_via = "tray"
            except Exception as exc:
                logger.warning("Tray notification failed, falling back to log: %s", exc)
                delivered_via = "log"

        if delivered_via == "log":
            logger.info("[NOTIFICATION] %s — %s", clean_title, clean_message)

        record = NotificationRecord(
            title=clean_title,
            message=clean_message,
            duration_ms=clamped_ms,
            delivered_via=delivered_via,
        )
        self.history.append(record)
        return record
