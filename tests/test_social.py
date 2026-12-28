"""Automated tests for ASHBORN Social Media Studio, queue, and official API publishing."""

from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from core.brain import AshbornBrain
from core.config import Settings
from core.memory import MemoryStore
from interface.social_dialog import SocialStudioDialog
from interface.theme import build_stylesheet
from system.social import (
    format_caption,
    open_platform_composer,
    parse_ai_draft_response,
    platform_api_status,
    publish_post_via_api,
)


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        app.setStyleSheet(build_stylesheet())
    return app  # type: ignore[return-value]


def test_social_post_sqlite_crud_and_due_lookup() -> None:
    with MemoryStore(":memory:") as store:
        draft = store.add_social_post(
            "linkedin",
            "ASHBORN Launch",
            "Just shipped my Windows AI assistant.",
            hashtags="#AI #Python",
            status="draft",
        )
        assert draft.platform == "linkedin"
        assert draft.status == "draft"

        sched = store.add_social_post(
            "x",
            "Evening Update",
            "PC Bot v2 now has a live CPU/RAM halo ring.",
            hashtags="Python AI",
            scheduled_at="2020-01-01T10:00:00+00:00",
            status="scheduled",
        )
        assert len(store.list_social_posts()) == 2
        assert len(store.list_social_posts(status="draft")) == 1

        due = store.get_due_social_posts(now_iso="2026-12-28T00:00:00+00:00")
        assert [p.id for p in due] == [sched.id]

        assert store.mark_social_post_status(sched.id, "posted", "https://x.com/i/web/status/123") is True
        assert store.get_due_social_posts(now_iso="2026-12-28T00:00:00+00:00") == []
        assert store.delete_social_post(draft.id) is True


def test_social_formatting_parsing_and_browser_open() -> None:
    formatted = format_caption("Hello world", "AI, python, #AI")
    assert formatted == "Hello world\n\n#AI #python"

    raw = "TITLE: Ship Day\nCONTENT: Building ASHBORN in Python.\nHASHTAGS: #Python #AI #Windows11"
    parsed = parse_ai_draft_response(raw)
    assert parsed["title"] == "Ship Day"
    assert parsed["content"] == "Building ASHBORN in Python."
    assert "#Python" in parsed["hashtags"]

    opened: list[str] = []
    ok, _msg = open_platform_composer("youtube", opener=opened.append)
    assert ok is True
    assert "studio.youtube.com" in opened[0]


def test_social_api_publishing_redacts_secrets(monkeypatch) -> None:
    monkeypatch.delenv("X_ACCESS_TOKEN", raising=False)
    status = platform_api_status()
    assert status["x"] is False

    # Missing token returns helpful fallback message.
    missing = publish_post_via_api("x", "Hello X")
    assert missing.ok is False
    assert "X_ACCESS_TOKEN" in missing.message

    # Over-limit caption rejected before any HTTP call.
    too_long = publish_post_via_api("x", "a" * 300)
    assert too_long.ok is False
    assert "280" in too_long.message

    # Successful mocked X publish
    secret = "X_SECRET_TOKEN_XYZ123"
    monkeypatch.setenv("X_ACCESS_TOKEN", secret)

    def ok_post(url, **_kw):
        assert url == "https://api.x.com/2/tweets"
        return SimpleNamespace(status_code=201, text="ok", json=lambda: {"data": {"id": "999"}})

    pub_ok = publish_post_via_api("x", "Testing ASHBORN", http_post=ok_post)
    assert pub_ok.ok is True
    assert "999" in pub_ok.published_url

    # Error responses redact token.
    def bad_post(_url, **_kw):
        return SimpleNamespace(status_code=401, text=f"Invalid bearer {secret}", json=lambda: {})

    pub_err = publish_post_via_api("x", "Testing error", http_post=bad_post)
    assert pub_err.ok is False
    assert secret not in pub_err.message
    assert "[REDACTED]" in pub_err.message


def test_social_studio_dialog_smoke() -> None:
    _ensure_qapp()
    with MemoryStore(":memory:") as store:
        brain = AshbornBrain(Settings(gemini_api_key=""))
        dlg = SocialStudioDialog(store, brain)
        dlg.title_in.setText("First Post")
        dlg.content_in.setPlainText("Hello LinkedIn from ASHBORN!")
        dlg.hashtags_in.setText("#AI #Python")
        dlg._save_post("draft")
        assert len(store.list_social_posts(status="draft")) == 1
        assert dlg.queue_list.count() == 1
        dlg.close()
