"""Local offline wake-word detector for ASHBORN ("ARISE").

Privacy & safety design:
- Runs ONLY when explicitly enabled by the user (toggle in Dashboard, Tray, or Settings).
- Uses **local offline Vosk speech recognition** with a constrained grammar
  so microphone audio NEVER leaves the laptop during wake-word standby.
- Automatically pauses while active push-to-talk (`VoiceEngine`) is recording
  so the microphone stream is never contested.
- Strict single wake word: ONLY `"ARISE"` triggers wake-up (no extra phrases).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.config import ASSETS_DIR

logger = logging.getLogger("ashborn.wakeword")

DEFAULT_WAKE_WORD = "arise"
DEFAULT_MODEL_DIR: Path = ASSETS_DIR / "models" / "vosk-model-small-en-us-0.15"
SAMPLE_RATE = 16000
BLOCK_SIZE = 4000  # 0.25s blocks — ultra-low latency & tiny CPU footprint
COOLDOWN_SECONDS = 2.5

# Strictly constrained to the single wake word "arise" + unknown token.
_GRAMMAR_PHRASES = [
    "arise",
    "[unk]",
]

WakeCallback = Callable[[str], None]  # receives target: "default"
StatusCallback = Callable[[str], None]


def parse_wake_command(transcript: str, wake_word: str = DEFAULT_WAKE_WORD) -> str | None:
    """Return `'default'` ONLY when the exact wake word (`"arise"`) is spoken."""
    cleaned = " ".join(re.sub(r"[^a-zA-Z\s]", " ", transcript.lower()).split())
    if not cleaned:
        return None

    ww = wake_word.strip().lower() or DEFAULT_WAKE_WORD
    if cleaned == ww or re.search(rf"^{re.escape(ww)}$", cleaned):
        return "default"
    return None


class WakeWordListener:
    """Thread-safe, user-controlled offline `"ARISE"` wake-word listener."""

    def __init__(
        self,
        *,
        wake_word: str = DEFAULT_WAKE_WORD,
        model_dir: Path | None = None,
        on_wake: WakeCallback | None = None,
        on_status: StatusCallback | None = None,
        is_paused_fn: Callable[[], bool] | None = None,
        speaker_verifier: Any | None = None,
    ) -> None:
        self._wake_word = wake_word.strip().lower() or DEFAULT_WAKE_WORD
        self._model_dir = model_dir or DEFAULT_MODEL_DIR
        self._on_wake = on_wake
        self._on_status = on_status
        self._is_paused_fn = is_paused_fn
        self._speaker_verifier = speaker_verifier

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._running = False
        self._last_trigger_ts = 0.0

    @property
    def wake_word(self) -> str:
        return self._wake_word

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    @property
    def model_available(self) -> bool:
        return self._model_dir.is_dir()

    def _emit_status(self, status: str) -> None:
        if self._on_status is not None:
            try:
                self._on_status(status)
            except Exception:
                pass

    def start(self) -> tuple[bool, str]:
        """Begin local offline listening for `"ARISE"` (user-permission gated)."""
        with self._lock:
            if self._running:
                return (True, "Wake word listener is already active.")
            if not self._model_dir.is_dir():
                return (
                    False,
                    f"Offline wake-word model missing at {self._model_dir}.",
                )
            self._stop_event.clear()
            self._running = True
            self._thread = threading.Thread(target=self._run_loop, name="ashborn-wakeword", daemon=True)
            self._thread.start()
        return (True, f'Listening offline for "{self._wake_word.upper()}"...')

    def stop(self) -> None:
        """Stop listening and release the microphone cleanly."""
        self._stop_event.set()
        with self._lock:
            thread = self._thread
            self._thread = None
            self._running = False
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.5)
        self._emit_status("off")

    def _handle_text(self, text: str, pcm_clip: bytes | None = None) -> None:
        target = parse_wake_command(text, self._wake_word)
        if target is None:
            return
        now = time.monotonic()
        if (now - self._last_trigger_ts) < COOLDOWN_SECONDS:
            return
        if self._speaker_verifier is not None and pcm_clip:
            check = self._speaker_verifier.verify_pcm(pcm_clip, SAMPLE_RATE)
            if not check.accepted:
                logger.info('Ignored non-owner "%s": %s', self._wake_word, check.reason)
                return
        self._last_trigger_ts = now
        logger.info('Wake word "%s" detected (target=%s, text="%s")', self._wake_word, target, text)
        if self._on_wake is not None:
            self._on_wake(target)

    def _run_loop(self) -> None:
        try:
            import sounddevice as sd
            from vosk import KaldiRecognizer, Model, SetLogLevel

            SetLogLevel(-1)  # silence noisy Kaldi stdout logs
            model = Model(str(self._model_dir))
            grammar = json.dumps(_GRAMMAR_PHRASES)
            recognizer = KaldiRecognizer(model, SAMPLE_RATE, grammar)
            recognizer.SetWords(False)

            self._emit_status("listening")

            while not self._stop_event.is_set():
                # Pause stream cleanly while push-to-talk Mic capture is active.
                if self._is_paused_fn is not None and self._is_paused_fn():
                    self._emit_status("paused")
                    time.sleep(0.25)
                    continue

                self._emit_status("listening")
                ring_buf: deque[bytes] = deque(maxlen=8)  # rolling 2.0s clip for speaker ID
                try:
                    with sd.RawInputStream(
                        samplerate=SAMPLE_RATE,
                        blocksize=BLOCK_SIZE,
                        dtype="int16",
                        channels=1,
                    ) as stream:
                        while not self._stop_event.is_set():
                            if self._is_paused_fn is not None and self._is_paused_fn():
                                break
                            data, _overflow = stream.read(BLOCK_SIZE)
                            raw_bytes = bytes(data)
                            ring_buf.append(raw_bytes)
                            if recognizer.AcceptWaveform(raw_bytes):
                                payload = json.loads(recognizer.Result())
                                self._handle_text(payload.get("text", ""), b"".join(ring_buf))
                            else:
                                partial = json.loads(recognizer.PartialResult())
                                p_text = partial.get("partial", "")
                                if p_text and parse_wake_command(p_text, self._wake_word) is not None:
                                    self._handle_text(p_text, b"".join(ring_buf))
                                    recognizer.Reset()
                except Exception as mic_exc:
                    if self._stop_event.is_set():
                        break
                    logger.warning("Wake-word microphone error (retrying in 2s): %s", mic_exc)
                    self._emit_status("error")
                    time.sleep(2.0)
        except Exception as exc:
            logger.warning("Wake-word engine failed to start: %s", exc)
            self._emit_status("error")
        finally:
            with self._lock:
                self._running = False
            self._emit_status("off")
