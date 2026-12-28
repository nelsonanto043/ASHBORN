"""Automated tests for ASHBORN Stage 4: voice engine gating, mute, and stop."""

from __future__ import annotations

import threading

from core.voice import VoiceEngine


def test_voice_listen_once_with_mock_backends() -> None:
    states: list[str] = []
    levels: list[float] = []

    def fake_recorder(_max_s: float, _stop: threading.Event, lvl_cb) -> bytes:
        if lvl_cb:
            lvl_cb(0.6)
        return b"\x00\x01" * 1600

    engine = VoiceEngine(
        recorder_backend=fake_recorder,
        stt_backend=lambda _pcm, _sr: "  Open diagnostics  ",
    )

    res = engine.listen_once(level_callback=levels.append, state_callback=states.append)
    assert res.ok is True
    assert res.text == "Open diagnostics"
    assert "listening" in states
    assert "transcribing" in states
    assert states[-1] == "idle"
    assert 0.6 in levels
    assert levels[-1] == 0.0


def test_voice_disabled_and_mic_failure_handled_safely() -> None:
    disabled = VoiceEngine(enabled=False)
    res = disabled.listen_once()
    assert res.ok is False
    assert "disabled" in (res.error or "").lower()

    def broken_mic(_max_s: float, _stop: threading.Event, _lvl_cb) -> bytes:
        raise RuntimeError("No input device")

    broken = VoiceEngine(recorder_backend=broken_mic)
    err = broken.listen_once()
    assert err.ok is False
    assert "unavailable" in (err.error or "").lower()
    assert broken.state == "idle"


def test_voice_mute_and_stop_speaking() -> None:
    spoken: list[str] = []

    def fake_tts(text: str, _rate: int, _vol: float, stop_event: threading.Event) -> None:
        if not stop_event.is_set():
            spoken.append(text)

    engine = VoiceEngine(tts_backend=fake_tts)
    assert engine.speak("Systems online.") is True
    assert spoken == ["Systems online."]

    # Mute blocks playback completely.
    assert engine.toggle_mute() is True
    assert engine.speak("Should not speak.") is False
    assert spoken == ["Systems online."]

    # Unmute restores playback.
    assert engine.toggle_mute() is False
    assert engine.speak("Back online.") is True
    assert spoken == ["Systems online.", "Back online."]
