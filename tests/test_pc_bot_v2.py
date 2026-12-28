"""Automated tests for ASHBORN PC Bot upgrades: CPU/RAM halo, quotes, Pomodoro timer."""

from __future__ import annotations

import os
import random

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from interface.floating import FloatingAssistantWindow, format_timer_mmss, pick_idle_quote
from interface.theme import build_stylesheet


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        app.setStyleSheet(build_stylesheet())
    return app  # type: ignore[return-value]


def test_idle_quote_context_awareness() -> None:
    rng = random.Random(42)
    low_batt = pick_idle_quote(battery_percent=18.0, rng=rng)
    assert "18%" in low_batt

    high_ram = pick_idle_quote(ram_percent=91.0, rng=rng)
    assert "91%" in high_ram

    high_cpu = pick_idle_quote(cpu_percent=88.0, rng=rng)
    assert "88%" in high_cpu

    late_night = pick_idle_quote(hour=23, rng=rng)
    assert "late shift" in late_night.lower()

    normal = pick_idle_quote(cpu_percent=12.0, ram_percent=42.0, battery_percent=80.0, hour=14, rng=rng)
    assert isinstance(normal, str) and len(normal) > 10


def test_format_timer_mmss() -> None:
    assert format_timer_mmss(0) == "00:00"
    assert format_timer_mmss(65) == "01:05"
    assert format_timer_mmss(1500) == "25:00"
    assert format_timer_mmss(-5) == "00:00"


def test_pc_bot_halo_and_pomodoro_lifecycle() -> None:
    _ensure_qapp()
    bot = FloatingAssistantWindow("ASHBORN")
    bot.update_telemetry(cpu_percent=150.0, ram_percent=-10.0, battery_percent=60.0)
    assert bot.hud._cpu_target == 100.0
    assert bot.hud._ram_target == 0.0

    # Toggle halo & quotes
    bot.set_halo_enabled(False)
    assert bot.hud.halo_enabled is False
    bot.set_halo_enabled(True)
    assert bot.hud.halo_enabled is True
    bot.set_idle_quotes_enabled(False)
    assert bot.idle_quotes_enabled is False

    # Pomodoro start -> tick -> pause -> resume -> complete
    completed: list[str] = []
    bot.focus_timer_completed.connect(completed.append)

    bot.start_focus_timer(25, mode="focus")
    assert bot.focus_mode == "focus"
    assert bot.focus_remaining == 1500
    bot.hud.repaint()

    bot._tick_focus_timer()
    assert bot.focus_remaining == 1499

    assert bot.toggle_pause_focus_timer() is True
    bot._tick_focus_timer()
    assert bot.focus_remaining == 1499  # paused: does not tick

    assert bot.toggle_pause_focus_timer() is False
    bot._focus_remaining = 1
    bot._tick_focus_timer()
    assert bot.focus_mode == "off"
    assert completed == ["focus"]

    bot.stop_all_timers()
    bot.close()
