"""Automated tests for ASHBORN strict single-word "ARISE" wake-word matching."""

from __future__ import annotations

from pathlib import Path

from core.wakeword import WakeWordListener, parse_wake_command


def test_parse_wake_command_only_arise() -> None:
    assert parse_wake_command("arise") == "default"
    assert parse_wake_command("ARISE") == "default"
    assert parse_wake_command("  Arise!  ") == "default"

    # Extra words, phonetic splits, and other phrases must NOT trigger.
    assert parse_wake_command("arise dashboard") is None
    assert parse_wake_command("arise floating") is None
    assert parse_wake_command("arise bot") is None
    assert parse_wake_command("a rise") is None
    assert parse_wake_command("wake up") is None
    assert parse_wake_command("wake up ashborn") is None
    assert parse_wake_command("sunrise tomorrow") is None
    assert parse_wake_command("hello world") is None
    assert parse_wake_command("") is None


def test_wake_listener_missing_model_and_cooldown(tmp_path: Path) -> None:
    triggered: list[str] = []
    listener = WakeWordListener(
        model_dir=tmp_path / "does-not-exist",
        on_wake=triggered.append,
    )
    assert listener.model_available is False
    ok, msg = listener.start()
    assert ok is False
    assert "missing" in msg.lower()
    assert listener.is_running is False

    # Cooldown prevents duplicate rapid triggers.
    listener._handle_text("arise")
    listener._handle_text("arise")
    assert triggered == ["default"]
