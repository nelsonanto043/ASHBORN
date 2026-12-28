"""Secure configuration loader for ASHBORN.

Reads environment variables from a local `.env` file without ever overwriting
it or exposing secret values through `repr()`, logs, or diagnostics output.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

# Project directories resolved relative to this file so ASHBORN works
# regardless of the current working directory.
PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
DATABASE_DIR: Path = PROJECT_ROOT / "database"
ASSETS_DIR: Path = PROJECT_ROOT / "assets"
DEFAULT_DB_PATH: Path = DATABASE_DIR / "ashborn.db"
DEFAULT_ENV_PATH: Path = PROJECT_ROOT / ".env"

DEFAULT_MODEL: str = "gemini-3.5-flash-lite"

AVAILABLE_MODELS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.8-flash",
    "gemini-3-flash-preview",
    "gemini-2.5-pro",
)

VALID_START_MODES: tuple[str, ...] = ("dashboard", "floating")
VALID_LOG_LEVELS: tuple[str, ...] = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")

_PLACEHOLDER_KEY_MARKERS: tuple[str, ...] = (
    "your_gemini_api_key_here",
    "your_api_key_here",
    "replace_me",
    "changeme",
)


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(raw: str | None, default: int, minimum: int, maximum: int) -> int:
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    return max(minimum, min(maximum, value))


def _parse_float(raw: str | None, default: float, minimum: float, maximum: float) -> float:
    if raw is None or raw.strip() == "":
        return default
    try:
        value = float(raw.strip())
    except ValueError:
        return default
    return max(minimum, min(maximum, value))


def _is_usable_api_key(key: str) -> bool:
    cleaned = key.strip()
    if not cleaned:
        return False
    lowered = cleaned.lower()
    return not any(marker in lowered for marker in _PLACEHOLDER_KEY_MARKERS)


@dataclass(frozen=True)
class Settings:
    """Immutable runtime configuration for ASHBORN.

    The API key is excluded from `repr()` so secrets are never leaked by
    accidental printing, tracebacks, or debug logging.
    """

    gemini_api_key: str = field(default="", repr=False)
    gemini_model: str = DEFAULT_MODEL
    assistant_name: str = "ASHBORN"
    start_mode: str = "dashboard"
    enable_voice: bool = True
    tts_rate: int = 185
    tts_volume: float = 0.9
    log_level: str = "INFO"
    db_path: Path = DEFAULT_DB_PATH
    env_path: Path = DEFAULT_ENV_PATH

    @property
    def has_api_key(self) -> bool:
        """Return True when a non-placeholder Gemini API key is configured."""
        return _is_usable_api_key(self.gemini_api_key)

    @property
    def masked_api_key(self) -> str:
        """Return a safe display label without revealing any secret characters."""
        return "Configured (hidden)" if self.has_api_key else "Not configured"

    def safe_summary(self) -> dict[str, Any]:
        """Return non-sensitive settings suitable for UI display or logging."""
        return {
            "assistant_name": self.assistant_name,
            "gemini_api_key": self.masked_api_key,
            "gemini_model": self.gemini_model,
            "start_mode": self.start_mode,
            "enable_voice": self.enable_voice,
            "tts_rate": self.tts_rate,
            "tts_volume": self.tts_volume,
            "log_level": self.log_level,
            "db_path": str(self.db_path),
            "env_file_exists": self.env_path.exists(),
        }


def load_settings(
    env_path: Path | str | None = None,
    db_path: Path | str | None = None,
    *,
    use_os_env: bool = True,
) -> Settings:
    """Load ASHBORN settings from `.env` and (optionally) process environment.

    Args:
        env_path: Custom `.env` file path. Defaults to `PROJECT_ROOT / ".env"`.
        db_path: Custom SQLite DB path. Defaults to `database/ashborn.db`.
        use_os_env: If True, reads process env vars (`.env` never overrides them).
            If False, reads only the provided `.env` file values (useful in tests).
    """
    resolved_env = Path(env_path) if env_path is not None else DEFAULT_ENV_PATH
    resolved_db = Path(db_path) if db_path is not None else DEFAULT_DB_PATH

    values: dict[str, str] = {}
    if use_os_env:
        if resolved_env.exists():
            load_dotenv(dotenv_path=resolved_env, override=False)
        get_val = os.environ.get
    else:
        from dotenv import dotenv_values

        if resolved_env.exists():
            raw_map = dotenv_values(dotenv_path=resolved_env)
            values = {k: v for k, v in raw_map.items() if v is not None}
        get_val = values.get

    raw_model = (get_val("GEMINI_MODEL") or DEFAULT_MODEL).strip()
    model = raw_model or DEFAULT_MODEL

    raw_name = (get_val("ASHBORN_ASSISTANT_NAME") or "ASHBORN").strip()
    assistant_name = raw_name or "ASHBORN"

    raw_mode = (get_val("ASHBORN_START_MODE") or "dashboard").strip().lower()
    start_mode = raw_mode if raw_mode in VALID_START_MODES else "dashboard"

    raw_log = (get_val("ASHBORN_LOG_LEVEL") or "INFO").strip().upper()
    log_level = raw_log if raw_log in VALID_LOG_LEVELS else "INFO"

    return Settings(
        gemini_api_key=(get_val("GEMINI_API_KEY") or "").strip(),
        gemini_model=model,
        assistant_name=assistant_name,
        start_mode=start_mode,
        enable_voice=_parse_bool(get_val("ASHBORN_ENABLE_VOICE"), default=True),
        tts_rate=_parse_int(get_val("ASHBORN_TTS_RATE"), default=185, minimum=80, maximum=350),
        tts_volume=_parse_float(get_val("ASHBORN_TTS_VOLUME"), default=0.9, minimum=0.0, maximum=1.0),
        log_level=log_level,
        db_path=resolved_db,
        env_path=resolved_env,
    )
