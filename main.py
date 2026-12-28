"""ASHBORN — Personal Windows 11 AI Assistant entry point.

Capabilities:
- Native Gemini function-calling for safe desktop tools (apps, Windows settings,
  safe HTTPS websites, Google/YouTube search, notes, timers/reminders,
  live diagnostics, on-demand clipboard & active window title)
- Thread-safe main-GUI marshaling for confirmation dialogs & clipboard access
- Neural British JARVIS voice (`edge-tts` `en-GB-RyanNeural`) with offline SAPI5 fallback
- Global hotkey (`Ctrl + Alt + A`), single-instance guard, system-tray persistence,
  auto-start on Windows sign-in, and low-battery alerts
"""

from __future__ import annotations

import logging
import sys
import threading
from typing import Any

from PySide6.QtCore import QObject, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from core.brain import AshbornBrain, BrainResponse, ToolExecutor
from core.config import ASSETS_DIR, Settings, load_settings
from core.memory import MemoryStore, Message
from core.speaker_id import DEFAULT_SENSITIVITY, SpeakerVerifier
from core.voice import DEFAULT_VOICE_PRESET, VoiceEngine, VoiceResult
from core.wakeword import WakeWordListener
from interface.dashboard import DashboardWindow
from interface.floating import FloatingAssistantWindow
from interface.social_dialog import SocialStudioDialog
from interface.theme import COLORS, build_stylesheet
from interface.widgets import NotesRemindersDialog, SettingsDialog, confirm_action_dialog
from system.clipboard import get_active_window_title, read_clipboard_text
from system.diagnostics import SystemSnapshot, get_system_snapshot
from system.hotkey import GlobalHotkeyFilter
from system.notifications import NotificationService
from system.web import open_website, search_web, search_youtube
from system.windows import (
    get_approved_app,
    is_autostart_enabled,
    launch_approved_app,
    list_approved_apps,
    match_safe_command,
    set_autostart_enabled,
)

logger = logging.getLogger("ashborn.main")

_SINGLE_INSTANCE_KEY = "ASHBORN_SINGLE_INSTANCE_V1"


def _build_app_icon() -> QIcon:
    """Load `assets/ashborn.ico` if present, otherwise draw a crisp arc icon."""
    ico_path = ASSETS_DIR / "ashborn.ico"
    if ico_path.exists():
        icon = QIcon(str(ico_path))
        if not icon.isNull():
            return icon

    pix = QPixmap(64, 64)
    pix.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(COLORS.bg_void))
    painter.setPen(QPen(QColor(COLORS.text_silver), 4))
    painter.drawEllipse(6, 6, 52, 52)
    painter.setPen(QPen(QColor(COLORS.text_primary), 3))
    painter.drawArc(16, 16, 32, 32, 30 * 16, 210 * 16)
    painter.setBrush(QColor(COLORS.text_primary))
    painter.setPen(QPen(QColor(COLORS.text_primary), 1))
    painter.drawEllipse(28, 28, 8, 8)
    painter.end()
    return QIcon(pix)


def _wake_existing_instance() -> bool:
    """Return True if an existing ASHBORN instance was notified to wake up."""
    socket = QLocalSocket()
    socket.connectToServer(_SINGLE_INSTANCE_KEY)
    if socket.waitForConnected(250):
        socket.write(b"WAKE")
        socket.waitForBytesWritten(250)
        socket.disconnectFromServer()
        return True
    return False


# ---------------------------------------------------------------------------
# Background QThread workers (UI never blocks)
# ---------------------------------------------------------------------------


class BrainWorker(QThread):
    finished_reply = Signal(int, object)  # conversation_id, BrainResponse

    def __init__(
        self,
        brain: AshbornBrain,
        conversation_id: int,
        prompt: str,
        history: list[Message],
        system_context: str,
        tool_executor: ToolExecutor | None = None,
    ) -> None:
        super().__init__()
        self._brain = brain
        self._conversation_id = conversation_id
        self._prompt = prompt
        self._history = history
        self._system_context = system_context
        self._tool_executor = tool_executor

    def run(self) -> None:
        response: BrainResponse = self._brain.reply(
            self._prompt,
            history=self._history,
            system_context=self._system_context,
            tool_executor=self._tool_executor,
        )
        self.finished_reply.emit(self._conversation_id, response)


class ListenWorker(QThread):
    level_updated = Signal(float)
    state_updated = Signal(str)
    finished_listening = Signal(object)  # VoiceResult

    def __init__(self, voice: VoiceEngine, max_seconds: float = 8.0) -> None:
        super().__init__()
        self._voice = voice
        self._max_seconds = max_seconds

    def run(self) -> None:
        result: VoiceResult = self._voice.listen_once(
            max_seconds=self._max_seconds,
            level_callback=self.level_updated.emit,
            state_callback=self.state_updated.emit,
        )
        self.finished_listening.emit(result)


class SpeakWorker(QThread):
    level_updated = Signal(float)
    state_updated = Signal(str)
    finished_speaking = Signal(bool)

    def __init__(self, voice: VoiceEngine, text: str) -> None:
        super().__init__()
        self._voice = voice
        self._text = text

    def run(self) -> None:
        spoke = self._voice.speak(
            self._text,
            level_callback=self.level_updated.emit,
            state_callback=self.state_updated.emit,
        )
        self.finished_speaking.emit(spoke)


class TelemetryWorker(QThread):
    """Collects system telemetry off the main GUI thread so typing never stutters."""

    snapshot_ready = Signal(object)

    def __init__(self, include_processes: bool, cached_processes: tuple[str, ...]) -> None:
        super().__init__()
        self._include_processes = include_processes
        self._cached_processes = cached_processes

    def run(self) -> None:
        snap = get_system_snapshot(
            include_processes=self._include_processes,
            cached_processes=self._cached_processes,
        )
        self.snapshot_ready.emit(snap)


# ---------------------------------------------------------------------------
# Application Controller
# ---------------------------------------------------------------------------


class AshbornController(QObject):
    """Coordinates windows, memory, AI brain, safe tools, voice, and Windows integration."""

    # Marshals confirmation dialogs & clipboard reads safely onto the main GUI thread.
    _main_thread_task_requested = Signal(object)

    def __init__(self, app: QApplication, settings: Settings) -> None:
        super().__init__()
        self._app = app
        self._settings = settings
        self._memory = MemoryStore(settings.db_path)

        saved_model = str(self._memory.get_preference("gemini_model", settings.gemini_model))
        saved_voice = bool(self._memory.get_preference("enable_voice", settings.enable_voice))
        saved_preset = str(self._memory.get_preference("voice_preset", DEFAULT_VOICE_PRESET))
        saved_mode = str(self._memory.get_preference("start_mode", settings.start_mode))
        self._minimize_to_tray = bool(self._memory.get_preference("minimize_to_tray", True))
        self._wake_word_enabled = bool(self._memory.get_preference("wake_word_enabled", False))
        saved_wake_target = str(self._memory.get_preference("wake_word_target", "floating"))
        self._wake_word_target = saved_wake_target if saved_wake_target in ("floating", "dashboard") else "floating"
        saved_speaker_on = bool(self._memory.get_preference("speaker_verify_enabled", False))
        saved_speaker_sens = str(self._memory.get_preference("speaker_verify_sensitivity", DEFAULT_SENSITIVITY))
        self._start_mode = saved_mode if saved_mode in ("dashboard", "floating") else "dashboard"
        self._enrollment_active = False

        self._speaker_verifier = SpeakerVerifier(
            enabled=saved_speaker_on,
            sensitivity=saved_speaker_sens,
        )

        self._brain = AshbornBrain(settings)
        if saved_model:
            self._brain.set_model(saved_model)

        self._voice = VoiceEngine(
            enabled=saved_voice,
            tts_rate=settings.tts_rate,
            tts_volume=settings.tts_volume,
            voice_preset=saved_preset,
            speaker_verifier=self._speaker_verifier,
        )
        self._notifications = NotificationService()
        self._approved_apps = list_approved_apps()
        self._latest_snapshot: SystemSnapshot = get_system_snapshot(include_processes=False)
        self._telemetry_tick = 0
        self._telemetry_worker: TelemetryWorker | None = None
        self._low_battery_notified = False
        self._tray_hint_shown = False
        self._notified_social_ids: set[int] = set()

        self._active_workers: list[QThread] = []
        self._listen_worker: ListenWorker | None = None
        self._speak_worker: SpeakWorker | None = None
        self._cleaned_up = False

        self._app_icon = _build_app_icon()
        self._app.setWindowIcon(self._app_icon)

        self.dashboard = DashboardWindow(settings, self._approved_apps)
        self.dashboard.setWindowIcon(self._app_icon)
        self.dashboard.set_minimize_to_tray(self._minimize_to_tray)
        self.dashboard.set_wake_word_ui(self._wake_word_enabled)
        self.dashboard.update_config_badges(self._brain.model, self._brain.has_api_key)

        self.floating = FloatingAssistantWindow(settings.assistant_name)
        self.floating.setWindowIcon(self._app_icon)

        self._wakeword = WakeWordListener(
            wake_word="arise",
            on_wake=lambda target: self._main_thread_task_requested.emit(
                lambda t=target: self._on_wake_word_detected(t)
            ),
            is_paused_fn=lambda: self._enrollment_active or self._voice.state in ("listening", "speaking"),
            speaker_verifier=self._speaker_verifier,
        )

        self._main_thread_task_requested.connect(self._execute_on_main_thread)
        self._connect_signals()
        self._setup_tray()
        self._setup_single_instance_server()
        self._setup_global_hotkey()

        if self._wake_word_enabled:
            self._set_wake_word_enabled(True, announce=False)

        self._active_conversation_id: int = self._ensure_active_conversation()
        self._refresh_conversations()
        self._load_active_conversation()

        # Live system monitor refresh timer (every 2.5s, collected off the UI thread).
        self._telemetry_timer = QTimer(self)
        self._telemetry_timer.setInterval(2500)
        self._telemetry_timer.timeout.connect(self._update_telemetry)
        self._telemetry_timer.start()
        self.dashboard.update_telemetry(self._latest_snapshot)
        self._update_telemetry()

        # Reminder/timer checker (every 5.0s).
        self._reminder_timer = QTimer(self)
        self._reminder_timer.setInterval(5000)
        self._reminder_timer.timeout.connect(self._check_due_reminders)
        self._reminder_timer.start()

        if self._start_mode == "floating":
            self.show_floating()
        else:
            self.show_dashboard()

        if not self._settings.has_api_key:
            self._notifications.notify(
                self._settings.assistant_name,
                "Running in local mode. Add GEMINI_API_KEY to .env to enable AI chat.",
            )

    def _run_on_main_thread(self, fn) -> Any:
        """Execute a callable on the Qt GUI thread and return its result safely."""
        if QThread.currentThread() == self._app.thread():
            return fn()
        done = threading.Event()
        box: dict[str, Any] = {}

        def _wrapper() -> None:
            try:
                box["value"] = fn()
            except Exception as exc:
                box["error"] = exc
            finally:
                done.set()

        self._main_thread_task_requested.emit(_wrapper)
        done.wait(timeout=120.0)
        if "error" in box:
            raise box["error"]
        return box.get("value")

    def _execute_on_main_thread(self, fn) -> None:
        fn()

    def _connect_signals(self) -> None:
        self.dashboard.send_message_requested.connect(self.handle_user_message)
        self.dashboard.voice_toggle_requested.connect(self.handle_voice_toggle)
        self.dashboard.mute_toggle_requested.connect(self.handle_mute_toggle)
        self.dashboard.stop_speaking_requested.connect(self.handle_stop_speaking)
        self.dashboard.new_conversation_requested.connect(self.handle_new_conversation)
        self.dashboard.select_conversation_requested.connect(self.handle_select_conversation)
        self.dashboard.delete_conversation_requested.connect(self.handle_delete_conversation)
        self.dashboard.clear_conversations_requested.connect(self.handle_clear_conversations)
        self.dashboard.launch_app_requested.connect(self.handle_launch_app)
        self.dashboard.switch_to_floating_requested.connect(self.show_floating)
        self.dashboard.open_settings_requested.connect(self.handle_open_settings)
        self.dashboard.open_notes_requested.connect(self.handle_open_notes)
        self.dashboard.open_social_requested.connect(self.handle_open_social)
        self.dashboard.read_clipboard_requested.connect(self.handle_read_clipboard_action)
        self.dashboard.wake_word_toggle_requested.connect(self.handle_wake_word_toggle)
        self.dashboard.hide_to_tray_requested.connect(self._on_hidden_to_tray)
        self.dashboard.test_notification_requested.connect(
            lambda: self._notifications.notify(
                self._settings.assistant_name,
                f"Diagnostics nominal — CPU {self._latest_snapshot.cpu_percent:.0f}%, "
                f"RAM {self._latest_snapshot.ram_percent:.0f}%, "
                f"Net: {self._latest_snapshot.network_interface}.",
            )
        )
        self.dashboard.quit_requested.connect(self.shutdown)

        self.floating.send_message_requested.connect(self.handle_user_message)
        self.floating.voice_toggle_requested.connect(self.handle_voice_toggle)
        self.floating.mute_toggle_requested.connect(self.handle_mute_toggle)
        self.floating.stop_speaking_requested.connect(self.handle_stop_speaking)
        self.floating.expand_dashboard_requested.connect(self.show_dashboard)
        self.floating.hide_requested.connect(self.floating.hide)
        self.floating.focus_timer_completed.connect(self._on_focus_timer_completed)

        self._app.aboutToQuit.connect(self._cleanup_resources)

    def _setup_tray(self) -> None:
        self._tray = QSystemTrayIcon(self._app_icon, self)
        self._tray.setToolTip(f"{self._settings.assistant_name} AI Assistant (Ctrl+Alt+A)")

        menu = QMenu()
        open_dash = QAction("Open Dashboard", self)
        open_dash.triggered.connect(self.show_dashboard)
        open_float = QAction("Floating Mode (Ctrl+Alt+A)", self)
        open_float.triggered.connect(self.show_floating)
        notes_act = QAction("Notes & Timers...", self)
        notes_act.triggered.connect(self.handle_open_notes)

        social_act = QAction("Social Studio...", self)
        social_act.triggered.connect(self.handle_open_social)

        self._tray_wake_action = QAction('Wake Word: "ARISE" (Offline)', self)
        self._tray_wake_action.setCheckable(True)
        self._tray_wake_action.setChecked(self._wake_word_enabled)
        self._tray_wake_action.triggered.connect(lambda checked: self._set_wake_word_enabled(bool(checked)))

        controls_menu = QMenu("Laptop Controls", menu)
        for app_id, label in (
            ("volume_up", "Volume Up"),
            ("volume_down", "Volume Down"),
            ("volume_mute", "Mute / Unmute Audio"),
            ("screenshot", "Snip & Screenshot"),
            ("wifi_settings", "Wi-Fi Settings"),
            ("battery_settings", "Power & Battery"),
            ("lock_screen", "Lock Laptop..."),
            ("shutdown_laptop", "Shutdown Laptop..."),
        ):
            act = QAction(label, controls_menu)
            act.triggered.connect(lambda _c=False, aid=app_id: self._tray_launch_action(aid))
            controls_menu.addAction(act)

        settings_action = QAction("Settings...", self)
        settings_action.triggered.connect(self.handle_open_settings)

        quit_action = QAction("Quit ASHBORN", self)
        quit_action.triggered.connect(self.shutdown)

        menu.addAction(open_dash)
        menu.addAction(open_float)
        menu.addAction(notes_act)
        menu.addAction(social_act)
        menu.addAction(self._tray_wake_action)
        menu.addSeparator()
        menu.addMenu(controls_menu)
        menu.addAction(settings_action)
        menu.addSeparator()
        menu.addAction(quit_action)

        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_tray_activated)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._tray.show()
            self._notifications.set_tray_callback(
                lambda title, msg, ms: self._tray.showMessage(
                    title, msg, QSystemTrayIcon.MessageIcon.Information, ms
                )
            )

    def _setup_single_instance_server(self) -> None:
        QLocalServer.removeServer(_SINGLE_INSTANCE_KEY)
        self._instance_server = QLocalServer(self)
        self._instance_server.newConnection.connect(self._on_wake_signal)
        self._instance_server.listen(_SINGLE_INSTANCE_KEY)

    def _on_wake_signal(self) -> None:
        socket = self._instance_server.nextPendingConnection()
        if socket is not None:
            socket.readAll()
            socket.disconnectFromServer()
        self.show_dashboard()

    def _setup_global_hotkey(self) -> None:
        self._hotkey_filter = GlobalHotkeyFilter(self.toggle_summon)
        if self._hotkey_filter.register():
            self._app.installNativeEventFilter(self._hotkey_filter)

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.DoubleClick,
            QSystemTrayIcon.ActivationReason.Trigger,
        ):
            self.toggle_summon()

    def _on_hidden_to_tray(self) -> None:
        if not self._tray_hint_shown:
            self._tray_hint_shown = True
            self._notifications.notify(
                self._settings.assistant_name,
                "Running in the background. Press Ctrl+Alt+A or click the tray icon to summon.",
            )

    def handle_wake_word_toggle(self) -> None:
        self._set_wake_word_enabled(not self._wake_word_enabled)

    def _set_wake_word_enabled(self, enabled: bool, *, announce: bool = True) -> None:
        if enabled:
            ok, msg = self._wakeword.start()
            if not ok:
                self._wake_word_enabled = False
                self._memory.set_preference("wake_word_enabled", False)
                self.dashboard.set_wake_word_ui(False)
                if hasattr(self, "_tray_wake_action"):
                    self._tray_wake_action.setChecked(False)
                self.dashboard.append_message("system", msg, self._latest_snapshot.time_display[:5])
                self._notifications.notify(self._settings.assistant_name, msg)
                return
            self._wake_word_enabled = True
            self._memory.set_preference("wake_word_enabled", True)
            self.dashboard.set_wake_word_ui(True)
            if hasattr(self, "_tray_wake_action"):
                self._tray_wake_action.setChecked(True)
            if announce:
                self._notifications.notify(
                    self._settings.assistant_name,
                    'Offline wake word active — say "ARISE" to wake ASHBORN.',
                )
        else:
            self._wakeword.stop()
            self._wake_word_enabled = False
            self._memory.set_preference("wake_word_enabled", False)
            self.dashboard.set_wake_word_ui(False)
            if hasattr(self, "_tray_wake_action"):
                self._tray_wake_action.setChecked(False)
            if announce:
                self._notifications.notify(self._settings.assistant_name, 'Wake word "ARISE" paused.')

    def _on_wake_word_detected(self, target: str) -> None:
        resolved = self._wake_word_target if target == "default" else target
        if resolved == "dashboard":
            self.show_dashboard()
        else:
            self.show_floating()
            self.floating.set_expanded(True)

        greeting = "At your service, sir."
        self._set_both_preview(greeting)
        self._notifications.notify(self._settings.assistant_name, f'ARISE detected — opening {resolved} mode.')
        if self._voice.enabled and not self._voice.muted:
            self._speak_text(greeting)

    def _confirm_app_if_needed(self, app_id: str) -> tuple[bool, bool]:
        """Return `(exists, confirmed)` showing a danger modal when required."""
        app = get_approved_app(app_id)
        if app is None:
            return (False, False)
        if not app.requires_confirmation:
            return (True, True)
        parent = self.dashboard if self.dashboard.isVisible() else (
            self.floating if self.floating.isVisible() else None
        )
        ok = confirm_action_dialog(
            parent,
            f"Confirm {app.display_name}",
            f"{app.description}\n\nProceed?",
            confirm_label="Confirm",
            danger=app.app_id in ("shutdown_laptop", "restart_laptop"),
        )
        return (True, ok)

    def _tray_launch_action(self, app_id: str) -> None:
        exists, confirmed = self._confirm_app_if_needed(app_id)
        if exists and confirmed:
            self.handle_launch_app(app_id, confirmed)

    # ------------------------------------------------------------------
    # Safe tool dispatcher for Gemini function-calling
    # ------------------------------------------------------------------

    def execute_safe_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Execute one allow-listed ASHBORN tool safely (never arbitrary shell)."""
        if name == "launch_app":
            app_id = str(args.get("app_id", "")).strip().lower()
            exists, confirmed = self._run_on_main_thread(lambda: self._confirm_app_if_needed(app_id))
            if not exists:
                return {"ok": False, "message": f"App '{app_id}' is not in the approved list."}
            if not confirmed:
                return {"ok": False, "message": f"User cancelled {app_id}."}
            res = launch_approved_app(app_id, confirmed=True)
            return {"ok": res.ok, "message": res.message}

        if name == "get_system_info":
            topic = str(args.get("topic", "summary")).strip().lower()
            return {"ok": True, "info": self._handle_local_status_query(topic)}

        if name == "open_website":
            site = str(args.get("site_or_url", ""))
            res = open_website(site)
            return {"ok": res.ok, "message": res.message, "url": res.url}

        if name == "search_web":
            res = search_web(str(args.get("query", "")))
            return {"ok": res.ok, "message": res.message, "url": res.url}

        if name == "search_youtube":
            res = search_youtube(str(args.get("query", "")))
            return {"ok": res.ok, "message": res.message, "url": res.url}

        if name == "save_note":
            note = self._memory.add_note(str(args.get("title", "")), str(args.get("content", "")))
            return {"ok": True, "id": note.id, "title": note.title, "message": f"Saved note '{note.title}'."}

        if name == "list_notes":
            notes = self._memory.list_notes(limit=15)
            return {
                "ok": True,
                "notes": [{"id": n.id, "title": n.title, "content": n.content} for n in notes],
            }

        if name == "set_reminder":
            msg = str(args.get("message", "")).strip()
            mins = float(args.get("minutes_from_now", 5.0))
            rem = self._memory.add_reminder(msg, mins)
            return {
                "ok": True,
                "id": rem.id,
                "message": rem.message,
                "due_at_utc": rem.due_at,
            }

        if name == "list_reminders":
            rems = self._memory.list_reminders(include_done=False, limit=15)
            return {
                "ok": True,
                "reminders": [{"id": r.id, "message": r.message, "due_at_utc": r.due_at} for r in rems],
            }

        if name == "read_clipboard":
            text = self._run_on_main_thread(read_clipboard_text)
            if not text:
                return {"ok": True, "clipboard": "", "message": "Clipboard is empty."}
            return {"ok": True, "clipboard": text}

        if name == "get_active_window":
            title = get_active_window_title()
            return {"ok": True, "window_title": title}

        if name == "draft_social_post":
            plat = str(args.get("platform", "linkedin")).strip().lower()
            title = str(args.get("title", "")).strip()
            content = str(args.get("content", "")).strip()
            hashtags = str(args.get("hashtags", "")).strip()
            post = self._memory.add_social_post(
                plat,
                title,
                content,
                hashtags=hashtags,
                status="draft",
            )
            return {
                "ok": True,
                "id": post.id,
                "platform": post.platform,
                "title": post.title,
                "message": f"Saved {post.platform.upper()} draft '{post.title}' in Social Studio for your review.",
            }

        if name == "list_social_posts":
            status_filter = str(args.get("status", "")).strip().lower() or None
            posts = self._memory.list_social_posts(status=status_filter, limit=15)
            return {
                "ok": True,
                "posts": [
                    {
                        "id": p.id,
                        "platform": p.platform,
                        "status": p.status,
                        "title": p.title,
                        "scheduled_at": p.scheduled_at,
                    }
                    for p in posts
                ],
            }

        return {"ok": False, "error": f"Unknown or disallowed tool: {name}"}

    # ------------------------------------------------------------------
    # Window modes & global summon
    # ------------------------------------------------------------------

    def toggle_summon(self) -> None:
        if self.floating.isVisible():
            self.floating.hide()
        elif self.dashboard.isVisible() and self.dashboard.isActiveWindow():
            self.show_floating()
        else:
            self.show_floating()

    def show_dashboard(self) -> None:
        self.dashboard._switching_mode = False
        self.dashboard.show_smoothly()
        self.dashboard.raise_()
        self.dashboard.activateWindow()
        self.floating.hide()

    def show_floating(self) -> None:
        self.dashboard._switching_mode = True
        self.floating.show_near_corner()
        self.dashboard.hide()

    # ------------------------------------------------------------------
    # Conversation, notes & reminder helpers
    # ------------------------------------------------------------------

    def _ensure_active_conversation(self) -> int:
        existing = self._memory.list_conversations(limit=1)
        if existing:
            return existing[0].id
        return self._memory.create_conversation().id

    def _refresh_conversations(self) -> None:
        convs = self._memory.list_conversations()
        self.dashboard.set_conversations(convs, self._active_conversation_id)

    def _load_active_conversation(self) -> None:
        conv = self._memory.get_conversation(self._active_conversation_id)
        if conv is None:
            self._active_conversation_id = self._ensure_active_conversation()
            conv = self._memory.get_conversation(self._active_conversation_id)
        if conv is not None:
            self.dashboard.set_conversation_title(conv.title)
        msgs = self._memory.get_messages(self._active_conversation_id)
        self.dashboard.load_messages(msgs)
        if msgs:
            self.floating.set_preview_text(msgs[-1].content)

    def handle_new_conversation(self) -> None:
        conv = self._memory.create_conversation()
        self._active_conversation_id = conv.id
        self._refresh_conversations()
        self._load_active_conversation()
        self.dashboard.set_recognized_speech("")

    def handle_select_conversation(self, conversation_id: int) -> None:
        self._active_conversation_id = conversation_id
        self._refresh_conversations()
        self._load_active_conversation()

    def handle_delete_conversation(self, conversation_id: int) -> None:
        self._memory.delete_conversation(conversation_id)
        if conversation_id == self._active_conversation_id:
            self._active_conversation_id = self._ensure_active_conversation()
        self._refresh_conversations()
        self._load_active_conversation()

    def handle_clear_conversations(self) -> None:
        self._memory.clear_all_conversations()
        self._active_conversation_id = self._memory.create_conversation().id
        self._refresh_conversations()
        self._load_active_conversation()

    def handle_open_notes(self) -> None:
        dlg = NotesRemindersDialog(self._memory, parent=self.dashboard if self.dashboard.isVisible() else None)
        dlg.exec()

    def handle_open_social(self) -> None:
        dlg = SocialStudioDialog(
            self._memory,
            self._brain,
            parent=self.dashboard if self.dashboard.isVisible() else None,
        )
        dlg.exec()

    def handle_read_clipboard_action(self) -> None:
        text = read_clipboard_text()
        if not text:
            msg = "Your clipboard is currently empty."
            self.dashboard.append_message("system", msg, self._latest_snapshot.time_display[:5])
            return
        preview = text if len(text) <= 1200 else text[:1200] + "..."
        self.handle_user_message(f"Summarize or explain what I just copied:\n\n{preview}")

    def _on_focus_timer_completed(self, phase: str) -> None:
        if phase == "break":
            msg = "Break is over, sir. Ready for the next focus session."
        else:
            msg = "Focus session complete, sir. Time for a five-minute recharge."
        self._notifications.notify(f"{self._settings.assistant_name} Timer", msg, duration_ms=8000)
        self.dashboard.append_message("system", msg, self._latest_snapshot.time_display[:5])
        self._set_both_preview(msg)
        if self._voice.enabled and not self._voice.muted:
            self._speak_text(msg)

    def _check_due_reminders(self) -> None:
        due_list = self._memory.get_due_reminders()
        for rem in due_list:
            self._memory.mark_reminder_done(rem.id)
            alert = f"Reminder: {rem.message}"
            self._notifications.notify(f"{self._settings.assistant_name} Reminder", rem.message, duration_ms=8000)
            self.dashboard.append_message("system", alert, self._latest_snapshot.time_display[:5])
            self._set_both_preview(alert)
            if self._voice.enabled and not self._voice.muted:
                self._speak_text(alert)

        # Scheduled social media posts: remind user to review & publish (never auto-post silently).
        for post in self._memory.get_due_social_posts():
            if post.id in self._notified_social_ids:
                continue
            self._notified_social_ids.add(post.id)
            msg = f"Scheduled {post.platform.upper()} post ready in Social Studio: '{post.title}'."
            self._notifications.notify(f"{self._settings.assistant_name} Social Studio", msg, duration_ms=9000)
            self.dashboard.append_message("system", msg, self._latest_snapshot.time_display[:5])
            self._set_both_preview(msg)
            if self._voice.enabled and not self._voice.muted:
                self._speak_text(f"Your scheduled {post.platform} post is ready to review in Social Studio, sir.")

    # ------------------------------------------------------------------
    # Telemetry, battery alert & safe app launching
    # ------------------------------------------------------------------

    def _update_telemetry(self) -> None:
        if self._telemetry_worker is not None and self._telemetry_worker.isRunning():
            return
        # Scan all Windows processes only once every ~15s (every 6th tick) off-thread.
        include_procs = (self._telemetry_tick % 6) == 0
        self._telemetry_tick += 1
        worker = TelemetryWorker(
            include_processes=include_procs,
            cached_processes=self._latest_snapshot.top_processes,
        )
        worker.snapshot_ready.connect(self._on_telemetry_ready)
        self._telemetry_worker = worker
        self._track_worker(worker)
        worker.start()

    def _on_telemetry_ready(self, snap: SystemSnapshot) -> None:
        self._telemetry_worker = None
        self._latest_snapshot = snap
        if self.dashboard.isVisible():
            self.dashboard.update_telemetry(snap)
        self.floating.update_telemetry(
            snap.cpu_percent,
            snap.ram_percent,
            snap.battery.percent if snap.battery is not None else None,
        )

        if snap.battery is not None:
            if not snap.battery.power_plugged and snap.battery.percent <= 20.0:
                if not self._low_battery_notified:
                    self._low_battery_notified = True
                    self._notifications.notify(
                        f"{self._settings.assistant_name} Battery Alert",
                        f"Laptop battery is low at {snap.battery.percent:.0f}% ({snap.battery.status_label}).",
                    )
            elif snap.battery.power_plugged or snap.battery.percent >= 25.0:
                self._low_battery_notified = False

    def handle_launch_app(self, app_id: str, confirmed: bool) -> None:
        result = launch_approved_app(app_id, confirmed=confirmed)
        self._set_both_preview(result.message)
        self.dashboard.append_message("system", result.message, self._latest_snapshot.time_display[:5])
        self._notifications.notify(self._settings.assistant_name, result.message)

    def _handle_local_status_query(self, topic: str) -> str:
        snap = get_system_snapshot()
        self._latest_snapshot = snap
        if topic == "battery":
            if snap.battery is None:
                return "No battery detected — running on AC / desktop power."
            return f"Battery is at {snap.battery.percent:.0f}% ({snap.battery.status_label})."
        if topic == "cpu":
            return f"CPU usage is {snap.cpu_percent:.1f}% across {snap.cpu_cores} logical cores."
        if topic == "ram":
            return f"Memory usage is {snap.ram_used_gb:.1f} GB of {snap.ram_total_gb:.1f} GB ({snap.ram_percent:.1f}%)."
        if topic == "time":
            return f"It is {snap.time_display} on {snap.date_display}."
        if topic == "network":
            return (
                f"Connected via {snap.network_interface}."
                if snap.network_connected
                else "No active network interface detected."
            )
        if topic == "processes":
            return (
                "Top memory processes: " + ", ".join(snap.top_processes)
                if snap.top_processes
                else "No heavy background processes detected."
            )
        top = f" Top processes: {', '.join(snap.top_processes)}." if snap.top_processes else ""
        return snap.to_context_summary() + top

    # ------------------------------------------------------------------
    # AI chat & voice pipelines (background threads)
    # ------------------------------------------------------------------

    def _set_both_state(self, state: str, caption: str | None = None) -> None:
        self.dashboard.set_assistant_state(state, caption)
        self.floating.set_assistant_state(state, caption)

    def _set_both_level(self, level: float) -> None:
        self.dashboard.set_audio_level(level)
        self.floating.set_audio_level(level)

    def _set_both_preview(self, text: str) -> None:
        self.floating.set_preview_text(text)

    def _track_worker(self, worker: QThread) -> None:
        self._active_workers.append(worker)
        worker.finished.connect(lambda: self._release_worker(worker))

    def _release_worker(self, worker: QThread) -> None:
        if worker in self._active_workers:
            self._active_workers.remove(worker)
        worker.deleteLater()

    def handle_user_message(self, text: str) -> None:
        prompt = text.strip()
        if not prompt:
            return

        conv_id = self._active_conversation_id
        history = self._memory.get_messages(conv_id, limit=20)
        user_msg = self._memory.add_message(conv_id, "user", prompt)

        self.dashboard.append_message("user", user_msg.content, user_msg.created_at[11:16])
        self._refresh_conversations()
        conv = self._memory.get_conversation(conv_id)
        if conv is not None:
            self.dashboard.set_conversation_title(conv.title)

        # Instant local Pomodoro focus timer phrases.
        low_prompt = " ".join(prompt.lower().strip(".!?").split())
        if low_prompt in {"start pomodoro", "start focus", "start focus timer", "focus mode", "25 minute timer"}:
            self.floating.start_focus_timer(25, mode="focus")
            msg = "25-minute focus timer started on the PC bot."
            self._memory.add_message(conv_id, "assistant", msg)
            self.dashboard.append_message("assistant", msg, user_msg.created_at[11:16])
            self._set_both_preview(msg)
            self._set_both_state("idle")
            return
        if low_prompt in {"start break", "start break timer", "5 minute break"}:
            self.floating.start_focus_timer(5, mode="break")
            msg = "5-minute break timer started."
            self._memory.add_message(conv_id, "assistant", msg)
            self.dashboard.append_message("assistant", msg, user_msg.created_at[11:16])
            self._set_both_preview(msg)
            self._set_both_state("idle")
            return
        if low_prompt in {"stop timer", "stop focus", "stop pomodoro", "cancel timer"}:
            self.floating.stop_focus_timer()
            msg = "Focus timer stopped."
            self._memory.add_message(conv_id, "assistant", msg)
            self.dashboard.append_message("assistant", msg, user_msg.created_at[11:16])
            self._set_both_preview(msg)
            self._set_both_state("idle")
            return

        # Zero-latency offline fast path for exact laptop commands.
        matched = match_safe_command(prompt)
        if matched is not None:
            if matched.kind == "status":
                reply_text = self._handle_local_status_query(matched.target)
                saved = self._memory.add_message(conv_id, "assistant", reply_text)
                self.dashboard.append_message("assistant", saved.content, saved.created_at[11:16])
                self._refresh_conversations()
                self._set_both_preview(reply_text)
                if self._voice.enabled and not self._voice.muted:
                    self._speak_text(reply_text)
                else:
                    self._set_both_state("idle")
                return

            exists, confirmed = self._confirm_app_if_needed(matched.target)
            if exists:
                if not confirmed:
                    cancel_msg = f"Cancelled {matched.target}."
                    self._memory.add_message(conv_id, "system", cancel_msg)
                    self.dashboard.append_message("system", cancel_msg, user_msg.created_at[11:16])
                    self._set_both_preview(cancel_msg)
                    self._set_both_state("idle")
                    return
                res = launch_approved_app(matched.target, confirmed=confirmed)
                role = "assistant" if res.ok else "system"
                saved = self._memory.add_message(conv_id, role, res.message)
                self.dashboard.append_message(role, saved.content, saved.created_at[11:16])
                self._refresh_conversations()
                self._set_both_preview(res.message)
                if res.ok and self._voice.enabled and not self._voice.muted:
                    self._speak_text(res.message)
                else:
                    self._set_both_state("idle")
                return

        # Natural language routed to Gemini with safe tool-calling enabled.
        self._set_both_state("thinking", "Analyzing request...")
        worker = BrainWorker(
            brain=self._brain,
            conversation_id=conv_id,
            prompt=prompt,
            history=history,
            system_context=self._latest_snapshot.to_context_summary(),
            tool_executor=self.execute_safe_tool,
        )
        worker.finished_reply.connect(self._on_brain_reply)
        self._track_worker(worker)
        worker.start()

    def _on_brain_reply(self, conversation_id: int, response: BrainResponse) -> None:
        if response.ok and response.model:
            self._memory.set_preference("gemini_model", response.model)
            self.dashboard.update_config_badges(response.model, self._brain.has_api_key)
        role = "assistant" if response.ok else "system"
        saved = self._memory.add_message(conversation_id, role, response.text)
        if conversation_id == self._active_conversation_id:
            self.dashboard.append_message(role, saved.content, saved.created_at[11:16])
        self._refresh_conversations()
        self._set_both_preview(response.text)

        if response.ok and self._voice.enabled and not self._voice.muted:
            self._speak_text(response.text)
        else:
            self._set_both_state("idle" if response.ok else "error")

    def handle_voice_toggle(self) -> None:
        if self._voice.state == "listening":
            self._voice.stop_listening()
            return
        if not self._voice.enabled:
            msg = "Voice engine is disabled. Enable it in Settings."
            self.dashboard.append_message("system", msg, self._latest_snapshot.time_display[:5])
            self._set_both_preview(msg)
            return
        if self._listen_worker is not None and self._listen_worker.isRunning():
            return

        self._voice.stop_speaking()
        self.dashboard.set_recognized_speech("")
        worker = ListenWorker(self._voice, max_seconds=8.0)
        worker.level_updated.connect(self._set_both_level)
        worker.state_updated.connect(lambda st: self._set_both_state(st))
        worker.finished_listening.connect(self._on_listening_finished)
        self._listen_worker = worker
        self._track_worker(worker)
        worker.start()

    def _on_listening_finished(self, result: VoiceResult) -> None:
        self._listen_worker = None
        if result.ok and result.text:
            self.dashboard.set_recognized_speech(result.text)
            self.handle_user_message(result.text)
        else:
            err = result.error or "No speech detected."
            self._set_both_state("idle", err)
            self.dashboard.set_recognized_speech("")
            self.dashboard.append_message("system", err, self._latest_snapshot.time_display[:5])

    def _speak_text(self, text: str) -> None:
        self._voice.stop_speaking()
        worker = SpeakWorker(self._voice, text)
        worker.level_updated.connect(self._set_both_level)
        worker.state_updated.connect(lambda st: self._set_both_state(st))
        self._speak_worker = worker
        self._track_worker(worker)
        worker.start()

    def handle_mute_toggle(self) -> None:
        muted = self._voice.toggle_mute()
        self.dashboard.set_muted_ui(muted)
        self.floating.set_muted_ui(muted)
        self._set_both_preview("Speech output muted." if muted else "Speech output unmuted.")

    def handle_stop_speaking(self) -> None:
        self._voice.stop_speaking()
        self._voice.stop_listening()
        self._set_both_state("idle", "Audio stopped.")

    def handle_open_settings(self) -> None:
        dlg = SettingsDialog(
            settings=self._settings,
            current_model=self._brain.model,
            voice_enabled=self._voice.enabled,
            start_mode=self._start_mode,
            minimize_to_tray=self._minimize_to_tray,
            autostart_enabled=is_autostart_enabled(),
            voice_preset=self._voice.voice_preset,
            wake_word_enabled=self._wake_word_enabled,
            wake_word_target=self._wake_word_target,
            speaker_verifier=self._speaker_verifier,
            on_pause_wakeword=lambda paused: setattr(self, "_enrollment_active", bool(paused)),
            parent=self.dashboard if self.dashboard.isVisible() else None,
        )
        if dlg.exec():
            vals = dlg.values()
            new_model = str(vals["model"])
            new_mode = str(vals["start_mode"])
            new_voice = bool(vals["voice_enabled"])
            new_preset = str(vals["voice_preset"])
            new_tray = bool(vals["minimize_to_tray"])
            new_autostart = bool(vals["autostart_enabled"])
            new_wake = bool(vals["wake_word_enabled"])
            new_wake_target = str(vals["wake_word_target"])
            new_spk_on = bool(vals["speaker_verify_enabled"])
            new_spk_sens = str(vals["speaker_verify_sensitivity"])

            self._brain.set_model(new_model)
            self._voice.set_enabled(new_voice)
            self._voice.set_voice_preset(new_preset)
            self._speaker_verifier.set_enabled(new_spk_on)
            self._speaker_verifier.set_sensitivity(new_spk_sens)
            self._start_mode = new_mode
            self._minimize_to_tray = new_tray
            self._wake_word_target = new_wake_target
            self.dashboard.set_minimize_to_tray(new_tray)

            self._memory.set_preference("gemini_model", new_model)
            self._memory.set_preference("start_mode", new_mode)
            self._memory.set_preference("enable_voice", new_voice)
            self._memory.set_preference("voice_preset", new_preset)
            self._memory.set_preference("minimize_to_tray", new_tray)
            self._memory.set_preference("wake_word_target", new_wake_target)
            self._memory.set_preference("speaker_verify_enabled", new_spk_on)
            self._memory.set_preference("speaker_verify_sensitivity", new_spk_sens)
            self._set_wake_word_enabled(new_wake, announce=False)

            auto_ok, auto_msg = set_autostart_enabled(new_autostart)
            if not auto_ok:
                logger.warning("Autostart update warning: %s", auto_msg)

            self.dashboard.update_config_badges(self._brain.model, self._brain.has_api_key)
            self._notifications.notify(
                self._settings.assistant_name,
                f"Settings saved — Model: {new_model}, Voice: {new_preset}.",
            )

    def _cleanup_resources(self) -> None:
        if self._cleaned_up:
            return
        self._cleaned_up = True
        self._telemetry_timer.stop()
        self._reminder_timer.stop()
        self._wakeword.stop()
        self._voice.stop_listening()
        self._voice.stop_speaking()
        self._hotkey_filter.unregister()
        self._app.removeNativeEventFilter(self._hotkey_filter)
        self._instance_server.close()
        self.dashboard.hud.stop_animation()
        self.dashboard.waveform.stop_animation()
        self.floating.stop_all_timers()
        for worker in list(self._active_workers):
            worker.wait(500)
        self._tray.hide()
        self._memory.close()

    def shutdown(self) -> None:
        self.dashboard.prepare_force_quit()
        self._cleanup_resources()
        self._app.quit()


def main() -> int:
    settings = load_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    app = QApplication(sys.argv)
    app.setApplicationName(settings.assistant_name)
    app.setQuitOnLastWindowClosed(False)

    if _wake_existing_instance():
        return 0

    app.setStyleSheet(build_stylesheet())
    _controller = AshbornController(app, settings)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
