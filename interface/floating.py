"""Premium Industrial-Design Desktop Companion ("PC Bot") for ASHBORN.

Features:
- Anodized graphite titanium chassis with studio rim lighting & OLED visor
- Animated mini CPU/RAM halo ring arcs hugging the left & right perimeter
  with smooth interpolation and thermal-style subtle color shifts
- Built-in Pomodoro Focus Timer (25m / 50m focus, 5m break) with live
  countdown micro-pill, draining progress arc, and completion alerts
- Subtle JARVIS-inspired idle personality quotes (context-aware for high RAM,
  low battery, and late-night sessions)
- Frosted dark-graphite speech bubble with aligned pointer tail
- Sleek expandable Quick-Command Dock with live focus readout

Controls:
- Single-click bot (without dragging): toggle Quick Command Dock.
- Double-click bot: open the full Dashboard.
- Drag anywhere: reposition freely across the desktop (soft edge clamping).
- Right-click bot: Pet menu (Dock, Mic, Dashboard, Focus Timer, Roam,
  CPU/RAM Halo, Idle Quotes, Hide to Tray).
"""

from __future__ import annotations

import math
import random
from datetime import datetime

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from interface.theme import COLORS, FONT_FAMILY_MONO

_BOT_SIZE = 122
_DOCK_WIDTH = 466
_DOCK_HEIGHT = 166

_IDLE_QUOTES: tuple[str, ...] = (
    "All circuits nominal. Waiting on brilliance to strike.",
    "Monitoring CPU cycles so you don't have to, sir.",
    "Standing by. Say ARISE whenever you need me.",
    "I'd brew coffee if Windows exposed an API for it.",
    "Quiet desktop, sharp mind. Ready for the next objective.",
    "Running silent in the shadows. Your move.",
    "Systems green. Zero drama in the task scheduler.",
    "Need a break, a note, or a YouTube distraction? Just ask.",
    "Telemetry looks clean. Try Ctrl+Alt+A anytime.",
    "Still sharper than a fresh reboot.",
)


def pick_idle_quote(
    *,
    cpu_percent: float = 0.0,
    ram_percent: float = 0.0,
    battery_percent: float | None = None,
    hour: int | None = None,
    rng: random.Random | None = None,
) -> str:
    """Select a witty, context-aware JARVIS-style idle line for the PC bot."""
    chooser = rng or random
    if battery_percent is not None and battery_percent <= 22.0:
        return f"Battery is at {battery_percent:.0f}%, sir. A charger wouldn't hurt."
    if ram_percent >= 85.0:
        return f"Memory is running warm at {ram_percent:.0f}%. Shall we trim a tab or two?"
    if cpu_percent >= 80.0:
        return f"CPU is pushing {cpu_percent:.0f}%. Heavy lifting in progress."
    current_hour = datetime.now().hour if hour is None else hour
    if current_hour >= 23 or current_hour < 5:
        return "Working the late shift again, sir? I'll keep watch."
    return chooser.choice(_IDLE_QUOTES)


def format_timer_mmss(seconds: int) -> str:
    clamped = max(0, int(seconds))
    mins, secs = divmod(clamped, 60)
    return f"{mins:02d}:{secs:02d}"


def _halo_color(percent: float, *, is_ram: bool = False) -> QColor:
    if (is_ram and percent >= 92.0) or (not is_ram and percent >= 90.0):
        return QColor("#F07178")  # alert coral high load
    if (is_ram and percent >= 80.0) or (not is_ram and percent >= 75.0):
        return QColor("#E5B567")  # warm amber elevated load
    return QColor("#2FA8BC" if is_ram else "#43DDF5")


class PetOrbWidget(QWidget):
    """Sculpted graphite & metallic silver AI bot with CPU/RAM halo & focus badge."""

    clicked = Signal()
    double_clicked = Signal()
    context_menu_requested = Signal(QPoint)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(_BOT_SIZE, _BOT_SIZE)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        self._state = "idle"
        self._level = 0.0
        self._smoothed_level = 0.0
        self._angle_dial = 0.0
        self._angle_outer = 0.0
        self._angle_inner = 0.0
        self._phase = 0.0
        self._blink_timer = 0.0
        self._is_blinking = False
        self._hovered = False
        self._look_x = 0.0
        self._look_y = 0.0
        self._press_global: QPoint | None = None
        self._dragged = False

        # Live CPU/RAM halo ring telemetry (0-100%)
        self._halo_enabled = True
        self._cpu_target = 0.0
        self._ram_target = 0.0
        self._cpu_disp = 0.0
        self._ram_disp = 0.0

        # Pomodoro focus countdown display
        self._focus_mode = "off"  # "off" | "focus" | "break"
        self._focus_remaining = 0
        self._focus_total = 0
        self._focus_paused = False

        self._timer = QTimer(self)
        self._timer.setInterval(45)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    @property
    def state(self) -> str:
        return self._state

    @property
    def is_hovered(self) -> bool:
        return self._hovered

    @property
    def halo_enabled(self) -> bool:
        return self._halo_enabled

    def set_halo_enabled(self, enabled: bool) -> None:
        self._halo_enabled = bool(enabled)
        if self.isVisible():
            self.update()

    def set_telemetry_levels(self, cpu_percent: float, ram_percent: float) -> None:
        self._cpu_target = max(0.0, min(100.0, float(cpu_percent)))
        self._ram_target = max(0.0, min(100.0, float(ram_percent)))
        tip = f"ASHBORN  ·  CPU {self._cpu_target:.0f}%  |  RAM {self._ram_target:.0f}%"
        if self._focus_mode != "off":
            label = "Break" if self._focus_mode == "break" else "Focus"
            tip += f"  |  {label}: {format_timer_mmss(self._focus_remaining)}"
        self.setToolTip(tip)

    def set_focus_display(self, mode: str, remaining_s: int, total_s: int, *, paused: bool = False) -> None:
        self._focus_mode = mode
        self._focus_remaining = max(0, int(remaining_s))
        self._focus_total = max(0, int(total_s))
        self._focus_paused = bool(paused)
        self.set_telemetry_levels(self._cpu_target, self._ram_target)
        if self.isVisible():
            self.update()

    def set_state(self, state: str) -> None:
        self._state = state.strip().lower()
        self._timer.setInterval(33 if self._state in ("listening", "speaking", "thinking") else 45)
        if self.isVisible():
            self.update()

    def set_level(self, level: float) -> None:
        self._level = max(0.0, min(1.0, float(level)))

    def stop_animation(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        if not self.isVisible():
            return
        speed = {
            "idle": 1.0,
            "listening": 2.2,
            "transcribing": 2.8,
            "thinking": 3.4,
            "speaking": 2.0,
            "error": 0.7,
        }.get(self._state, 1.0)

        self._angle_dial = (self._angle_dial + 0.30 * speed) % 360.0
        self._angle_outer = (self._angle_outer - 0.85 * speed) % 360.0
        self._angle_inner = (self._angle_inner + 1.45 * speed) % 360.0
        self._phase += 0.075 * speed

        # Smooth CPU/RAM halo interpolation
        self._cpu_disp += (self._cpu_target - self._cpu_disp) * 0.14
        self._ram_disp += (self._ram_target - self._ram_disp) * 0.14

        # Natural occasional idle blink
        self._blink_timer += 0.045
        if not self._is_blinking and self._blink_timer > 4.0:
            if random.random() < 0.07:
                self._is_blinking = True
                self._blink_timer = 0.0
        elif self._is_blinking and self._blink_timer > 0.15:
            self._is_blinking = False
            self._blink_timer = 0.0

        # Subtle smooth eye tracking toward nearby cursor
        try:
            global_pos = QCursor.pos()
            center_global = self.mapToGlobal(QPoint(self.width() // 2, self.height() // 2))
            dx = global_pos.x() - center_global.x()
            dy = global_pos.y() - center_global.y()
            dist = max(1.0, math.hypot(dx, dy))
            reach = min(1.0, dist / 220.0)
            target_lx = (dx / dist) * 3.8 * reach
            target_ly = (dy / dist) * 2.2 * reach
            self._look_x += (target_lx - self._look_x) * 0.18
            self._look_y += (target_ly - self._look_y) * 0.18
        except Exception:
            pass

        target_lvl = self._level
        if self._state == "idle":
            target_lvl = 0.0
        elif self._state in ("thinking", "transcribing") and target_lvl < 0.15:
            target_lvl = 0.30 + 0.22 * abs(math.sin(self._phase * 1.4))
        self._smoothed_level += (target_lvl - self._smoothed_level) * 0.24
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        bob = math.sin(self._phase * 0.80) * (2.4 if self._state == "idle" else 1.2)
        cx, cy = w / 2.0, h / 2.0 - 5.0 + bob
        r = 32.0
        energy = self._smoothed_level
        pulse = 0.5 + 0.5 * math.sin(self._phase)
        is_err = self._state == "error"
        is_active = self._state in ("listening", "speaking", "thinking", "transcribing")

        # ------------------------------------------------------------------
        # 1. Grounded contact shadow (softens/expands as bot hovers higher)
        # ------------------------------------------------------------------
        lift_norm = max(0.0, min(1.0, (2.4 - bob) / 4.8))
        shadow_rx = 26.0 + 4.0 * lift_norm
        shadow_alpha = int(125 - 45 * lift_norm)
        shadow = QRadialGradient(QPointF(w / 2.0, h - 13.0), shadow_rx)
        shadow.setColorAt(0.0, QColor(0, 0, 0, shadow_alpha))
        shadow.setColorAt(0.6, QColor(0, 0, 0, int(shadow_alpha * 0.35)))
        shadow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(shadow)
        painter.drawEllipse(QRectF(w / 2.0 - shadow_rx, h - 18.0, shadow_rx * 2, 10.0))

        # ------------------------------------------------------------------
        # 2. Animated mini CPU (left) & RAM (right) halo ring arcs
        # ------------------------------------------------------------------
        if self._halo_enabled:
            halo_r = r + 13.0
            halo_rect = QRectF(cx - halo_r, cy - halo_r, halo_r * 2, halo_r * 2)

            # Subtle dark metallic background tracks
            track_pen = QPen(QColor(130, 140, 158, 52), 2.4)
            track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(track_pen)
            # Left arc track: 225 deg sweeping clockwise (-90 deg) up to 135 deg
            painter.drawArc(halo_rect, 225 * 16, -90 * 16)
            # Right arc track: -45 deg sweeping counter-clockwise (+90 deg) up to +45 deg
            painter.drawArc(halo_rect, -45 * 16, 90 * 16)

            # Filled CPU arc (left, bottom -> top)
            cpu_span = int(-90.0 * (max(0.0, min(100.0, self._cpu_disp)) / 100.0) * 16)
            if cpu_span != 0:
                cpu_pen = QPen(_halo_color(self._cpu_disp, is_ram=False), 2.6)
                cpu_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(cpu_pen)
                painter.drawArc(halo_rect, 225 * 16, cpu_span)

            # Filled RAM arc (right, bottom -> top)
            ram_span = int(90.0 * (max(0.0, min(100.0, self._ram_disp)) / 100.0) * 16)
            if ram_span != 0:
                ram_pen = QPen(_halo_color(self._ram_disp, is_ram=True), 2.6)
                ram_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(ram_pen)
                painter.drawArc(halo_rect, -45 * 16, ram_span)

            # Micro C / R labels when hovered for clean glanceability
            if self._hovered:
                lbl_font = QFont("Cascadia Mono", 6)
                lbl_font.setBold(True)
                painter.setFont(lbl_font)
                painter.setPen(QColor(COLORS.text_secondary))
                painter.drawText(QRectF(cx - halo_r - 12, cy - halo_r * 0.72, 14, 10), Qt.AlignmentFlag.AlignCenter, "C")
                painter.drawText(QRectF(cx + halo_r - 2, cy - halo_r * 0.72, 14, 10), Qt.AlignmentFlag.AlignCenter, "R")

        # ------------------------------------------------------------------
        # 3. Draining Pomodoro progress arc along the top crown when active
        # ------------------------------------------------------------------
        if self._focus_mode != "off" and self._focus_total > 0:
            prog = max(0.0, min(1.0, self._focus_remaining / self._focus_total))
            top_r = r + 13.0
            top_rect = QRectF(cx - top_r, cy - top_r, top_r * 2, top_r * 2)
            base_pen = QPen(QColor(130, 140, 158, 52), 2.4)
            base_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(base_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawArc(top_rect, 125 * 16, -70 * 16)

            f_col = QColor("#43DDF5" if self._focus_mode == "focus" else "#7EE8C9")
            if self._focus_paused:
                f_col.setAlpha(int(120 + 90 * pulse))
            f_pen = QPen(f_col, 2.8)
            f_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(f_pen)
            painter.drawArc(top_rect, 125 * 16, int(-70.0 * prog * 16))

        # ------------------------------------------------------------------
        # 4. Ambient metallic aura halo
        # ------------------------------------------------------------------
        aura_r = r * (1.30 + 0.14 * energy + (0.07 if self._hovered else 0.0))
        aura_rgb = (240, 113, 120) if is_err else (67, 221, 245)
        aura_alpha = int(34 + 68 * energy + 14 * pulse + (24 if self._hovered else 0))
        aura = QRadialGradient(QPointF(cx, cy), aura_r)
        aura.setColorAt(0.0, QColor(*aura_rgb, aura_alpha))
        aura.setColorAt(0.55, QColor(*aura_rgb, int(aura_alpha * 0.25)))
        aura.setColorAt(1.0, QColor(11, 17, 23, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(aura)
        painter.drawEllipse(QPointF(cx, cy), aura_r, aura_r)

        # ------------------------------------------------------------------
        # 5. Side acoustic ear-vanes (brushed steel hardware wings)
        # ------------------------------------------------------------------
        vane_push = 1.8 * energy + (0.8 if is_active else 0.0)
        vane_color = QColor("#43DDF5" if (is_active or self._hovered) else "#3B5668")
        if is_err:
            vane_color = QColor(COLORS.status_error)
        vane_grad = QLinearGradient(QPointF(cx, cy - 11), QPointF(cx, cy + 11))
        vane_grad.setColorAt(0.0, QColor("#2FA8BC" if is_active else "#2C3E4C"))
        vane_grad.setColorAt(0.5, QColor("#16212B"))
        vane_grad.setColorAt(1.0, QColor("#0B1117"))

        for side in (-1.0, 1.0):
            vx = cx + side * (r + 2.2 + vane_push)
            vane_rect = QRectF(vx - 3.4, cy - 10.5, 6.8, 21.0)
            painter.setBrush(vane_grad)
            painter.setPen(QPen(vane_color, 1.1))
            painter.drawRoundedRect(vane_rect, 3.0, 3.0)

            led_alpha = int(120 + 135 * (0.4 + 0.6 * energy if is_active else pulse * 0.35))
            led_col = QColor(COLORS.status_error if is_err else COLORS.accent)
            led_col.setAlpha(led_alpha)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(led_col)
            painter.drawRoundedRect(QRectF(vx - 0.85, cy - 5.5, 1.7, 11.0), 0.85, 0.85)

        # ------------------------------------------------------------------
        # 6. Outer micro-compass dial ring
        # ------------------------------------------------------------------
        dial_r = r + 4.8
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(self._angle_dial)
        for i in range(36):
            major = i % 9 == 0
            tick_len = 4.0 if major else 1.7
            alpha = 165 if major else 55
            if is_active and major:
                alpha = 235
            t_col = QColor(*((240, 113, 120, alpha) if is_err else (67, 221, 245, alpha)))
            painter.setPen(QPen(t_col, 1.3 if major else 0.8))
            painter.drawLine(QPointF(0, -dial_r), QPointF(0, -dial_r + tick_len))
            painter.rotate(10.0)
        painter.restore()

        # ------------------------------------------------------------------
        # 7. Sculpted anodized titanium chassis sphere
        # ------------------------------------------------------------------
        chassis = QRadialGradient(QPointF(cx - 10.5, cy - 12.5), r * 1.45)
        chassis.setColorAt(0.0, QColor("#233443"))
        chassis.setColorAt(0.32, QColor("#16212B"))
        chassis.setColorAt(0.75, QColor("#101820"))
        chassis.setColorAt(1.0, QColor("#0B1117"))
        painter.setBrush(chassis)
        rim_col = QColor("#43DDF5" if self._hovered else "#2F4454")
        if is_err:
            rim_col = QColor(COLORS.status_error)
        painter.setPen(QPen(rim_col, 1.5))
        painter.drawEllipse(QPointF(cx, cy), r, r)

        bevel_r = r - 2.5
        bevel_grad = QLinearGradient(QPointF(cx, cy - bevel_r), QPointF(cx, cy + bevel_r))
        bevel_grad.setColorAt(0.0, QColor(230, 235, 244, 110))
        bevel_grad.setColorAt(0.5, QColor(80, 88, 102, 40))
        bevel_grad.setColorAt(1.0, QColor(20, 24, 30, 120))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(bevel_grad, 1.0))
        painter.drawEllipse(QPointF(cx, cy), bevel_r, bevel_r)

        # ------------------------------------------------------------------
        # 8. Counter-rotating precision silver telemetry arcs + beacons
        # ------------------------------------------------------------------
        arc_r = r * 0.84
        arc_rect = QRectF(cx - arc_r, cy - arc_r, arc_r * 2, arc_r * 2)
        arc_col = QColor(COLORS.status_error if is_err else "#43DDF5")
        arc_col.setAlpha(int(145 + 95 * energy))
        arc_pen = QPen(arc_col, 1.8)
        arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(arc_pen)
        for offset in (0, 180):
            painter.drawArc(
                arc_rect,
                int((self._angle_outer + offset) * 16),
                int((58 + 20 * energy) * 16),
            )

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLORS.status_error if is_err else COLORS.text_primary))
        for offset in (0, 180):
            rad = math.radians(self._angle_inner + offset)
            painter.drawEllipse(QPointF(cx + math.cos(rad) * arc_r, cy - math.sin(rad) * arc_r), 1.9, 1.9)

        # ------------------------------------------------------------------
        # 9. Recessed smoked-glass OLED visor face + expressions
        # ------------------------------------------------------------------
        vw, vh = 45.0, 23.5
        visor_rect = QRectF(cx - vw / 2.0, cy - vh / 2.0, vw, vh)

        visor_bg = QLinearGradient(QPointF(cx, cy - vh / 2.0), QPointF(cx, cy + vh / 2.0))
        visor_bg.setColorAt(0.0, QColor("#040507"))
        visor_bg.setColorAt(0.65, QColor("#0B0D11"))
        visor_bg.setColorAt(1.0, QColor("#141820"))
        painter.setBrush(visor_bg)
        painter.setPen(QPen(QColor("#3C4350" if not is_err else COLORS.status_error), 1.1))
        painter.drawRoundedRect(visor_rect, 11.2, 11.2)

        visor_clip = QPainterPath()
        visor_clip.addRoundedRect(visor_rect.adjusted(1.0, 1.0, -1.0, -1.0), 10.2, 10.2)
        painter.save()
        painter.setClipPath(visor_clip)

        eye_cx = cx + self._look_x
        eye_cy = cy + self._look_y
        eye_color = QColor(COLORS.status_error if is_err else "#43DDF5")

        if self._is_blinking and self._state == "idle":
            painter.setPen(QPen(eye_color, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for ox in (-9.0, 9.0):
                painter.drawLine(QPointF(eye_cx + ox - 4.0, eye_cy), QPointF(eye_cx + ox + 4.0, eye_cy))
        elif self._state == "speaking":
            painter.setPen(Qt.PenStyle.NoPen)
            for idx in range(5):
                ox = (idx - 2) * 6.2
                env = 1.0 - abs(idx - 2) * 0.20
                bh = 3.5 + (10.0 + 5.5 * energy) * env * abs(math.sin(self._phase * 2.3 + idx * 0.95))
                bar_col = QColor(eye_color)
                bar_col.setAlpha(int(180 + 75 * env))
                painter.setBrush(bar_col)
                painter.drawRoundedRect(QRectF(cx + ox - 1.5, cy - bh / 2.0, 3.0, bh), 1.5, 1.5)
        elif self._state in ("thinking", "transcribing"):
            sweep_x = math.sin(self._phase * 1.45) * 14.0
            for trail_idx in range(3):
                tx = cx + sweep_x - trail_idx * 4.5 * (1.0 if math.cos(self._phase * 1.45) >= 0 else -1.0)
                alpha = int(245 - trail_idx * 80)
                r_dot = 3.9 - trail_idx * 0.9
                dot_col = QColor(eye_color)
                dot_col.setAlpha(max(40, alpha))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(dot_col)
                painter.drawRoundedRect(QRectF(tx - r_dot, cy - r_dot * 0.7, r_dot * 2.0, r_dot * 1.4), r_dot * 0.7, r_dot * 0.7)
        elif self._state == "listening":
            ring_r = 4.8 + 3.0 * energy
            painter.setBrush(QColor(235, 240, 248, 55))
            painter.setPen(QPen(eye_color, 1.8))
            painter.drawEllipse(QPointF(eye_cx, eye_cy), ring_r, ring_r)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(eye_color)
            painter.drawEllipse(QPointF(eye_cx, eye_cy), 2.2, 2.2)
        else:
            eye_h = 8.2 + 0.8 * pulse
            eye_w = 5.4
            for ox in (-9.0, 9.0):
                ex, ey = eye_cx + ox, eye_cy
                eg = QRadialGradient(QPointF(ex, ey), 7.2)
                eg.setColorAt(0.0, QColor(*aura_rgb, 90))
                eg.setColorAt(1.0, QColor(*aura_rgb, 0))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(eg)
                painter.drawEllipse(QPointF(ex, ey), 7.2, 7.2)
                painter.setBrush(eye_color)
                painter.drawRoundedRect(QRectF(ex - eye_w / 2.0, ey - eye_h / 2.0, eye_w, eye_h), 2.7, 2.7)

        # Diagonal smoked-glass reflection sheen
        sheen = QLinearGradient(QPointF(visor_rect.left(), visor_rect.top()), QPointF(visor_rect.center().x(), visor_rect.bottom()))
        sheen.setColorAt(0.0, QColor(255, 255, 255, 42))
        sheen.setColorAt(0.45, QColor(255, 255, 255, 10))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(sheen)
        painter.drawPolygon(
            QPolygonF(
                [
                    QPointF(visor_rect.left() - 2, visor_rect.top()),
                    QPointF(visor_rect.left() + 18, visor_rect.top()),
                    QPointF(visor_rect.left() + 6, visor_rect.bottom()),
                    QPointF(visor_rect.left() - 6, visor_rect.bottom()),
                ]
            )
        )
        painter.restore()

        # Subtle top specular studio rim highlight
        rim_highlight = QLinearGradient(QPointF(cx, cy - r), QPointF(cx, cy - 10))
        rim_highlight.setColorAt(0.0, QColor(255, 255, 255, 72 if self._hovered else 48))
        rim_highlight.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(rim_highlight)
        painter.drawEllipse(QRectF(cx - 19.0, cy - r + 2.5, 38.0, 11.0))

        # ------------------------------------------------------------------
        # 10. Crisp bottom Pomodoro countdown micro-pill (when timer running)
        # ------------------------------------------------------------------
        if self._focus_mode != "off":
            pill_w, pill_h = 56.0, 18.0
            pill_rect = QRectF(cx - pill_w / 2.0, h - pill_h - 2.0, pill_w, pill_h)
            pill_bg = QColor("#12161D")
            pill_border = QColor("#9CC4B5" if self._focus_mode == "break" else "#C8D0DC")
            painter.setBrush(pill_bg)
            painter.setPen(QPen(pill_border, 1.0))
            painter.drawRoundedRect(pill_rect, 9.0, 9.0)

            t_font = QFont("Cascadia Mono", 8)
            t_font.setBold(True)
            painter.setFont(t_font)
            painter.setPen(QColor(COLORS.text_primary))
            label = format_timer_mmss(self._focus_remaining)
            painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, label)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_global = event.globalPosition().toPoint()
            self._dragged = False
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._press_global is not None:
            if (event.globalPosition().toPoint() - self._press_global).manhattanLength() > 5:
                self._dragged = True
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if event.button() == Qt.MouseButton.LeftButton and self._press_global is not None:
            was_drag = self._dragged
            self._press_global = None
            if not was_drag:
                self.clicked.emit()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()
            event.accept()

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        self.context_menu_requested.emit(event.globalPos())


class _PetBubble(QWidget):
    """Frosted dark-graphite speech pill with pointer tail hovering above the bot."""

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 12)
        self._label = QLabel("")
        self._label.setWordWrap(True)
        self._label.setMaximumWidth(270)
        self._label.setStyleSheet(
            f"QLabel {{ background-color: transparent; color: {COLORS.text_primary}; padding: 8px 12px; font-size: 12px; }}"
        )
        layout.addWidget(self._label)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(4.0, 2.0, self.width() - 8.0, self.height() - 12.0)
        mid_x = rect.center().x()
        path = QPainterPath()
        path.addRoundedRect(rect, 11.0, 11.0)
        tail = QPainterPath()
        tail.moveTo(mid_x - 6.0, rect.bottom() - 1.0)
        tail.lineTo(mid_x, rect.bottom() + 7.0)
        tail.lineTo(mid_x + 6.0, rect.bottom() - 1.0)
        tail.closeSubpath()

        painter.setBrush(QColor(16, 24, 32, 244))
        painter.setPen(QPen(QColor("#263541"), 1.1))
        painter.drawPath(path.united(tail))

    def show_above(self, anchor_widget: QWidget, text: str, duration_ms: int = 4400) -> None:
        clean = " ".join(text.strip().split())
        if not clean:
            return
        if len(clean) > 135:
            clean = clean[:132] + "..."
        self._label.setText(clean)
        self.adjustSize()

        top_left = anchor_widget.mapToGlobal(QPoint(0, 0))
        x = top_left.x() + (anchor_widget.width() - self.width()) // 2
        y = top_left.y() - self.height() + 4
        screen = anchor_widget.screen()
        if screen is not None:
            geo = screen.availableGeometry()
            x = max(geo.left() + 8, min(geo.right() - self.width() - 8, x))
            y = max(geo.top() + 8, y)
        self.move(x, y)
        self.show()
        self.raise_()
        self._hide_timer.start(duration_ms)


class FloatingAssistantWindow(QWidget):
    """Draggable PC Bot companion with CPU/RAM halo, Pomodoro timer & idle quotes."""

    send_message_requested = Signal(str)
    voice_toggle_requested = Signal()
    mute_toggle_requested = Signal()
    stop_speaking_requested = Signal()
    expand_dashboard_requested = Signal()
    hide_requested = Signal()
    focus_timer_completed = Signal(str)  # emits completed phase ("focus" or "break")

    def __init__(self, assistant_name: str = "ASHBORN", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._assistant_name = assistant_name
        self._drag_offset: QPoint | None = None
        self._expanded = False
        self._roaming_enabled = True
        self._idle_quotes_enabled = True
        self._roam_dir = -1
        self._roam_pause_ticks = 0
        self._state = "idle"

        # Telemetry cache for context-aware idle quotes
        self._cpu_pct = 0.0
        self._ram_pct = 0.0
        self._batt_pct: float | None = None

        # Built-in Pomodoro state
        self._focus_mode = "off"  # "off" | "focus" | "break"
        self._focus_remaining = 0
        self._focus_total = 0
        self._focus_paused = False

        self.setWindowTitle(f"{assistant_name} Companion")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        self._bubble = _PetBubble()

        self._outer = QHBoxLayout(self)
        self._outer.setContentsMargins(0, 0, 0, 0)
        self._outer.setSpacing(8)

        # --- Sculpted PC Bot ---
        self.hud = PetOrbWidget()
        self.hud.clicked.connect(self.toggle_expanded)
        self.hud.double_clicked.connect(self.expand_dashboard_requested.emit)
        self.hud.context_menu_requested.connect(self._show_pet_menu)

        # --- Executive Glassmorphic Command Dock ---
        self.shell = QFrame()
        self.shell.setObjectName("floatingShell")
        self.shell.setFixedSize(_DOCK_WIDTH, _DOCK_HEIGHT)
        self.shell.setStyleSheet(
            """
            QFrame#floatingShell {
                background-color: qlineargradient(
                    x1: 0, y1: 0, x2: 0, y2: 1,
                    stop: 0 #16212B,
                    stop: 1 #101820
                );
                border: 1px solid #263541;
                border-radius: 16px;
            }
            """
        )

        shell_layout = QVBoxLayout(self.shell)
        shell_layout.setContentsMargins(16, 12, 16, 12)
        shell_layout.setSpacing(8)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)

        self.status_dot = QLabel("●")
        self.status_dot.setStyleSheet(
            f"color: {COLORS.text_primary}; font-size: 9px; border: none; background: transparent;"
        )

        self.title_label = QLabel(f"{assistant_name}  ·  STANDBY")
        self.title_label.setStyleSheet(
            f"color: {COLORS.text_primary}; font-family: {FONT_FAMILY_MONO}; "
            "font-size: 10px; font-weight: 600; letter-spacing: 0.8px; border: none; background: transparent;"
        )

        self.timer_badge = QLabel("")
        self.timer_badge.setVisible(False)
        self.timer_badge.setStyleSheet(
            f"color: {COLORS.text_silver}; font-family: {FONT_FAMILY_MONO}; font-size: 9px; "
            "background-color: #11151C; border: 1px solid #3A4250; border-radius: 6px; padding: 1px 5px;"
        )

        title_row.addWidget(self.status_dot)
        title_row.addWidget(self.title_label)
        title_row.addWidget(self.timer_badge)
        title_row.addStretch()

        self.expand_btn = QPushButton("Dashboard")
        self.expand_btn.setObjectName("ghostButton")
        self.expand_btn.setStyleSheet("padding: 3px 8px; font-size: 11px;")
        self.expand_btn.clicked.connect(self.expand_dashboard_requested.emit)

        self.collapse_btn = QPushButton("Bot")
        self.collapse_btn.setObjectName("ghostButton")
        self.collapse_btn.setStyleSheet("padding: 3px 8px; font-size: 11px;")
        self.collapse_btn.setToolTip("Collapse to floating PC bot")
        self.collapse_btn.clicked.connect(lambda: self.set_expanded(False))

        self.hide_btn = QPushButton("—")
        self.hide_btn.setObjectName("ghostButton")
        self.hide_btn.setFixedWidth(26)
        self.hide_btn.setStyleSheet("padding: 3px 4px; font-size: 12px;")
        self.hide_btn.setToolTip("Hide to system tray")
        self.hide_btn.clicked.connect(self._hide_all)

        title_row.addWidget(self.expand_btn)
        title_row.addWidget(self.collapse_btn)
        title_row.addWidget(self.hide_btn)
        shell_layout.addLayout(title_row)

        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet("background-color: #262C36; border: none;")
        shell_layout.addWidget(divider)

        self.preview_label = QLabel("Ready for your command, sir.")
        self.preview_label.setWordWrap(True)
        self.preview_label.setMaximumHeight(46)
        self.preview_label.setStyleSheet(
            f"color: {COLORS.text_silver}; font-size: 12px; border: none; background: transparent;"
        )
        shell_layout.addWidget(self.preview_label, stretch=1)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(6)

        self.input_box = QLineEdit()
        self.input_box.setPlaceholderText("Ask or command ASHBORN...")
        self.input_box.setStyleSheet(
            f"""
            QLineEdit {{
                background-color: #0B1117;
                color: {COLORS.text_primary};
                border: 1px solid #263541;
                border-radius: 8px;
                padding: 7px 10px;
                font-size: 12px;
            }}
            QLineEdit:focus {{ border-color: #43DDF5; }}
            """
        )
        self.input_box.returnPressed.connect(self._on_send)

        self.voice_btn = QPushButton("Mic")
        self.voice_btn.setFixedWidth(50)
        self.voice_btn.setStyleSheet("padding: 6px 4px; font-size: 11px; border-radius: 7px;")
        self.voice_btn.clicked.connect(self.voice_toggle_requested.emit)

        self.mute_btn = QPushButton("Mute")
        self.mute_btn.setFixedWidth(54)
        self.mute_btn.setStyleSheet("padding: 6px 4px; font-size: 11px; border-radius: 7px;")
        self.mute_btn.clicked.connect(self.mute_toggle_requested.emit)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setFixedWidth(48)
        self.stop_btn.setStyleSheet("padding: 6px 4px; font-size: 11px; border-radius: 7px;")
        self.stop_btn.clicked.connect(self.stop_speaking_requested.emit)

        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("primaryButton")
        self.send_btn.setFixedWidth(54)
        self.send_btn.setStyleSheet("padding: 6px 8px; font-size: 11px; border-radius: 7px;")
        self.send_btn.clicked.connect(self._on_send)

        ctrl_row.addWidget(self.input_box, stretch=1)
        ctrl_row.addWidget(self.voice_btn)
        ctrl_row.addWidget(self.mute_btn)
        ctrl_row.addWidget(self.stop_btn)
        ctrl_row.addWidget(self.send_btn)
        shell_layout.addLayout(ctrl_row)

        self._outer.addWidget(self.shell)
        self._outer.addWidget(self.hud)

        self.set_expanded(False)

        # Gentle taskbar roaming timer
        self._roam_timer = QTimer(self)
        self._roam_timer.setInterval(55)
        self._roam_timer.timeout.connect(self._roam_step)
        self._roam_timer.start()

        # Pomodoro 1-second tick timer
        self._focus_timer = QTimer(self)
        self._focus_timer.setInterval(1000)
        self._focus_timer.timeout.connect(self._tick_focus_timer)

        # Periodic idle personality quote timer (every 55s when peaceful & idle)
        self._quote_timer = QTimer(self)
        self._quote_timer.setInterval(55000)
        self._quote_timer.timeout.connect(self._maybe_show_idle_quote)
        self._quote_timer.start()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def is_expanded(self) -> bool:
        return self._expanded

    @property
    def roaming_enabled(self) -> bool:
        return self._roaming_enabled

    @property
    def idle_quotes_enabled(self) -> bool:
        return self._idle_quotes_enabled

    @property
    def focus_mode(self) -> str:
        return self._focus_mode

    @property
    def focus_remaining(self) -> int:
        return self._focus_remaining

    @property
    def focus_paused(self) -> bool:
        return self._focus_paused

    def set_roaming_enabled(self, enabled: bool) -> None:
        self._roaming_enabled = bool(enabled)

    def set_idle_quotes_enabled(self, enabled: bool) -> None:
        self._idle_quotes_enabled = bool(enabled)

    def set_halo_enabled(self, enabled: bool) -> None:
        self.hud.set_halo_enabled(enabled)

    def update_telemetry(
        self,
        cpu_percent: float,
        ram_percent: float,
        battery_percent: float | None = None,
    ) -> None:
        self._cpu_pct = max(0.0, min(100.0, float(cpu_percent)))
        self._ram_pct = max(0.0, min(100.0, float(ram_percent)))
        self._batt_pct = battery_percent
        self.hud.set_telemetry_levels(self._cpu_pct, self._ram_pct)

    # ------------------------------------------------------------------
    # Pomodoro Focus Timer API
    # ------------------------------------------------------------------

    def start_focus_timer(self, minutes: int = 25, *, mode: str = "focus") -> None:
        total = max(1, int(minutes)) * 60
        self._focus_mode = "break" if mode == "break" else "focus"
        self._focus_total = total
        self._focus_remaining = total
        self._focus_paused = False
        self._sync_focus_ui()
        if not self._focus_timer.isActive():
            self._focus_timer.start()
        label = "Focus" if self._focus_mode == "focus" else "Break"
        self.set_preview_text(f"{label} timer started: {minutes} min.")

    def toggle_pause_focus_timer(self) -> bool:
        if self._focus_mode == "off":
            return False
        self._focus_paused = not self._focus_paused
        self._sync_focus_ui()
        return self._focus_paused

    def stop_focus_timer(self) -> None:
        self._focus_timer.stop()
        self._focus_mode = "off"
        self._focus_remaining = 0
        self._focus_total = 0
        self._focus_paused = False
        self._sync_focus_ui()

    def _tick_focus_timer(self) -> None:
        if self._focus_mode == "off" or self._focus_paused:
            return
        self._focus_remaining = max(0, self._focus_remaining - 1)
        self._sync_focus_ui()
        if self._focus_remaining == 0:
            completed = self._focus_mode
            self._focus_timer.stop()
            self._focus_mode = "off"
            self._focus_total = 0
            self._sync_focus_ui()
            self.focus_timer_completed.emit(completed)

    def _sync_focus_ui(self) -> None:
        self.hud.set_focus_display(
            self._focus_mode,
            self._focus_remaining,
            self._focus_total,
            paused=self._focus_paused,
        )
        if self._focus_mode == "off":
            self.timer_badge.setVisible(False)
            self.timer_badge.setText("")
        else:
            prefix = "BREAK" if self._focus_mode == "break" else "FOCUS"
            suffix = " ‖" if self._focus_paused else ""
            self.timer_badge.setText(f"{prefix} {format_timer_mmss(self._focus_remaining)}{suffix}")
            self.timer_badge.setVisible(True)

    # ------------------------------------------------------------------
    # Idle personality quotes
    # ------------------------------------------------------------------

    def _maybe_show_idle_quote(self) -> None:
        if (
            not self._idle_quotes_enabled
            or not self.isVisible()
            or self._expanded
            or self._state != "idle"
            or self._drag_offset is not None
            or self.hud.is_hovered
            or self._focus_mode == "focus"
        ):
            return
        quote = pick_idle_quote(
            cpu_percent=self._cpu_pct,
            ram_percent=self._ram_pct,
            battery_percent=self._batt_pct,
        )
        self._bubble.show_above(self.hud, quote, duration_ms=4600)

    def stop_all_timers(self) -> None:
        self.hud.stop_animation()
        self._roam_timer.stop()
        self._focus_timer.stop()
        self._quote_timer.stop()

    # ------------------------------------------------------------------
    # Window state & controls
    # ------------------------------------------------------------------

    def toggle_expanded(self) -> None:
        self.set_expanded(not self._expanded)

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self._bubble.hide()
        self.shell.setVisible(self._expanded)
        if self._expanded:
            self.setFixedSize(_DOCK_WIDTH + _BOT_SIZE + 8, _DOCK_HEIGHT)
            self._clamp_to_screen()
            self.input_box.setFocus()
        else:
            right_edge = self.x() + self.width()
            bottom_edge = self.y() + self.height()
            self.setFixedSize(_BOT_SIZE, _BOT_SIZE)
            if self.isVisible():
                self.move(right_edge - _BOT_SIZE, bottom_edge - _BOT_SIZE)
                self._clamp_to_screen()

    def show_near_corner(self) -> None:
        screen = self.screen()
        if screen is not None:
            geo = screen.availableGeometry()
            self.move(geo.right() - self.width() - 28, geo.bottom() - self.height() - 10)
        self.show()
        self.raise_()
        self.activateWindow()

    def set_assistant_state(self, state: str, caption: str | None = None) -> None:
        self._state = state.strip().lower()
        self.hud.set_state(self._state)
        self.title_label.setText(f"{self._assistant_name}  ·  {self._state.upper()}")
        dot_color = COLORS.status_error if self._state == "error" else (
            COLORS.text_primary if self._state != "idle" else COLORS.text_secondary
        )
        self.status_dot.setStyleSheet(
            f"color: {dot_color}; font-size: 9px; border: none; background: transparent;"
        )
        self.voice_btn.setText("Stop" if self._state == "listening" else "Mic")
        self.send_btn.setEnabled(self._state not in ("thinking", "transcribing"))
        if caption:
            self.set_preview_text(caption)

    def set_audio_level(self, level: float) -> None:
        self.hud.set_level(level)

    def set_preview_text(self, text: str) -> None:
        compact = " ".join(text.strip().split())
        if len(compact) > 125:
            compact = compact[:122] + "..."
        self.preview_label.setText(compact or "Ready.")
        if self.isVisible() and not self._expanded and compact:
            self._bubble.show_above(self.hud, compact)

    def set_muted_ui(self, muted: bool) -> None:
        self.mute_btn.setText("Unmute" if muted else "Mute")

    def hideEvent(self, event) -> None:  # noqa: N802
        self._bubble.hide()
        super().hideEvent(event)

    # ------------------------------------------------------------------
    # Gentle edge roaming & drag behavior
    # ------------------------------------------------------------------

    def _roam_step(self) -> None:
        if (
            not self._roaming_enabled
            or not self.isVisible()
            or self._expanded
            or self._drag_offset is not None
            or self.hud.is_hovered
            or self._state != "idle"
        ):
            return

        if self._roam_pause_ticks > 0:
            self._roam_pause_ticks -= 1
            return

        screen = self.screen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        if self.y() < geo.bottom() - self.height() - 90:
            return

        new_x = self.x() + self._roam_dir
        if new_x <= geo.left() + 18:
            new_x = geo.left() + 18
            self._roam_dir = 1
            self._roam_pause_ticks = 95
        elif new_x >= geo.right() - self.width() - 18:
            new_x = geo.right() - self.width() - 18
            self._roam_dir = -1
            self._roam_pause_ticks = 95
        elif random.random() < 0.004:
            self._roam_pause_ticks = random.randint(45, 130)

        self.move(new_x, self.y())

    def _clamp_to_screen(self) -> None:
        screen = self.screen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        x = max(geo.left() + 8, min(geo.right() - self.width() - 8, self.x()))
        y = max(geo.top() + 8, min(geo.bottom() - self.height() - 8, self.y()))
        self.move(x, y)

    def _show_pet_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        toggle_chat = menu.addAction("Close Command Dock" if self._expanded else "Open Command Dock")
        toggle_chat.triggered.connect(self.toggle_expanded)

        mic_act = menu.addAction("Voice Command (Mic)")
        mic_act.triggered.connect(self.voice_toggle_requested.emit)

        dash_act = menu.addAction("Open Full Dashboard")
        dash_act.triggered.connect(self.expand_dashboard_requested.emit)

        menu.addSeparator()
        focus_menu = menu.addMenu("Focus Timer (Pomodoro)")
        focus_menu.addAction("Start 25m Focus").triggered.connect(lambda: self.start_focus_timer(25, mode="focus"))
        focus_menu.addAction("Start 50m Deep Work").triggered.connect(lambda: self.start_focus_timer(50, mode="focus"))
        focus_menu.addAction("Start 5m Break").triggered.connect(lambda: self.start_focus_timer(5, mode="break"))
        if self._focus_mode != "off":
            focus_menu.addSeparator()
            pause_lbl = "Resume Timer" if self._focus_paused else "Pause Timer"
            focus_menu.addAction(pause_lbl).triggered.connect(self.toggle_pause_focus_timer)
            focus_menu.addAction("Stop Timer").triggered.connect(self.stop_focus_timer)

        menu.addSeparator()
        roam_act = menu.addAction("Roam Taskbar Edge")
        roam_act.setCheckable(True)
        roam_act.setChecked(self._roaming_enabled)
        roam_act.triggered.connect(self.set_roaming_enabled)

        halo_act = menu.addAction("CPU / RAM Halo Ring")
        halo_act.setCheckable(True)
        halo_act.setChecked(self.hud.halo_enabled)
        halo_act.triggered.connect(self.set_halo_enabled)

        quotes_act = menu.addAction("Idle Personality Quotes")
        quotes_act.setCheckable(True)
        quotes_act.setChecked(self._idle_quotes_enabled)
        quotes_act.triggered.connect(self.set_idle_quotes_enabled)

        menu.addSeparator()
        hide_act = menu.addAction("Hide to Tray")
        hide_act.triggered.connect(self._hide_all)
        menu.exec(global_pos)

    def _hide_all(self) -> None:
        self._bubble.hide()
        self.hide_requested.emit()

    def _on_send(self) -> None:
        text = self.input_box.text().strip()
        if not text:
            return
        self.input_box.clear()
        self.send_message_requested.emit(text)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._bubble.hide()
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_offset is not None:
            self._drag_offset = None
            self._clamp_to_screen()
        super().mouseReleaseEvent(event)
