"""ASHBORN 2.0 circular electric-cyan HUD & audio waveform widgets.

Includes:
- `AshbornHUD`: Minimal futuristic concentric cyan rings, subtle compass
  ticks, orbiting beacons, soft ambient glow, and crisp core identity label.
- `WaveformWidget`: Smooth symmetrical electric-cyan audio bars reacting
  to live microphone/TTS levels.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QSizePolicy, QWidget

from interface.theme import COLORS

_STATE_LABELS: dict[str, str] = {
    "idle": "STANDBY",
    "listening": "LISTENING",
    "transcribing": "PROCESSING",
    "thinking": "THINKING",
    "speaking": "SPEAKING",
    "error": "ALERT",
}


class AshbornHUD(QWidget):
    """Animated circular voice visualizer with dark charcoal & electric cyan rings."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        compact: bool = False,
        assistant_name: str = "ASHBORN",
    ) -> None:
        super().__init__(parent)
        self._compact = compact
        self._assistant_name = assistant_name
        self._state = "idle"
        self._level = 0.0
        self._smoothed_level = 0.0

        self._angle_outer = 0.0
        self._angle_mid = 0.0
        self._angle_inner = 0.0
        self._phase = 0.0

        if compact:
            self.setFixedSize(64, 64)
        else:
            self.setMinimumSize(176, 176)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._timer = QTimer(self)
        self._timer.setInterval(50)  # 20 FPS idle, 30 FPS when active
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    @property
    def state(self) -> str:
        return self._state

    def set_state(self, state: str) -> None:
        normalized = state.strip().lower()
        self._state = normalized if normalized in _STATE_LABELS else "idle"
        self._timer.setInterval(50 if self._state == "idle" else 33)
        if self.isVisible():
            self.update()

    def set_level(self, level: float) -> None:
        self._level = max(0.0, min(1.0, float(level)))

    def stop_animation(self) -> None:
        self._timer.stop()

    def start_animation(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def _tick(self) -> None:
        if not self.isVisible():
            return
        speed_mult = {
            "idle": 1.0,
            "listening": 2.4,
            "transcribing": 3.0,
            "thinking": 3.4,
            "speaking": 2.0,
            "error": 0.6,
        }.get(self._state, 1.0)

        self._angle_outer = (self._angle_outer + 0.42 * speed_mult) % 360.0
        self._angle_mid = (self._angle_mid - 0.85 * speed_mult) % 360.0
        self._angle_inner = (self._angle_inner + 1.40 * speed_mult) % 360.0
        self._phase += 0.068 * speed_mult

        target = self._level
        if self._state == "idle":
            target = 0.0
        elif self._state in ("thinking", "transcribing") and target < 0.15:
            target = 0.28 + 0.22 * abs(math.sin(self._phase * 1.4))

        self._smoothed_level += (target - self._smoothed_level) * 0.22
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        side = min(w, h)
        cx, cy = w / 2.0, h / 2.0
        radius = side * 0.43
        pulse = 0.5 + 0.5 * math.sin(self._phase)
        energy = self._smoothed_level
        is_err = self._state == "error"

        # Accent RGB: electric cyan (#43DDF5) or alert coral (#F07178)
        ar, ag, ab = (240, 113, 120) if is_err else (67, 221, 245)

        # 1. Soft radial cyan ambient glow
        glow_radius = radius * (1.06 + 0.14 * energy + 0.05 * pulse)
        glow = QRadialGradient(QPointF(cx, cy), glow_radius)
        core_alpha = int(34 + 62 * energy + 18 * pulse)
        glow.setColorAt(0.0, QColor(ar, ag, ab, core_alpha))
        glow.setColorAt(0.50, QColor(ar, ag, ab, int(core_alpha * 0.26)))
        glow.setColorAt(1.0, QColor(11, 17, 23, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QPointF(cx, cy), glow_radius, glow_radius)

        # 2. Outer subtle charcoal-slate hairline ring
        outer_pen = QPen(QColor(COLORS.hud_outer_ring))
        outer_pen.setWidthF(1.0 if self._compact else 1.2)
        painter.setPen(outer_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(cx, cy), radius, radius)

        # 3. Rotating micro-compass tick ring (full mode)
        if not self._compact:
            painter.save()
            painter.translate(cx, cy)
            painter.rotate(self._angle_outer)
            for i in range(60):
                is_major = i % 5 == 0
                tick_len = 7.0 if is_major else 3.0
                alpha = 180 if is_major else 58
                tick_pen = QPen(QColor(ar, ag, ab, alpha))
                tick_pen.setWidthF(1.3 if is_major else 0.85)
                painter.setPen(tick_pen)
                r1 = radius - 3.0
                r2 = r1 - tick_len
                painter.drawLine(QPointF(0, -r1), QPointF(0, -r2))
                painter.rotate(6.0)
            painter.restore()

        # 4. Dynamic sound-reactive radial pulse ring (active voice/thinking)
        if not self._compact and energy > 0.02:
            pr = radius * (0.70 + 0.08 * energy)
            pulse_pen = QPen(QColor(ar, ag, ab, int(90 * energy)))
            pulse_pen.setWidthF(1.4)
            painter.setPen(pulse_pen)
            painter.drawEllipse(QPointF(cx, cy), pr, pr)

        # 5. Mid counter-rotating segmented cyan arcs
        mid_r = radius * (0.78 if not self._compact else 0.76)
        mid_rect = QRectF(cx - mid_r, cy - mid_r, mid_r * 2, mid_r * 2)
        mid_color = QColor(COLORS.status_error if is_err else COLORS.hud_mid_ring)
        mid_color.setAlpha(int(175 + 75 * energy))
        mid_pen = QPen(mid_color)
        mid_pen.setWidthF(1.9 if self._compact else 2.5)
        mid_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(mid_pen)

        for offset in (0, 120, 240):
            start_deg = self._angle_mid + offset
            span_deg = 66 + 18 * energy
            painter.drawArc(mid_rect, int(start_deg * 16), int(span_deg * 16))

        # 6. Inner bright electric-cyan rotating arcs + glowing orbiting nodes
        inner_r = radius * (0.60 if not self._compact else 0.50)
        inner_rect = QRectF(cx - inner_r, cy - inner_r, inner_r * 2, inner_r * 2)
        inner_color = QColor(ar, ag, ab, int(195 + 60 * (pulse * 0.4 + energy * 0.6)))
        inner_pen = QPen(inner_color)
        inner_pen.setWidthF(1.4 if self._compact else 1.8)
        inner_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(inner_pen)

        for offset in (0, 180):
            start_deg = self._angle_inner + offset
            painter.drawArc(inner_rect, int(start_deg * 16), int(108 * 16))

        if not self._compact:
            for offset in (0, 180):
                rad = math.radians(self._angle_inner + offset)
                px = cx + math.cos(rad) * inner_r
                py = cy - math.sin(rad) * inner_r
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(ar, ag, ab, 95))
                painter.drawEllipse(QPointF(px, py), 5.2, 5.2)
                painter.setBrush(QColor(COLORS.text_primary))
                painter.drawEllipse(QPointF(px, py), 2.3, 2.3)

        # 7. Center dark-charcoal aperture disk
        core_r = radius * (0.45 if not self._compact else 0.28)
        painter.setPen(QPen(QColor(COLORS.border_default if not is_err else COLORS.status_error), 1.1))
        painter.setBrush(QColor(COLORS.bg_sidebar))
        painter.drawEllipse(QPointF(cx, cy), core_r, core_r)

        if self._compact:
            dot_r = 3.2 + 2.0 * energy + 0.8 * pulse
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(ar, ag, ab))
            painter.drawEllipse(QPointF(cx, cy), dot_r, dot_r)
        else:
            name_font = QFont("Segoe UI", 8)
            name_font.setBold(True)
            name_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.5)
            painter.setFont(name_font)
            painter.setPen(QColor(COLORS.text_primary))
            painter.drawText(
                QRectF(cx - core_r * 0.94, cy - 14, core_r * 1.88, 16),
                Qt.AlignmentFlag.AlignCenter,
                self._assistant_name,
            )

            state_font = QFont("Cascadia Mono", 7)
            state_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.0)
            painter.setFont(state_font)
            painter.setPen(QColor(ar, ag, ab))
            painter.drawText(
                QRectF(cx - core_r * 0.94, cy + 4, core_r * 1.88, 14),
                Qt.AlignmentFlag.AlignCenter,
                _STATE_LABELS.get(self._state, "STANDBY"),
            )


class WaveformWidget(QWidget):
    """Minimal symmetrical electric-cyan audio waveform visualizer."""

    def __init__(self, parent: QWidget | None = None, *, bars: int = 28) -> None:
        super().__init__(parent)
        self._bar_count = max(12, bars)
        self._level = 0.0
        self._smoothed = 0.0
        self._phase = 0.0
        self._active = False
        self.setFixedHeight(38)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        self._timer.setInterval(35 if self._active else 75)
        if not active:
            self._level = 0.0

    def set_level(self, level: float) -> None:
        self._level = max(0.0, min(1.0, float(level)))
        if self._level > 0.01:
            self._active = True

    def stop_animation(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        if not self.isVisible():
            return
        self._phase += 0.14 if self._active else 0.05
        target = self._level if self._active else 0.06
        self._smoothed += (target - self._smoothed) * 0.28
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = self.width()
        h = self.height()
        cy = h / 2.0
        gap = 3.5
        bar_w = max(2.2, (w - gap * (self._bar_count - 1)) / self._bar_count)
        center_idx = (self._bar_count - 1) / 2.0
        max_half_h = h * 0.42

        for i in range(self._bar_count):
            dist = abs(i - center_idx) / max(1.0, center_idx)
            envelope = math.cos(dist * math.pi * 0.48)
            wave = 0.45 + 0.55 * abs(math.sin(self._phase * 1.3 + i * 0.42))
            amp = max(0.08, envelope * wave * (0.14 + 0.96 * self._smoothed))
            bar_h = amp * max_half_h * 2.0

            x = i * (bar_w + gap)
            y = cy - bar_h / 2.0

            alpha = int(75 + 175 * min(1.0, amp + 0.12))
            color = QColor(COLORS.hud_waveform)
            color.setAlpha(alpha)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(QRectF(x, y, bar_w, bar_h), bar_w / 2.0, bar_w / 2.0)
