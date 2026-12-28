"""Smooth animation helpers for ASHBORN's PySide6 interfaces."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation
from PySide6.QtWidgets import QGraphicsOpacityEffect, QProgressBar, QWidget


def fade_in_widget(widget: QWidget, duration_ms: int = 240) -> QPropertyAnimation:
    """Apply a smooth cubic opacity fade-in and remove the effect once done.

    Removing the QGraphicsOpacityEffect after completion is critical so Qt
    stops compositing the entire window offscreen during typing/scrolling.
    """
    effect = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(effect)
    anim = QPropertyAnimation(effect, b"opacity", widget)
    anim.setDuration(max(80, duration_ms))
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _clear_effect() -> None:
        if widget.graphicsEffect() is effect:
            widget.setGraphicsEffect(None)

    anim.finished.connect(_clear_effect)
    anim.start()
    widget._ashborn_fade_anim = anim  # type: ignore[attr-defined]
    return anim


def animate_progress(bar: QProgressBar, target_value: int, duration_ms: int = 320) -> None:
    """Smoothly interpolate a QProgressBar toward `target_value` (0–100)."""
    clamped = max(bar.minimum(), min(bar.maximum(), int(target_value)))
    current = bar.value()
    if current == clamped:
        return

    existing: QPropertyAnimation | None = getattr(bar, "_ashborn_progress_anim", None)
    if existing is not None:
        existing.stop()

    anim = QPropertyAnimation(bar, b"value", bar)
    anim.setDuration(max(100, duration_ms))
    anim.setStartValue(current)
    anim.setEndValue(clamped)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)
    anim.start()
    bar._ashborn_progress_anim = anim  # type: ignore[attr-defined]
