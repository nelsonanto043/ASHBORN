"""Automated tests for ASHBORN v2 capabilities: web, notes, reminders, tool-calling, voice presets."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from core.brain import AshbornBrain
from core.config import Settings
from core.memory import MemoryStore
from core.voice import VOICE_PRESETS, VoiceEngine
from system.clipboard import get_active_window_title
from system.web import open_website, resolve_safe_url, search_web, search_youtube


def test_safe_web_and_search_helpers() -> None:
    assert resolve_safe_url("youtube") == "https://www.youtube.com"
    assert resolve_safe_url("github.com") == "https://github.com"
    assert resolve_safe_url("https://docs.python.org/3/") == "https://docs.python.org/3/"

    # Dangerous schemes must be blocked outright.
    assert resolve_safe_url("javascript:alert(1)") is None
    assert resolve_safe_url("file:///C:/Windows/System32") is None
    assert resolve_safe_url("ftp://example.com") is None

    opened: list[str] = []
    assert open_website("youtube", opener=opened.append).ok is True
    assert search_web("python pyside6", opener=opened.append).ok is True
    assert search_youtube("iron man soundtrack", opener=opened.append).ok is True
    assert len(opened) == 3
    assert "google.com/search?q=python+pyside6" in opened[1]
    assert "youtube.com/results?search_query=iron+man+soundtrack" in opened[2]


def test_memory_notes_and_reminders_crud() -> None:
    with MemoryStore(":memory:") as store:
        note = store.add_note("Groceries", "Coffee and dark chocolate")
        assert len(store.list_notes()) == 1
        assert store.list_notes()[0].title == "Groceries"
        assert store.delete_note(note.id) is True
        assert store.list_notes() == []

        rem = store.add_reminder("Stand up and stretch", minutes_from_now=0.05)
        assert len(store.list_reminders()) == 1
        assert store.get_due_reminders(now_iso="2099-01-01T00:00:00+00:00")[0].id == rem.id
        assert store.mark_reminder_done(rem.id) is True
        assert store.list_reminders(include_done=False) == []
        assert len(store.list_reminders(include_done=True)) == 1
        assert store.delete_reminder(rem.id) is True


def test_brain_executes_safe_tool_calls_and_blocks_disallowed() -> None:
    call_count = 0

    class _ToolModels:
        def generate_content(self, **_kw: Any) -> Any:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return SimpleNamespace(
                    text=None,
                    function_calls=[
                        SimpleNamespace(name="search_youtube", args={"query": "lo-fi beats"}),
                        SimpleNamespace(name="run_shell_cmd", args={"cmd": "whoami"}),
                    ],
                    candidates=[],
                )
            return SimpleNamespace(text="Opening lo-fi beats on YouTube now, sir.", function_calls=None)

    brain = AshbornBrain(
        Settings(gemini_api_key="FAKE_KEY_123456789"),
        client_factory=lambda _k: SimpleNamespace(models=_ToolModels()),
    )

    executed: list[tuple[str, dict[str, Any]]] = []

    def fake_executor(name: str, args: dict[str, Any]) -> dict[str, Any]:
        executed.append((name, args))
        return {"ok": True, "message": "Opened YouTube search."}

    res = brain.reply("Play some lo-fi beats on YouTube", tool_executor=fake_executor)
    assert res.ok is True
    assert res.actions_taken == ("search_youtube",)
    assert executed == [("search_youtube", {"query": "lo-fi beats"})]
    assert "YouTube" in res.text


def test_voice_presets_and_active_window_helper() -> None:
    assert "en-GB-RyanNeural" in VOICE_PRESETS
    engine = VoiceEngine(voice_preset="en-GB-RyanNeural")
    assert engine.voice_preset == "en-GB-RyanNeural"
    engine.set_voice_preset("offline")
    assert engine.voice_preset == "offline"
    engine.set_voice_preset("invalid-voice")
    assert engine.voice_preset == "en-GB-RyanNeural"

    title = get_active_window_title()
    assert isinstance(title, str) and len(title) > 0
