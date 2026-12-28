"""Offscreen PySide6 smoke tests for ASHBORN Stage 5 & 6 interfaces."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from core.config import Settings
from interface.dashboard import DashboardWindow
from interface.floating import FloatingAssistantWindow
from interface.hud import AshbornHUD, WaveformWidget
from interface.theme import build_stylesheet
from interface.widgets import MetricCard
from system.diagnostics import get_system_snapshot
from system.windows import list_approved_apps


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        app.setStyleSheet(build_stylesheet())
    return app  # type: ignore[return-value]


def test_hud_and_waveform_states() -> None:
    _ensure_qapp()
    hud = AshbornHUD(assistant_name="ASHBORN")
    for state in ("idle", "listening", "transcribing", "thinking", "speaking", "error"):
        hud.set_state(state)
        hud.set_level(0.5)
        hud.repaint()
    assert hud.state == "error"
    hud.stop_animation()

    compact = AshbornHUD(compact=True)
    compact.set_state("speaking")
    compact.repaint()
    compact.stop_animation()

    wave = WaveformWidget()
    wave.set_active(True)
    wave.set_level(0.75)
    wave.repaint()
    wave.stop_animation()


def test_dashboard_and_floating_initialize_and_update() -> None:
    _ensure_qapp()
    settings = Settings(gemini_api_key="")
    apps = list_approved_apps()

    dash = DashboardWindow(settings, apps)
    dash.update_telemetry(get_system_snapshot())
    dash.append_message("user", "Status report")
    dash.append_message("assistant", "All systems nominal, sir.")
    dash.set_assistant_state("thinking")
    dash.set_muted_ui(True)
    dash.repaint()
    dash.hud.stop_animation()
    dash.waveform.stop_animation()
    dash.close()

    floating = FloatingAssistantWindow("ASHBORN")
    assert floating.is_expanded is False
    assert floating.roaming_enabled is True
    for st in ("idle", "listening", "thinking", "speaking", "error"):
        floating.set_assistant_state(st, f"State: {st}")
        floating.set_audio_level(0.4)
        floating.hud.repaint()
    floating.set_expanded(True)
    assert floating.is_expanded is True
    floating.set_muted_ui(True)
    floating.repaint()
    floating.set_expanded(False)
    floating.set_roaming_enabled(False)
    assert floating.roaming_enabled is False
    floating.hud.stop_animation()
    floating._roam_timer.stop()
    floating.close()

    card = MetricCard("CPU")
    card.update_metric("42%", "8 cores", 42.0)
    card.close()
