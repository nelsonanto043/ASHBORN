# ASHBORN — Personal Windows 11 AI Assistant

A futuristic, JARVIS-inspired Windows 11 desktop AI assistant built with Python, PySide6, Google Gen AI SDK, and SQLite.

## Features
- **Dual Interfaces**: Full-screen futuristic dashboard (`F11` toggles full-screen) + draggable always-on-top compact floating assistant mode.
- **Graphite & Metallic Silver HUD**: Rotating concentric circular arc rings, compass ticks, orbiting nodes, and live reactive audio waveform.
- **AI Brain (Google Gen AI SDK)**: JARVIS-inspired persona, multi-turn SQLite history, configurable model, safe error handling with API key redaction.
- **Voice Engine**: User-controlled push-to-talk microphone capture (never continuously records without permission), speech-to-text, Windows SAPI5 TTS, mute, and stop controls.
- **Windows Integration**: Live CPU, RAM, disk, battery (when available), uptime, clock, Windows tray notifications, and strictly allow-listed Quick Launch with confirmation dialogs for consequential tools.
- **Conversation Memory**: Thread-safe SQLite database (`database/ashborn.db`) supporting view, create, delete, and clear-all operations. API keys are never stored in SQLite.

## Setup (Windows PowerShell)

```powershell
# 1. Create & activate Python 3.12 virtual environment
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure your Gemini API key (optional to launch UI, required for AI chat)
Copy-Item .env.example .env
# Edit .env and set GEMINI_API_KEY=<your_real_key>
```

## Launch ASHBORN

```powershell
.\.venv\Scripts\python.exe main.py
```

## Run Automated Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

## Security Design
- `.env` is gitignored and never overwritten or logged.
- `Settings.gemini_api_key` is excluded from `repr()` and masked in the UI.
- `MemoryStore` blocks storing credential-like keys (`api_key`, `password`, `token`, `secret`, etc.) in SQLite.
- `system/windows.py` launches only allow-listed apps without invoking a shell interpreter and requires explicit confirmation for Task Manager and Terminal.
