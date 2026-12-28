"""Automated tests for ASHBORN Stage 1: structure, config, memory, and theme."""

from __future__ import annotations

import re
from dataclasses import fields
from pathlib import Path

import pytest

from core.config import PROJECT_ROOT, Settings, load_settings
from core.memory import DEFAULT_CONVERSATION_TITLE, MemoryStore
from interface.theme import COLORS, FONTS, RADIUS, SPACING, build_stylesheet

HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


# ---------------------------------------------------------------------------
# Project layout
# ---------------------------------------------------------------------------


def test_stage1_directory_structure_exists() -> None:
    expected_dirs = ["core", "interface", "system", "database", "assets", "tests"]
    for rel in expected_dirs:
        assert (PROJECT_ROOT / rel).is_dir(), f"Missing directory: {rel}"

    expected_files = [
        "requirements.txt",
        ".env.example",
        ".gitignore",
        "README.md",
        "core/config.py",
        "core/memory.py",
        "interface/theme.py",
    ]
    for rel in expected_files:
        assert (PROJECT_ROOT / rel).is_file(), f"Missing file: {rel}"


def test_gitignore_protects_secrets_and_database() -> None:
    gitignore = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in gitignore
    assert "database/*.db" in gitignore
    assert ".venv/" in gitignore


# ---------------------------------------------------------------------------
# Config module
# ---------------------------------------------------------------------------


def test_config_defaults_without_env_file(tmp_path: Path) -> None:
    settings = load_settings(
        env_path=tmp_path / "missing.env",
        db_path=tmp_path / "test.db",
        use_os_env=False,
    )
    assert settings.assistant_name == "ASHBORN"
    assert settings.gemini_model == "gemini-3.5-flash-lite"
    assert settings.start_mode == "dashboard"
    assert settings.enable_voice is True
    assert settings.tts_rate == 185
    assert settings.tts_volume == 0.9
    assert settings.has_api_key is False
    assert settings.masked_api_key == "Not configured"


def test_config_loads_env_and_never_exposes_api_key(tmp_path: Path) -> None:
    secret = "SUPER_SECRET_TEST_KEY_987654"
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                f"GEMINI_API_KEY={secret}",
                "GEMINI_MODEL=gemini-2.5-pro",
                "ASHBORN_START_MODE=floating",
                "ASHBORN_ENABLE_VOICE=false",
                "ASHBORN_TTS_RATE=999",
                "ASHBORN_TTS_VOLUME=-2.5",
                "ASHBORN_LOG_LEVEL=debug",
            ]
        ),
        encoding="utf-8",
    )

    settings = load_settings(
        env_path=env_file,
        db_path=tmp_path / "ashborn.db",
        use_os_env=False,
    )

    assert settings.has_api_key is True
    assert settings.gemini_model == "gemini-2.5-pro"
    assert settings.start_mode == "floating"
    assert settings.enable_voice is False
    assert settings.tts_rate == 350  # clamped
    assert settings.tts_volume == 0.0  # clamped
    assert settings.log_level == "DEBUG"

    # Security checks: secret must never leak via repr or safe_summary.
    assert secret not in repr(settings)
    assert secret not in str(settings.safe_summary())
    assert settings.masked_api_key == "Configured (hidden)"


def test_config_rejects_placeholder_api_key(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("GEMINI_API_KEY=your_gemini_api_key_here\n", encoding="utf-8")
    settings = load_settings(env_path=env_file, use_os_env=False)
    assert settings.has_api_key is False
    assert settings.masked_api_key == "Not configured"


def test_config_invalid_start_mode_falls_back(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("ASHBORN_START_MODE=hologram\n", encoding="utf-8")
    settings = load_settings(env_path=env_file, use_os_env=False)
    assert settings.start_mode == "dashboard"
    assert isinstance(settings, Settings)


# ---------------------------------------------------------------------------
# SQLite Memory module
# ---------------------------------------------------------------------------


def test_memory_conversation_and_message_crud(tmp_path: Path) -> None:
    db_file = tmp_path / "memory.db"
    with MemoryStore(db_file) as store:
        conv = store.create_conversation()
        assert conv.title == DEFAULT_CONVERSATION_TITLE
        assert conv.message_count == 0

        # First user message auto-titles the conversation.
        m1 = store.add_message(conv.id, "user", "Check CPU and memory status please.")
        m2 = store.add_message(conv.id, "assistant", "All systems nominal, sir.")
        assert m1.role == "user"
        assert m2.role == "assistant"

        fetched = store.get_conversation(conv.id)
        assert fetched is not None
        assert fetched.title == "Check CPU and memory status please."
        assert fetched.message_count == 2

        # History order & limiting
        all_msgs = store.get_messages(conv.id)
        assert [m.content for m in all_msgs] == [
            "Check CPU and memory status please.",
            "All systems nominal, sir.",
        ]
        latest = store.get_messages(conv.id, limit=1)
        assert [m.content for m in latest] == ["All systems nominal, sir."]

        # Rename & list
        assert store.rename_conversation(conv.id, "System Diagnostics") is True
        convs = store.list_conversations()
        assert len(convs) == 1
        assert convs[0].title == "System Diagnostics"

        # Delete cascades to messages
        assert store.delete_conversation(conv.id) is True
        assert store.get_conversation(conv.id) is None
        assert store.get_messages(conv.id) == []
        assert store.delete_conversation(conv.id) is False


def test_memory_validation_and_clear() -> None:
    with MemoryStore(":memory:") as store:
        c1 = store.create_conversation("Alpha")
        c2 = store.create_conversation("Beta")
        with pytest.raises(ValueError):
            store.add_message(c1.id, "invalid_role", "Hello")
        with pytest.raises(ValueError):
            store.add_message(c1.id, "user", "   ")
        with pytest.raises(LookupError):
            store.add_message(9999, "user", "Orphan")

        assert store.clear_all_conversations() == 2
        assert store.list_conversations() == []
        assert store.get_conversation(c2.id) is None


def test_memory_preferences_and_secret_guard() -> None:
    with MemoryStore(":memory:") as store:
        assert store.get_preference("missing", "fallback") == "fallback"

        store.set_preference("theme", "graphite-silver")
        store.set_preference("voice_enabled", True)
        store.set_preference("tts_rate", 190)
        store.set_preference("window_bounds", {"width": 1280, "height": 720})

        assert store.get_preference("theme") == "graphite-silver"
        assert store.get_preference("voice_enabled") is True
        assert store.get_preference("tts_rate") == 190
        assert store.get_preference("window_bounds") == {"width": 1280, "height": 720}
        assert len(store.get_all_preferences()) == 4

        assert store.delete_preference("theme") is True
        assert store.get_preference("theme") is None

        # Credentials must never be persisted in SQLite.
        for bad_key in ("gemini_api_key", "user_password", "oauth_access_token", "client_secret"):
            with pytest.raises(ValueError):
                store.set_preference(bad_key, "nope")


# ---------------------------------------------------------------------------
# Theme module
# ---------------------------------------------------------------------------


def test_theme_palette_and_stylesheet() -> None:
    for f in fields(COLORS):
        value = getattr(COLORS, f.name)
        assert HEX_COLOR_RE.match(value), f"Invalid hex color for {f.name}: {value}"

    assert FONTS["title_xl"] > FONTS["body"] > FONTS["micro"]
    assert SPACING["lg"] > SPACING["sm"]
    assert RADIUS["lg"] > RADIUS["sm"]

    qss = build_stylesheet()
    assert "QMainWindow" in qss
    assert "QPushButton#primaryButton" in qss
    assert COLORS.bg_primary in qss
    assert COLORS.text_primary in qss
    assert qss.count("{") == qss.count("}")
