"""User-controlled Voice Engine (STT + Neural Edge-TTS / Offline SAPI5) for ASHBORN.

Privacy guarantee:
- The microphone is NEVER opened continuously or in the background.
- Recording starts only when explicitly triggered by a user button press
  and ends automatically after silence or `max_seconds` (or manual stop).
- Neural TTS (`edge-tts`, e.g., British JARVIS-style `en-GB-RyanNeural`) plays
  natively on Windows via WinMM MCI with automatic fallback to offline `pyttsx3`.
- Supports instant mute and stop-speaking controls.
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import math
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger("ashborn.voice")

SAMPLE_RATE = 16000
CHANNELS = 1
CHUNK_SECONDS = 0.1

VOICE_PRESETS: dict[str, str] = {
    "en-GB-RyanNeural": "Ryan (British JARVIS — Neural)",
    "en-US-GuyNeural": "Guy (American — Neural)",
    "en-GB-SoniaNeural": "Sonia (British Female — Neural)",
    "offline": "Offline (Windows SAPI5)",
}
DEFAULT_VOICE_PRESET = "en-GB-RyanNeural"


@dataclass(frozen=True)
class VoiceResult:
    """Result from a single user-triggered speech recognition session."""

    ok: bool
    text: str
    error: str | None = None


LevelCallback = Callable[[float], None]
StateCallback = Callable[[str], None]


def _mci_send(command: str) -> tuple[int, str]:
    buf = ctypes.create_unicode_buffer(256)
    err = ctypes.windll.winmm.mciSendStringW(command, buf, len(buf), None)
    return int(err), buf.value


class VoiceEngine:
    """Thread-safe voice engine with explicit capture gating, mute, and stop."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        tts_rate: int = 185,
        tts_volume: float = 0.9,
        voice_preset: str = DEFAULT_VOICE_PRESET,
        speaker_verifier: Any | None = None,
        stt_backend: Callable[[bytes, int], str] | None = None,
        tts_backend: Callable[[str, int, float, threading.Event], None] | None = None,
        recorder_backend: Callable[[float, threading.Event, LevelCallback | None], bytes] | None = None,
    ) -> None:
        self._enabled = bool(enabled)
        self._muted = False
        self._tts_rate = max(80, min(350, int(tts_rate)))
        self._tts_volume = max(0.0, min(1.0, float(tts_volume)))
        self._voice_preset = voice_preset if voice_preset in VOICE_PRESETS else DEFAULT_VOICE_PRESET
        self._speaker_verifier = speaker_verifier

        self._stt_backend = stt_backend
        self._tts_backend = tts_backend
        self._recorder_backend = recorder_backend

        self._state = "idle"
        self._state_lock = threading.Lock()
        self._stop_listen_event = threading.Event()
        self._stop_speak_event = threading.Event()
        self._tts_engine_ref: Any | None = None
        self._mci_active = False
        self._tts_lock = threading.Lock()

    # ------------------------------------------------------------------
    # State & controls
    # ------------------------------------------------------------------

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def muted(self) -> bool:
        return self._muted

    @property
    def voice_preset(self) -> str:
        return self._voice_preset

    @property
    def state(self) -> str:
        with self._state_lock:
            return self._state

    def set_voice_preset(self, preset: str) -> str:
        self._voice_preset = preset if preset in VOICE_PRESETS else DEFAULT_VOICE_PRESET
        return self._voice_preset

    def _set_state(self, new_state: str, callback: StateCallback | None = None) -> None:
        with self._state_lock:
            self._state = new_state
        if callback is not None:
            callback(new_state)

    def set_enabled(self, value: bool) -> None:
        self._enabled = bool(value)
        if not self._enabled:
            self.stop_listening()
            self.stop_speaking()

    def set_muted(self, muted: bool) -> None:
        self._muted = bool(muted)
        if self._muted:
            self.stop_speaking()

    def toggle_mute(self) -> bool:
        self.set_muted(not self._muted)
        return self._muted

    def stop_listening(self) -> None:
        """Request early stop of the active microphone capture."""
        self._stop_listen_event.set()

    def stop_speaking(self) -> None:
        """Interrupt active neural or offline TTS playback without blocking the UI.

        Note: WinMM MCI aliases are thread-affine on Windows, so MCI playback
        is stopped and closed by the owning `_speak_edge_tts` thread as soon as
        `_stop_speak_event` is set (polled every 30ms).
        """
        self._stop_speak_event.set()
        with self._tts_lock:
            engine = self._tts_engine_ref
        if engine is not None:
            try:
                engine.stop()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Speech-to-Text (explicit user-triggered only)
    # ------------------------------------------------------------------

    def _record_pcm_default(
        self,
        max_seconds: float,
        stop_event: threading.Event,
        level_callback: LevelCallback | None,
    ) -> bytes:
        import numpy as np
        import sounddevice as sd

        frames: list[bytes] = []
        chunk_frames = int(SAMPLE_RATE * CHUNK_SECONDS)
        deadline = time.monotonic() + max(1.0, min(20.0, max_seconds))
        speech_started = False
        silence_chunks = 0
        speech_threshold = 0.018

        with sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype="int16",
            blocksize=chunk_frames,
        ) as stream:
            while not stop_event.is_set() and time.monotonic() < deadline:
                data, _overflow = stream.read(chunk_frames)
                frames.append(data.tobytes())

                samples = data.astype(np.float32) / 32768.0
                rms = float(np.sqrt(np.mean(samples * samples)))
                level = min(1.0, rms * 8.0)
                if level_callback is not None:
                    level_callback(level)

                if rms >= speech_threshold:
                    speech_started = True
                    silence_chunks = 0
                elif speech_started:
                    silence_chunks += 1
                    if silence_chunks >= 14:
                        break

        if level_callback is not None:
            level_callback(0.0)
        return b"".join(frames)

    def _transcribe_default(self, pcm_bytes: bytes, sample_rate: int) -> str:
        import speech_recognition as sr

        recognizer = sr.Recognizer()
        audio = sr.AudioData(pcm_bytes, sample_rate, 2)
        return recognizer.recognize_google(audio)

    def listen_once(
        self,
        *,
        max_seconds: float = 8.0,
        level_callback: LevelCallback | None = None,
        state_callback: StateCallback | None = None,
    ) -> VoiceResult:
        """Capture one user-initiated utterance and transcribe it to text."""
        if not self._enabled:
            return VoiceResult(ok=False, text="", error="Voice engine is disabled in settings.")

        self._stop_listen_event.clear()
        self._set_state("listening", state_callback)

        try:
            recorder = self._recorder_backend or self._record_pcm_default
            pcm_bytes = recorder(max_seconds, self._stop_listen_event, level_callback)
        except Exception as exc:
            self._set_state("error", state_callback)
            logger.warning("Microphone capture failed: %s", exc)
            self._set_state("idle", state_callback)
            return VoiceResult(ok=False, text="", error=f"Microphone unavailable: {exc}")

        if not pcm_bytes:
            self._set_state("idle", state_callback)
            return VoiceResult(ok=False, text="", error="No audio captured.")

        # Local offline speaker verification (rejects non-owner voices before STT).
        if self._speaker_verifier is not None:
            check = self._speaker_verifier.verify_pcm(pcm_bytes, SAMPLE_RATE)
            if not check.accepted:
                logger.info("Rejected Mic command: %s", check.reason)
                if level_callback is not None:
                    level_callback(0.0)
                self._set_state("idle", state_callback)
                return VoiceResult(ok=False, text="", error=check.reason)

        self._set_state("transcribing", state_callback)
        try:
            transcriber = self._stt_backend or self._transcribe_default
            transcript = transcriber(pcm_bytes, SAMPLE_RATE).strip()
            if not transcript:
                return VoiceResult(ok=False, text="", error="Could not catch any words. Please try again.")
            return VoiceResult(ok=True, text=transcript)
        except Exception as exc:
            name = type(exc).__name__
            if name == "UnknownValueError":
                return VoiceResult(ok=False, text="", error="Speech was unclear. Please try again.")
            if name == "RequestError":
                return VoiceResult(ok=False, text="", error="Speech recognition service unavailable (check internet).")
            logger.warning("STT failed: %s", exc)
            return VoiceResult(ok=False, text="", error=f"Transcription failed: {exc}")
        finally:
            if level_callback is not None:
                level_callback(0.0)
            self._set_state("idle", state_callback)

    # ------------------------------------------------------------------
    # Text-to-Speech (Neural Edge-TTS with offline SAPI5 fallback)
    # ------------------------------------------------------------------

    def _speak_edge_tts(
        self,
        text: str,
        voice_name: str,
        volume: float,
        stop_event: threading.Event,
    ) -> None:
        if sys.platform != "win32":
            raise OSError("MCI audio playback is Windows-only.")

        import edge_tts

        tmp_file = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False)
        mp3_path = Path(tmp_file.name)
        tmp_file.close()

        try:
            async def _synthesize() -> None:
                communicate = edge_tts.Communicate(text=text, voice=voice_name)
                await communicate.save(str(mp3_path))

            asyncio.run(_synthesize())
            if stop_event.is_set() or not mp3_path.exists() or mp3_path.stat().st_size == 0:
                return

            with self._tts_lock:
                _mci_send("close ashborn_tts")
                err, _ = _mci_send(f'open "{mp3_path}" type mpegvideo alias ashborn_tts')
                if err != 0:
                    raise RuntimeError(f"MCI open failed (code {err})")
                mci_vol = max(0, min(1000, int(volume * 1000)))
                _mci_send(f"setaudio ashborn_tts volume to {mci_vol}")
                _mci_send("play ashborn_tts")
                self._mci_active = True

            # Wait until playback finishes or user hits Stop/Mute (30ms responsive polling).
            while not stop_event.is_set():
                err, mode = _mci_send("status ashborn_tts mode")
                if err != 0 or mode.strip().lower() != "playing":
                    break
                time.sleep(0.03)
        finally:
            with self._tts_lock:
                if self._mci_active:
                    try:
                        _mci_send("stop ashborn_tts")
                        _mci_send("close ashborn_tts")
                    except Exception:
                        pass
                    self._mci_active = False
            try:
                mp3_path.unlink(missing_ok=True)
            except OSError:
                pass

    def _speak_sapi5(
        self,
        text: str,
        rate: int,
        volume: float,
        stop_event: threading.Event,
    ) -> None:
        import pyttsx3

        engine = pyttsx3.init()
        try:
            engine.setProperty("rate", rate)
            engine.setProperty("volume", volume)
            with self._tts_lock:
                self._tts_engine_ref = engine
            if stop_event.is_set():
                return
            engine.say(text)
            engine.runAndWait()
        finally:
            with self._tts_lock:
                if self._tts_engine_ref is engine:
                    self._tts_engine_ref = None
            try:
                engine.stop()
            except Exception:
                pass

    def _speak_default(
        self,
        text: str,
        rate: int,
        volume: float,
        stop_event: threading.Event,
    ) -> None:
        if self._voice_preset != "offline":
            try:
                self._speak_edge_tts(text, self._voice_preset, volume, stop_event)
                return
            except Exception as exc:
                logger.info("Edge-TTS unavailable (%s), falling back to offline SAPI5.", exc)
        if not stop_event.is_set():
            self._speak_sapi5(text, rate, volume, stop_event)

    def speak(
        self,
        text: str,
        *,
        level_callback: LevelCallback | None = None,
        state_callback: StateCallback | None = None,
    ) -> bool:
        """Speak text aloud if enabled and unmuted. Returns True if spoken."""
        clean = text.strip()
        if not clean or not self._enabled or self._muted:
            return False

        self._stop_speak_event.clear()
        self._set_state("speaking", state_callback)

        pulse_stop = threading.Event()

        def _pulse_waveform() -> None:
            t = 0.0
            while not pulse_stop.is_set() and not self._stop_speak_event.is_set():
                level = 0.25 + 0.55 * abs(math.sin(t * 5.2)) * (0.65 + 0.35 * abs(math.cos(t * 2.1)))
                level_callback(min(1.0, level))
                t += 0.06
                time.sleep(0.06)
            level_callback(0.0)

        pulse_thread: threading.Thread | None = None
        if level_callback is not None:
            pulse_thread = threading.Thread(target=_pulse_waveform, daemon=True)
            pulse_thread.start()

        try:
            backend = self._tts_backend or self._speak_default
            backend(clean, self._tts_rate, self._tts_volume, self._stop_speak_event)
            return not self._stop_speak_event.is_set()
        except Exception as exc:
            logger.warning("TTS failed: %s", exc)
            return False
        finally:
            pulse_stop.set()
            if pulse_thread is not None:
                pulse_thread.join(timeout=0.3)
            self._set_state("idle", state_callback)
