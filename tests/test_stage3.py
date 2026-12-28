"""Automated tests for ASHBORN Stage 3: Gemini AI brain (mocked SDK)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from core.brain import AshbornBrain
from core.config import Settings
from core.memory import Message


class _FakeModels:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.calls: list[dict[str, Any]] = []

    def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self._handler(**kwargs)


class _FakeClient:
    def __init__(self, handler) -> None:
        self.models = _FakeModels(handler)


def _settings_with_key(key: str = "FAKE_TEST_KEY_123456") -> Settings:
    return Settings(gemini_api_key=key, gemini_model="gemini-2.5-flash")


def test_brain_missing_api_key_returns_friendly_error() -> None:
    brain = AshbornBrain(Settings(gemini_api_key=""))
    res = brain.reply("Hello ASHBORN")
    assert res.ok is False
    assert res.error_kind == "missing_key"
    assert "GEMINI_API_KEY" in res.text


def test_brain_sends_history_and_model_switch() -> None:
    captured_client: list[_FakeClient] = []

    def factory(_key: str) -> _FakeClient:
        client = _FakeClient(lambda **_kw: SimpleNamespace(text="All systems operational, sir."))
        captured_client.append(client)
        return client

    brain = AshbornBrain(_settings_with_key(), client_factory=factory)
    brain.set_model("gemini-2.5-pro")

    history = [
        Message(id=1, conversation_id=1, role="user", content="My name is Alex.", created_at="t1"),
        Message(id=2, conversation_id=1, role="assistant", content="Noted, Alex.", created_at="t2"),
        Message(id=3, conversation_id=1, role="system", content="ignored", created_at="t3"),
    ]
    res = brain.reply("Report status.", history=history, system_context="CPU: 14%")

    assert res.ok is True
    assert res.model == "gemini-2.5-pro"
    assert res.text == "All systems operational, sir."

    call = captured_client[0].models.calls[0]
    assert call["model"] == "gemini-2.5-pro"
    assert len(call["contents"]) == 3  # system msg skipped
    assert call["contents"][1]["role"] == "model"
    assert call["contents"][2]["parts"][0]["text"] == "Report status."


def test_brain_classifies_errors_and_redacts_secret() -> None:
    secret = "MY_SUPER_SECRET_KEY_VALUE"

    def auth_error(**_kw: Any) -> Any:
        raise RuntimeError(f"403 API_KEY_INVALID for key {secret}")

    brain = AshbornBrain(
        _settings_with_key(secret),
        client_factory=lambda _k: _FakeClient(auth_error),
    )
    res = brain.reply("Hi")
    assert res.ok is False
    assert res.error_kind == "auth"
    assert secret not in res.text

    def net_error(**_kw: Any) -> Any:
        raise ConnectionError("getaddrinfo failed")

    net_brain = AshbornBrain(
        _settings_with_key(secret),
        client_factory=lambda _k: _FakeClient(net_error),
    )
    net_res = net_brain.reply("Hi")
    assert net_res.ok is False
    assert net_res.error_kind == "network"

    def raw_secret_error(**_kw: Any) -> Any:
        raise RuntimeError(f"Unexpected leak {secret}")

    leak_brain = AshbornBrain(
        _settings_with_key(secret),
        client_factory=lambda _k: _FakeClient(raw_secret_error),
    )
    leak_res = leak_brain.reply("Hi")
    assert leak_res.ok is False
    assert secret not in leak_res.text
    assert "[REDACTED]" in leak_res.text


def test_brain_rejects_empty_model_and_prompt() -> None:
    brain = AshbornBrain(_settings_with_key())
    with pytest.raises(ValueError):
        brain.set_model("   ")
    res = brain.reply("   ")
    assert res.ok is False
    assert res.error_kind == "empty"


def test_brain_falls_back_when_model_is_deprecated() -> None:
    def handler(**kwargs: Any) -> Any:
        if kwargs["model"] == "gemini-2.5-flash":
            raise RuntimeError("404 NOT_FOUND: This model is no longer available to new users.")
        return SimpleNamespace(text="Online on fallback model, sir.")

    brain = AshbornBrain(
        Settings(gemini_api_key="FAKE_TEST_KEY_123456", gemini_model="gemini-2.5-flash"),
        client_factory=lambda _k: _FakeClient(handler),
    )
    res = brain.reply("Hello")
    assert res.ok is True
    assert res.model == "gemini-3.5-flash-lite"
    assert res.text == "Online on fallback model, sir."
    assert brain.model == "gemini-3.5-flash-lite"
