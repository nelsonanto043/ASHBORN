"""Gemini AI brain for ASHBORN using the official Google Gen AI Python SDK.

Features:
- JARVIS-inspired intelligent, witty, concise system persona
- Native Gemini function-calling for strictly allow-listed safe desktop tools
  (approved apps, Windows settings, safe web/YouTube search, notes, timers,
  diagnostics, on-demand clipboard & active window title)
- Multi-turn conversation history hydrated from SQLite `MemoryStore`
- Automatic fallback when a configured model is deprecated (404 / unavailable)
- Structured error handling with API key redaction
- Injectable client factory for safe unit testing without network access
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from core.config import DEFAULT_MODEL, Settings
from core.memory import Message

logger = logging.getLogger("ashborn.brain")

FALLBACK_MODELS: tuple[str, ...] = (
    DEFAULT_MODEL,
    "gemini-3.5-flash",
    "gemini-3-flash-preview",
)

SYSTEM_INSTRUCTION_TEMPLATE = """You are {name}, an advanced personal desktop AI assistant inspired by JARVIS.

Personality & tone:
- Intelligent, sharp, composed, subtly witty, and reliably professional.
- Confident without being arrogant; concise and direct rather than verbose.
- Speak naturally so responses work well both in text and read aloud.
- Avoid markdown clutter when a crisp conversational answer is better.

Capabilities & safety boundaries:
- You HAVE safe desktop tools available to launch approved apps & Windows settings, control volume, trigger screenshots, lock/sleep/shutdown/restart (the UI handles user confirmation for consequential actions), open websites, search Google or YouTube, check live laptop telemetry, save/list notes, set/list timed reminders, read the clipboard (ONLY when the user explicitly asks), and check the active window title.
- Use the provided tools directly whenever the user asks you to perform a supported action or fetch live data — don't just say you can't!
- You do NOT execute arbitrary shell/terminal commands or delete files outside approved actions.
- Never ask for, repeat, or expose API keys or secrets.
"""

ToolExecutor = Callable[[str, dict[str, Any]], dict[str, Any]]

# Safe tool definitions (no shell execution, no arbitrary file access).
_TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "launch_app",
        "description": (
            "Launch an approved Windows app, folder, settings page, or safe laptop control. "
            "Valid app_id values: notepad, calculator, paint, vscode, browser, explorer, downloads, "
            "documents, settings, wifi_settings, bluetooth_settings, display_settings, battery_settings, "
            "sound_settings, screenshot, volume_up, volume_down, volume_mute, task_manager, terminal, "
            "lock_screen, sleep_laptop, shutdown_laptop, restart_laptop, cancel_shutdown."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "app_id": {"type": "STRING", "description": "Approved app or control identifier."},
            },
            "required": ["app_id"],
        },
    },
    {
        "name": "get_system_info",
        "description": "Fetch live laptop diagnostics (cpu, ram, battery, network, time, processes, or summary).",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "topic": {
                    "type": "STRING",
                    "description": "One of: summary, battery, cpu, ram, time, network, processes.",
                },
            },
            "required": ["topic"],
        },
    },
    {
        "name": "open_website",
        "description": "Open a safe website by name (e.g., youtube, github, gmail, spotify, chatgpt) or HTTPS URL.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "site_or_url": {"type": "STRING", "description": "Known site name or safe https:// URL."},
            },
            "required": ["site_or_url"],
        },
    },
    {
        "name": "search_web",
        "description": "Open a Google web search in the user's default browser.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "Search query text."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "search_youtube",
        "description": "Search YouTube for videos or music in the user's default browser.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "YouTube search query."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "save_note",
        "description": "Save a personal note in ASHBORN's local SQLite memory.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "title": {"type": "STRING", "description": "Short note title."},
                "content": {"type": "STRING", "description": "Note body text."},
            },
            "required": ["title", "content"],
        },
    },
    {
        "name": "list_notes",
        "description": "Retrieve the user's saved notes from ASHBORN's SQLite memory.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "set_reminder",
        "description": "Set a timed reminder or countdown timer that triggers a Windows notification.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "message": {"type": "STRING", "description": "What to remind the user about."},
                "minutes_from_now": {
                    "type": "NUMBER",
                    "description": "Delay in minutes (e.g., 0.5 for 30 seconds, 10 for 10 minutes).",
                },
            },
            "required": ["message", "minutes_from_now"],
        },
    },
    {
        "name": "list_reminders",
        "description": "List all pending active reminders and timers.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "read_clipboard",
        "description": "Read the user's current clipboard text ONLY when they explicitly ask about what they copied.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "get_active_window",
        "description": "Get the title of the currently focused desktop application window.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "draft_social_post",
        "description": (
            "Save a social media DRAFT in ASHBORN's Social Studio for user review (never publishes automatically). "
            "Valid platforms: linkedin, x, instagram, youtube."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "platform": {"type": "STRING", "description": "One of: linkedin, x, instagram, youtube."},
                "title": {"type": "STRING", "description": "Short internal draft title."},
                "content": {"type": "STRING", "description": "Ready-to-review caption body."},
                "hashtags": {"type": "STRING", "description": "Optional space-separated hashtags."},
            },
            "required": ["platform", "title", "content"],
        },
    },
    {
        "name": "list_social_posts",
        "description": "List saved social media drafts, scheduled posts, or posted items.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "status": {"type": "STRING", "description": "Optional filter: draft, scheduled, or posted."},
            },
        },
    },
]


@dataclass(frozen=True)
class BrainResponse:
    """Structured result returned by `AshbornBrain.reply`."""

    ok: bool
    text: str
    model: str
    error_kind: str | None = None
    actions_taken: tuple[str, ...] = field(default_factory=tuple)


def _sanitize_error(message: str, secret: str) -> str:
    """Ensure raw API keys never slip into user-visible error text."""
    cleaned = message
    if secret and len(secret) >= 6:
        cleaned = cleaned.replace(secret, "[REDACTED]")
    return cleaned


def _classify_error(exc: Exception) -> tuple[str, str]:
    """Map SDK/network exceptions into clear, user-friendly messages."""
    raw = str(exc)
    lowered = raw.lower()
    if any(tok in lowered for tok in ("api_key_invalid", "invalid api key", "unauthenticated", "401", "403", "permission_denied")):
        return (
            "auth",
            "Authentication failed. Please double-check GEMINI_API_KEY in your .env file.",
        )
    if any(tok in lowered for tok in ("429", "resource_exhausted", "quota", "rate limit")):
        return (
            "quota",
            "Gemini rate limit or quota reached. Please pause briefly and try again.",
        )
    if any(tok in lowered for tok in ("connect", "timeout", "timed out", "network", "dns", "getaddrinfo", "offline", "socket")):
        return (
            "network",
            "Unable to reach Gemini right now. Please check your internet connection.",
        )
    if any(tok in lowered for tok in ("not found", "404", "unknown model", "unsupported", "no longer available")):
        return (
            "model",
            f"The selected Gemini model is unavailable. Try switching to {DEFAULT_MODEL} in Settings.",
        )
    return ("api", f"AI request failed: {raw}")


def _build_genai_tools() -> list[Any]:
    """Build official `google.genai.types.Tool` declarations for safe actions."""
    from google.genai import types

    declarations = [
        types.FunctionDeclaration(
            name=spec["name"],
            description=spec["description"],
            parameters_json_schema=spec["parameters"],
        )
        for spec in _TOOL_SPECS
    ]
    return [types.Tool(function_declarations=declarations)]


def _extract_function_calls(response: Any) -> list[tuple[str, dict[str, Any]]]:
    """Safely extract `(name, args_dict)` pairs from a Gemini response."""
    calls: list[tuple[str, dict[str, Any]]] = []
    raw_calls = getattr(response, "function_calls", None)
    if not raw_calls:
        return calls
    for fc in raw_calls:
        name = (getattr(fc, "name", None) or "").strip()
        raw_args = getattr(fc, "args", None) or {}
        if name:
            calls.append((name, dict(raw_args)))
    return calls


class AshbornBrain:
    """Wrapper over the official `google-genai` SDK with safe tool-calling."""

    def __init__(
        self,
        settings: Settings,
        *,
        client_factory: Callable[[str], Any] | None = None,
    ) -> None:
        self._settings = settings
        self._model = settings.gemini_model
        self._client_factory = client_factory
        self._client: Any | None = None

    @property
    def model(self) -> str:
        return self._model

    @property
    def has_api_key(self) -> bool:
        return self._settings.has_api_key

    def set_model(self, model_name: str) -> str:
        """Update the active Gemini model used for future requests."""
        cleaned = model_name.strip()
        if not cleaned:
            raise ValueError("Model name cannot be empty.")
        self._model = cleaned
        return self._model

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client

        api_key = self._settings.gemini_api_key.strip()
        if self._client_factory is not None:
            self._client = self._client_factory(api_key)
            return self._client

        from google import genai

        self._client = genai.Client(api_key=api_key)
        return self._client

    def _build_system_instruction(self, system_context: str | None) -> str:
        base = SYSTEM_INSTRUCTION_TEMPLATE.format(name=self._settings.assistant_name)
        if system_context and system_context.strip():
            return f"{base}\nCurrent host telemetry:\n{system_context.strip()}\n"
        return base

    def _build_contents(
        self,
        history: Sequence[Message],
        user_prompt: str,
    ) -> list[Any]:
        contents: list[Any] = []
        for msg in history:
            if msg.role == "system":
                continue
            sdk_role = "model" if msg.role == "assistant" else "user"
            contents.append({"role": sdk_role, "parts": [{"text": msg.content}]})
        contents.append({"role": "user", "parts": [{"text": user_prompt.strip()}]})
        return contents

    def _generate_with_fallback(self, client: Any, contents: list[Any], config: Any) -> Any:
        last_model_exc: Exception | None = None
        candidates = [self._model] + [m for m in FALLBACK_MODELS if m != self._model]

        for idx, candidate in enumerate(candidates):
            try:
                response = client.models.generate_content(
                    model=candidate,
                    contents=contents,
                    config=config,
                )
                if candidate != self._model:
                    logger.info("Fell back from unavailable model '%s' to '%s'.", self._model, candidate)
                    self._model = candidate
                return response
            except Exception as exc:
                kind, _ = _classify_error(exc)
                if kind == "model" and idx < len(candidates) - 1:
                    logger.warning(
                        "Model '%s' unavailable (%s); trying fallback '%s'.",
                        candidate,
                        _sanitize_error(str(exc), self._settings.gemini_api_key),
                        candidates[idx + 1],
                    )
                    last_model_exc = exc
                    continue
                raise

        if last_model_exc is not None:
            raise last_model_exc
        raise RuntimeError("No Gemini model candidates available.")

    def reply(
        self,
        user_prompt: str,
        *,
        history: Sequence[Message] = (),
        system_context: str | None = None,
        tool_executor: ToolExecutor | None = None,
    ) -> BrainResponse:
        """Generate a response from Gemini, optionally executing safe desktop tools."""
        prompt = user_prompt.strip()
        if not prompt:
            return BrainResponse(
                ok=False,
                text="Please enter a message first.",
                model=self._model,
                error_kind="empty",
            )

        if not self._settings.has_api_key:
            return BrainResponse(
                ok=False,
                text=(
                    "My Gemini link is offline, sir — GEMINI_API_KEY is not configured yet. "
                    "Copy .env.example to .env, add your Gemini API key, and restart ASHBORN. "
                    "In the meantime, System Monitoring, Memory, and Quick Launch are all online."
                ),
                model=self._model,
                error_kind="missing_key",
            )

        try:
            client = self._get_client()
            contents = self._build_contents(history, prompt)
            sys_instruction = self._build_system_instruction(system_context)
            allowed_names = {spec["name"] for spec in _TOOL_SPECS}

            config: Any
            try:
                from google.genai import types

                cfg_kwargs: dict[str, Any] = {
                    "system_instruction": sys_instruction,
                    "temperature": 0.7,
                }
                if tool_executor is not None:
                    cfg_kwargs["tools"] = _build_genai_tools()
                    # Disable automatic SDK execution so our safe Python dispatcher runs tools.
                    cfg_kwargs["automatic_function_calling"] = types.AutomaticFunctionCallingConfig(
                        disable=True
                    )
                config = types.GenerateContentConfig(**cfg_kwargs)
            except ImportError:
                config = {"system_instruction": sys_instruction, "temperature": 0.7}

            actions_taken: list[str] = []
            response = self._generate_with_fallback(client, contents, config)

            # Up to 3 safe tool-call rounds so Gemini can chain e.g. read_clipboard -> summarize.
            for _ in range(3):
                calls = _extract_function_calls(response) if tool_executor is not None else []
                if not calls:
                    break

                # Append model's tool-call turn verbatim when available.
                candidates_list = getattr(response, "candidates", None) or []
                if candidates_list and getattr(candidates_list[0], "content", None) is not None:
                    contents.append(candidates_list[0].content)

                response_parts: list[Any] = []
                for name, args in calls:
                    if name not in allowed_names:
                        result_dict: dict[str, Any] = {"ok": False, "error": f"Tool '{name}' is not allowed."}
                    else:
                        try:
                            result_dict = tool_executor(name, args)
                            actions_taken.append(name)
                        except Exception as tool_exc:
                            result_dict = {"ok": False, "error": str(tool_exc)}

                    try:
                        from google.genai import types

                        response_parts.append(
                            types.Part.from_function_response(name=name, response=result_dict)
                        )
                    except ImportError:
                        response_parts.append(
                            {"function_response": {"name": name, "response": result_dict}}
                        )

                try:
                    from google.genai import types

                    contents.append(types.Content(role="user", parts=response_parts))
                except ImportError:
                    contents.append({"role": "user", "parts": response_parts})

                response = self._generate_with_fallback(client, contents, config)

            text = (getattr(response, "text", None) or "").strip()
            if not text:
                if actions_taken:
                    text = f"Done, sir. Executed: {', '.join(actions_taken)}."
                else:
                    return BrainResponse(
                        ok=False,
                        text="I received an empty response from Gemini. Please try rephrasing.",
                        model=self._model,
                        error_kind="empty_response",
                    )
            return BrainResponse(
                ok=True,
                text=text,
                model=self._model,
                actions_taken=tuple(actions_taken),
            )
        except Exception as exc:
            kind, friendly = _classify_error(exc)
            safe_msg = _sanitize_error(friendly, self._settings.gemini_api_key)
            logger.warning(
                "Gemini error [%s]: %s",
                kind,
                _sanitize_error(str(exc), self._settings.gemini_api_key),
            )
            return BrainResponse(
                ok=False,
                text=safe_msg,
                model=self._model,
                error_kind=kind,
            )
