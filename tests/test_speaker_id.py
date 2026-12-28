"""Automated tests for ASHBORN offline Speaker Verification ('Only My Voice')."""

from __future__ import annotations

import threading
from pathlib import Path

import numpy as np

from core.speaker_id import SpeakerVerifier
from core.voice import VoiceEngine
from core.wakeword import WakeWordListener


def _synth_voice(f0_hz: float, *, duration_s: float = 1.6, sample_rate: int = 16000, brightness: float = 0.5) -> bytes:
    """Synthesize a simple harmonic formant-like speech proxy for deterministic tests."""
    t = np.linspace(0, duration_s, int(sample_rate * duration_s), endpoint=False)
    envelope = 0.65 + 0.35 * np.sin(2 * np.pi * 4.0 * t)
    sig = (
        0.55 * np.sin(2 * np.pi * f0_hz * t)
        + 0.30 * brightness * np.sin(2 * np.pi * f0_hz * 2.0 * t)
        + 0.22 * brightness * np.sin(2 * np.pi * f0_hz * 3.0 * t)
        + 0.14 * (1.0 - brightness * 0.5) * np.sin(2 * np.pi * f0_hz * 5.0 * t)
    ) * envelope
    pcm = np.clip(sig * 12000.0, -32767, 32767).astype(np.int16)
    return pcm.tobytes()


def test_speaker_verifier_enrolls_matches_owner_and_rejects_other(tmp_path: Path) -> None:
    profile = tmp_path / "voiceprint.json"
    verifier = SpeakerVerifier(profile, enabled=True, sensitivity="balanced")

    # Disabled or unenrolled never locks out the user.
    owner_clip = _synth_voice(125.0, brightness=0.35)
    assert verifier.verify_pcm(owner_clip).accepted is True

    ok, msg = verifier.enroll_from_pcm_samples(
        [
            _synth_voice(125.0, brightness=0.35),
            _synth_voice(128.0, brightness=0.38),
            _synth_voice(122.0, brightness=0.33),
        ]
    )
    assert ok is True
    assert "3 samples" in msg
    assert verifier.is_enrolled is True
    assert profile.exists()

    # Reload from disk and verify owner passes.
    reloaded = SpeakerVerifier(profile, enabled=True, sensitivity="balanced")
    owner_check = reloaded.verify_pcm(_synth_voice(126.0, brightness=0.36))
    assert owner_check.accepted is True
    assert owner_check.score >= reloaded.threshold

    # Distinct speaker (higher pitch + brighter timbre) is rejected.
    other_check = reloaded.verify_pcm(_synth_voice(260.0, brightness=0.95))
    assert other_check.accepted is False
    assert other_check.score < reloaded.threshold

    # Clear removes profile cleanly.
    assert reloaded.clear() is True
    assert reloaded.is_enrolled is False
    assert not profile.exists()


def test_voice_engine_and_wakeword_gate_non_owner(tmp_path: Path) -> None:
    profile = tmp_path / "vp.json"
    verifier = SpeakerVerifier(profile, enabled=True, sensitivity="balanced")
    verifier.enroll_from_pcm_samples([_synth_voice(120.0, brightness=0.3), _synth_voice(124.0, brightness=0.32)])

    stt_called: list[bool] = []
    engine = VoiceEngine(
        speaker_verifier=verifier,
        recorder_backend=lambda _m, _e, _c: _synth_voice(270.0, brightness=0.95),
        stt_backend=lambda _pcm, _sr: (stt_called.append(True) or "delete everything"),
    )
    res = engine.listen_once()
    assert res.ok is False
    assert "enrolled owner" in (res.error or "").lower()
    assert stt_called == []  # Non-owner audio never even reached STT.

    # Wake word silently drops non-owner "ARISE".
    woken: list[str] = []
    listener = WakeWordListener(speaker_verifier=verifier, on_wake=woken.append)
    listener._handle_text("arise", _synth_voice(270.0, brightness=0.95))
    assert woken == []

    # Owner "ARISE" wakes cleanly!
    listener._handle_text("arise", _synth_voice(122.0, brightness=0.31))
    assert woken == ["default"]
