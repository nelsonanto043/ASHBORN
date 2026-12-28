"""ASHBORN 2.0 full-screen dashboard UI (dark charcoal + electric cyan).

Pure frontend layout & visual layer — preserves every existing signal,
button action, widget attribute name, and real-time data binding.
"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.config import Settings
from core.memory import Conversation, Message
from interface.animations import fade_in_widget
from interface.hud import AshbornHUD, WaveformWidget
from interface.theme import COLORS, FONT_FAMILY_MONO
from interface.widgets import ChatBubble, MetricCard, confirm_action_dialog
from system.diagnostics import SystemSnapshot
from system.windows import ApprovedApp


def _minimal_greeting() -> str:
    hour = datetime.now().hour
    if 5 <= hour < 12:
        return "Good morning"
    if 12 <= hour < 17:
        return "Good afternoon"
    if 17 <= hour < 22:
        return "Good evening"
    return "Working late"


class _BrandMark(QWidget):
    """Minimal geometric electric-cyan ASHBORN emblem."""

    def __init__(self, size: int = 26, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self.width() / 2.0
        r = self.width() * 0.40

        p.setPen(QPen(QColor(COLORS.border_strong), 1.6))
        p.setBrush(QColor(COLORS.bg_primary))
        p.drawEllipse(QPointF(c, c), r, r)

        arc_pen = QPen(QColor(COLORS.accent), 2.1)
        arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(arc_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(c - r, c - r, r * 2, r * 2), 45 * 16, 235 * 16)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(COLORS.accent))
        p.drawEllipse(QPointF(c, c), 2.6, 2.6)


class DashboardWindow(QMainWindow):
    """Primary dark-charcoal & electric-cyan dashboard for ASHBORN 2.0."""

    send_message_requested = Signal(str)
    voice_toggle_requested = Signal()
    mute_toggle_requested = Signal()
    stop_speaking_requested = Signal()
    new_conversation_requested = Signal()
    select_conversation_requested = Signal(int)
    delete_conversation_requested = Signal(int)
    clear_conversations_requested = Signal()
    launch_app_requested = Signal(str, bool)
    switch_to_floating_requested = Signal()
    open_settings_requested = Signal()
    open_notes_requested = Signal()
    open_social_requested = Signal()
    read_clipboard_requested = Signal()
    wake_word_toggle_requested = Signal()
    test_notification_requested = Signal()
    hide_to_tray_requested = Signal()
    quit_requested = Signal()

    _SIDEBAR_EXPANDED_W = 248

    def __init__(
        self,
        settings: Settings,
        approved_apps: list[ApprovedApp],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings
        self._approved_apps = approved_apps
        self._active_conversation_id: int | None = None
        self._is_listening = False
        self._is_busy = False
        self._is_muted = False
        self._sidebar_open = True
        self._sidebar_anim: QPropertyAnimation | None = None

        self.setWindowTitle(f"{settings.assistant_name} — Personal AI Assistant")
        self.setMinimumSize(1024, 660)
        self._switching_mode = False
        self._minimize_to_tray = True
        self._force_quit = False

        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        outer.addWidget(self._build_topbar())

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self._sidebar_frame = self._build_sidebar()
        body.addWidget(self._sidebar_frame)
        body.addWidget(self._build_center_stage(), stretch=1)
        body.addWidget(self._build_monitor_rail())
        outer.addLayout(body, stretch=1)

        fs_shortcut = QShortcut(QKeySequence("F11"), self)
        fs_shortcut.activated.connect(self.toggle_fullscreen)

    # ------------------------------------------------------------------
    # Layout builders
    # ------------------------------------------------------------------

    def _build_topbar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("topbar")
        bar.setFixedHeight(54)

        layout = QHBoxLayout(bar)
        layout.setContentsMargins(14, 0, 16, 0)
        layout.setSpacing(10)

        self.sidebar_toggle_btn = QPushButton("☰")
        self.sidebar_toggle_btn.setObjectName("ghostButton")
        self.sidebar_toggle_btn.setFixedWidth(34)
        self.sidebar_toggle_btn.setToolTip("Collapse / expand sidebar")
        self.sidebar_toggle_btn.clicked.connect(self.toggle_sidebar)

        self._brand_mark = _BrandMark(24)

        brand = QLabel(self._settings.assistant_name)
        brand.setObjectName("heading")

        ver_tag = QLabel("2.0")
        ver_tag.setStyleSheet(
            f"color: {COLORS.accent}; font-family: {FONT_FAMILY_MONO}; font-size: 10px; "
            "font-weight: 700; letter-spacing: 1px; margin-left: 2px;"
        )

        self.status_badge = QLabel("KEY MISSING" if not self._settings.has_api_key else "GEMINI ONLINE")
        self._apply_status_badge_style(self._settings.has_api_key)

        self.model_badge = QLabel(self._settings.gemini_model)
        self.model_badge.setStyleSheet(
            f"color: {COLORS.text_muted}; font-family: {FONT_FAMILY_MONO}; font-size: 10px; margin-left: 4px;"
        )

        layout.addWidget(self.sidebar_toggle_btn)
        layout.addWidget(self._brand_mark)
        layout.addWidget(brand)
        layout.addWidget(ver_tag)
        layout.addSpacing(8)
        layout.addWidget(self.status_badge)
        layout.addWidget(self.model_badge)
        layout.addStretch()

        self.wake_btn = QPushButton("ARISE: OFF")
        self.wake_btn.setObjectName("ghostButton")
        self.wake_btn.setFixedHeight(30)
        self.wake_btn.setToolTip('Toggle local offline wake word (only "ARISE" triggers wake-up)')
        self.wake_btn.clicked.connect(self.wake_word_toggle_requested.emit)

        self.floating_btn = QPushButton("◈  Floating Bot")
        self.floating_btn.setObjectName("ghostButton")
        self.floating_btn.clicked.connect(self.switch_to_floating_requested.emit)

        self.fullscreen_btn = QPushButton("Full Screen")
        self.fullscreen_btn.setObjectName("ghostButton")
        self.fullscreen_btn.clicked.connect(self.toggle_fullscreen)

        self.settings_btn = QPushButton("⚙  Settings")
        self.settings_btn.setObjectName("ghostButton")
        self.settings_btn.clicked.connect(self.open_settings_requested.emit)

        layout.addWidget(self.wake_btn)
        layout.addWidget(self.floating_btn)
        layout.addWidget(self.fullscreen_btn)
        layout.addWidget(self.settings_btn)
        return bar

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setMinimumWidth(0)
        sidebar.setMaximumWidth(self._SIDEBAR_EXPANDED_W)

        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(14, 16, 14, 14)
        layout.setSpacing(8)

        # Minimal workspace brand header inside sidebar
        side_hdr = QHBoxLayout()
        side_hdr.setSpacing(6)
        mem_hdr = QLabel("CONVERSATIONS")
        mem_hdr.setObjectName("subheading")
        side_hdr.addWidget(mem_hdr)
        side_hdr.addStretch()
        collapse_mini = QPushButton("«")
        collapse_mini.setObjectName("ghostButton")
        collapse_mini.setFixedSize(26, 24)
        collapse_mini.setStyleSheet("padding: 0px; font-size: 13px;")
        collapse_mini.setToolTip("Collapse sidebar")
        collapse_mini.clicked.connect(self.toggle_sidebar)
        side_hdr.addWidget(collapse_mini)
        layout.addLayout(side_hdr)

        self.new_chat_btn = QPushButton("+  New Conversation")
        self.new_chat_btn.setObjectName("primaryButton")
        self.new_chat_btn.setFixedHeight(36)
        self.new_chat_btn.clicked.connect(self.new_conversation_requested.emit)
        layout.addWidget(self.new_chat_btn)

        self.conv_list = QListWidget()
        self.conv_list.currentItemChanged.connect(self._on_conv_selection_changed)
        layout.addWidget(self.conv_list, stretch=1)

        mem_actions = QHBoxLayout()
        mem_actions.setSpacing(6)
        self.delete_conv_btn = QPushButton("Delete")
        self.delete_conv_btn.setObjectName("ghostButton")
        self.delete_conv_btn.setStyleSheet("font-size: 11px; padding: 4px 8px;")
        self.delete_conv_btn.clicked.connect(self._on_delete_conv_clicked)

        self.clear_convs_btn = QPushButton("Clear All")
        self.clear_convs_btn.setObjectName("ghostButton")
        self.clear_convs_btn.setStyleSheet("font-size: 11px; padding: 4px 8px;")
        self.clear_convs_btn.clicked.connect(self._on_clear_all_clicked)

        mem_actions.addWidget(self.delete_conv_btn)
        mem_actions.addWidget(self.clear_convs_btn)
        layout.addLayout(mem_actions)

        divider_top = QFrame()
        divider_top.setFixedHeight(1)
        divider_top.setStyleSheet(f"background-color: {COLORS.border_subtle};")
        layout.addWidget(divider_top)

        tools_hdr = QLabel("WORKSPACE")
        tools_hdr.setObjectName("subheading")
        layout.addWidget(tools_hdr)

        self.notes_btn = QPushButton("◷   Notes && Timers")
        self.notes_btn.setObjectName("navButton")
        self.notes_btn.clicked.connect(self.open_notes_requested.emit)
        layout.addWidget(self.notes_btn)

        self.social_btn = QPushButton("✦   Social Studio")
        self.social_btn.setObjectName("navButton")
        self.social_btn.clicked.connect(self.open_social_requested.emit)
        layout.addWidget(self.social_btn)

        divider_bot = QFrame()
        divider_bot.setFixedHeight(1)
        divider_bot.setStyleSheet(f"background-color: {COLORS.border_subtle};")
        layout.addWidget(divider_bot)

        launch_hdr = QLabel("QUICK LAUNCH")
        launch_hdr.setObjectName("subheading")
        layout.addWidget(launch_hdr)

        launch_scroll = QScrollArea()
        launch_scroll.setWidgetResizable(True)
        launch_scroll.setFrameShape(QFrame.Shape.NoFrame)
        launch_scroll.setMaximumHeight(168)
        launch_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        launch_container = QWidget()
        launch_container.setStyleSheet("background: transparent;")
        launch_layout = QVBoxLayout(launch_container)
        launch_layout.setContentsMargins(0, 0, 2, 0)
        launch_layout.setSpacing(3)

        for app in self._approved_apps:
            suffix = "  •" if app.requires_confirmation else ""
            safe_label = app.display_name.replace("&", "&&")
            btn = QPushButton(f"{safe_label}{suffix}")
            btn.setObjectName("navButton")
            btn.setToolTip(app.description)
            btn.setStyleSheet(
                f"text-align: left; padding: 5px 10px; font-size: 11px; "
                f"background-color: transparent; color: {COLORS.text_secondary}; border: 1px solid transparent; border-radius: 7px;"
            )
            btn.clicked.connect(lambda _checked=False, a=app: self._on_launch_clicked(a))
            launch_layout.addWidget(btn)

        launch_layout.addStretch()
        launch_scroll.setWidget(launch_container)
        layout.addWidget(launch_scroll)
        return sidebar

    def _build_center_stage(self) -> QWidget:
        stage = QWidget()
        stage.setStyleSheet(f"background-color: {COLORS.bg_primary};")
        layout = QVBoxLayout(stage)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(14)

        # Minimal futuristic identity + circular cyan voice visualizer card
        hud_card = QFrame()
        hud_card.setObjectName("card")
        hud_card.setFixedHeight(196)
        hud_layout = QHBoxLayout(hud_card)
        hud_layout.setContentsMargins(22, 10, 24, 10)
        hud_layout.setSpacing(22)

        self.hud = AshbornHUD(assistant_name=self._settings.assistant_name)
        self.hud.setFixedSize(174, 174)
        hud_layout.addWidget(self.hud)

        hud_right = QVBoxLayout()
        hud_right.setSpacing(6)
        hud_right.addStretch()

        self.greeting_label = QLabel(f"{_minimal_greeting()}. How can I assist you?")
        self.greeting_label.setStyleSheet(
            f"color: {COLORS.accent}; font-size: 11px; font-weight: 600; letter-spacing: 1.2px;"
        )

        self.active_title_label = QLabel("New Conversation")
        self.active_title_label.setStyleSheet(
            f"color: {COLORS.text_primary}; font-size: 18px; font-weight: 600;"
        )

        self.state_caption_label = QLabel("Standing by for voice or text command.")
        self.state_caption_label.setStyleSheet(f"color: {COLORS.text_secondary}; font-size: 12px;")

        self.recognized_label = QLabel("")
        self.recognized_label.setWordWrap(True)
        self.recognized_label.setStyleSheet(
            f"color: {COLORS.accent}; font-size: 11px; font-style: italic;"
        )

        self.waveform = WaveformWidget(bars=36)

        hud_right.addWidget(self.greeting_label)
        hud_right.addWidget(self.active_title_label)
        hud_right.addWidget(self.state_caption_label)
        hud_right.addWidget(self.recognized_label)
        hud_right.addSpacing(2)
        hud_right.addWidget(self.waveform)
        hud_right.addStretch()

        hud_layout.addLayout(hud_right, stretch=1)
        layout.addWidget(hud_card)

        # Clean open chat transcript area
        self.chat_scroll = QScrollArea()
        self.chat_scroll.setWidgetResizable(True)
        self.chat_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.chat_scroll.setStyleSheet(
            f"QScrollArea {{ background-color: {COLORS.bg_primary}; border: 1px solid {COLORS.border_subtle}; border-radius: 12px; }}"
        )

        self.chat_container = QWidget()
        self.chat_container.setStyleSheet(f"background-color: {COLORS.bg_primary};")
        self.chat_layout = QVBoxLayout(self.chat_container)
        self.chat_layout.setContentsMargins(16, 16, 16, 16)
        self.chat_layout.setSpacing(10)
        self.chat_layout.addStretch()

        self.chat_scroll.setWidget(self.chat_container)
        layout.addWidget(self.chat_scroll, stretch=1)

        # Modern rounded composer bar preserving every existing action button
        composer = QFrame()
        composer.setObjectName("composer")
        comp_layout = QHBoxLayout(composer)
        comp_layout.setContentsMargins(10, 8, 10, 8)
        comp_layout.setSpacing(7)

        self.input_box = QLineEdit()
        self.input_box.setPlaceholderText("Message ASHBORN — ask, open apps, set timers, or draft posts...")
        self.input_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.input_box.setStyleSheet(
            f"""
            QLineEdit {{
                background-color: transparent;
                color: {COLORS.text_primary};
                border: none;
                padding: 8px 6px;
                font-size: 13px;
            }}
            """
        )
        self.input_box.returnPressed.connect(self._on_send_clicked)

        self.clip_btn = QPushButton("⎘  Clip")
        self.clip_btn.setObjectName("ghostButton")
        self.clip_btn.setToolTip("Read clipboard text and ask ASHBORN to explain or summarize it")
        self.clip_btn.clicked.connect(self.read_clipboard_requested.emit)

        self.voice_btn = QPushButton("●  Mic")
        self.voice_btn.setToolTip("Start/stop user-controlled voice input")
        self.voice_btn.clicked.connect(self.voice_toggle_requested.emit)

        self.mute_btn = QPushButton("Mute")
        self.mute_btn.setObjectName("ghostButton")
        self.mute_btn.setToolTip("Toggle speech output mute")
        self.mute_btn.clicked.connect(self.mute_toggle_requested.emit)

        self.stop_speak_btn = QPushButton("Stop")
        self.stop_speak_btn.setObjectName("ghostButton")
        self.stop_speak_btn.setToolTip("Stop current speech output")
        self.stop_speak_btn.clicked.connect(self.stop_speaking_requested.emit)

        self.send_btn = QPushButton("Send  →")
        self.send_btn.setObjectName("primaryButton")
        self.send_btn.setFixedHeight(36)
        self.send_btn.setMinimumWidth(88)
        self.send_btn.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {COLORS.accent};
                color: {COLORS.bg_void};
                border: 1px solid {COLORS.accent};
                border-radius: 8px;
                padding: 0px 16px;
                font-weight: 700;
            }}
            QPushButton:hover {{ background-color: {COLORS.accent_hover}; }}
            QPushButton:disabled {{
                background-color: {COLORS.accent_surface};
                color: {COLORS.text_muted};
                border-color: {COLORS.border_subtle};
            }}
            """
        )
        self.send_btn.clicked.connect(self._on_send_clicked)

        comp_layout.addWidget(self.input_box, stretch=1)
        comp_layout.addWidget(self.clip_btn)
        comp_layout.addWidget(self.voice_btn)
        comp_layout.addWidget(self.mute_btn)
        comp_layout.addWidget(self.stop_speak_btn)
        comp_layout.addWidget(self.send_btn)
        layout.addWidget(composer)

        return stage

    def _build_monitor_rail(self) -> QFrame:
        rail = QFrame()
        rail.setObjectName("rightRail")
        rail.setFixedWidth(252)

        layout = QVBoxLayout(rail)
        layout.setContentsMargins(14, 16, 14, 14)
        layout.setSpacing(10)

        hdr = QLabel("SYSTEM TELEMETRY")
        hdr.setObjectName("subheading")
        layout.addWidget(hdr)

        # Minimal clock card
        clock_card = QFrame()
        clock_card.setObjectName("card")
        clock_layout = QVBoxLayout(clock_card)
        clock_layout.setContentsMargins(14, 12, 14, 12)
        clock_layout.setSpacing(2)
        self.clock_label = QLabel("--:--:--")
        self.clock_label.setStyleSheet(
            f"color: {COLORS.accent}; font-family: {FONT_FAMILY_MONO}; "
            "font-size: 22px; font-weight: 600; border: none; background: transparent;"
        )
        self.date_label = QLabel("Loading date...")
        self.date_label.setStyleSheet(
            f"color: {COLORS.text_secondary}; font-size: 11px; border: none; background: transparent;"
        )
        clock_layout.addWidget(self.clock_label)
        clock_layout.addWidget(self.date_label)
        layout.addWidget(clock_card)

        self.cpu_card = MetricCard("CPU")
        self.ram_card = MetricCard("Memory")
        self.disk_card = MetricCard("Storage")
        self.battery_card = MetricCard("Battery")

        layout.addWidget(self.cpu_card)
        layout.addWidget(self.ram_card)
        layout.addWidget(self.disk_card)
        layout.addWidget(self.battery_card)

        layout.addStretch()

        meta_card = QFrame()
        meta_card.setObjectName("card")
        meta_layout = QVBoxLayout(meta_card)
        meta_layout.setContentsMargins(12, 10, 12, 10)
        self.host_info_label = QLabel("Host: --\nOS: --\nUptime: --")
        self.host_info_label.setStyleSheet(
            f"color: {COLORS.text_secondary}; font-family: {FONT_FAMILY_MONO}; "
            "font-size: 10px; line-height: 1.45; border: none; background: transparent;"
        )
        meta_layout.addWidget(self.host_info_label)
        layout.addWidget(meta_card)

        notify_btn = QPushButton("Test Notification")
        notify_btn.clicked.connect(self.test_notification_requested.emit)
        layout.addWidget(notify_btn)
        return rail

    # ------------------------------------------------------------------
    # Sidebar collapse & visual helpers
    # ------------------------------------------------------------------

    def toggle_sidebar(self) -> None:
        self._sidebar_open = not self._sidebar_open
        target_w = self._SIDEBAR_EXPANDED_W if self._sidebar_open else 0
        if self._sidebar_anim is not None:
            self._sidebar_anim.stop()
        anim = QPropertyAnimation(self._sidebar_frame, b"maximumWidth", self)
        anim.setDuration(200)
        anim.setStartValue(self._sidebar_frame.width())
        anim.setEndValue(target_w)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.start()
        self._sidebar_anim = anim

    def _apply_status_badge_style(self, has_api_key: bool) -> None:
        accent_col = COLORS.accent if has_api_key else COLORS.status_warn
        bg_col = COLORS.accent_surface if has_api_key else "#292217"
        border_col = COLORS.accent_dim if has_api_key else COLORS.status_warn
        self.status_badge.setFixedHeight(24)
        self.status_badge.setStyleSheet(
            f"background-color: {bg_col}; color: {accent_col}; "
            f"border: 1px solid {border_col}; border-radius: 12px; "
            "padding: 2px 10px; font-size: 10px; letter-spacing: 1px; font-weight: 600;"
        )

    # ------------------------------------------------------------------
    # Public state update methods (100% preserved API)
    # ------------------------------------------------------------------

    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showMaximized()
            self.fullscreen_btn.setText("Full Screen")
        else:
            self.showFullScreen()
            self.fullscreen_btn.setText("Exit Full Screen")

    def show_smoothly(self) -> None:
        self.showMaximized()
        fade_in_widget(self.centralWidget(), 220)

    def update_config_badges(self, model: str, has_api_key: bool) -> None:
        self.model_badge.setText(model)
        self.status_badge.setText("GEMINI ONLINE" if has_api_key else "KEY MISSING")
        self._apply_status_badge_style(has_api_key)

    def update_telemetry(self, snap: SystemSnapshot) -> None:
        self.clock_label.setText(snap.time_display)
        self.date_label.setText(snap.date_display)
        self.cpu_card.update_metric(f"{snap.cpu_percent:.0f}%", f"{snap.cpu_cores} cores", snap.cpu_percent)
        self.ram_card.update_metric(
            f"{snap.ram_percent:.0f}%",
            f"{snap.ram_used_gb:.1f}/{snap.ram_total_gb:.1f} GB",
            snap.ram_percent,
        )
        self.disk_card.update_metric(
            f"{snap.disk_percent:.0f}%",
            f"{snap.disk_used_gb:.0f}/{snap.disk_total_gb:.0f} GB",
            snap.disk_percent,
        )
        if snap.battery is None:
            self.battery_card.update_metric("AC", "No battery", None)
        else:
            self.battery_card.update_metric(
                f"{snap.battery.percent:.0f}%",
                snap.battery.status_label,
                snap.battery.percent,
            )
        self.host_info_label.setText(
            f"Host: {snap.hostname}\n"
            f"OS: {snap.os_name}\n"
            f"Net: {snap.network_interface}\n"
            f"Uptime: {snap.uptime_display}"
        )
        if snap.top_processes:
            top_txt = "\n".join(snap.top_processes)
            self.host_info_label.setToolTip(f"Top memory processes:\n{top_txt}")

    def set_conversations(self, conversations: list[Conversation], active_id: int | None) -> None:
        self._active_conversation_id = active_id
        self.conv_list.blockSignals(True)
        self.conv_list.clear()
        selected_item: QListWidgetItem | None = None
        for conv in conversations:
            item = QListWidgetItem(f"{conv.title}  ({conv.message_count})")
            item.setData(Qt.ItemDataRole.UserRole, conv.id)
            item.setToolTip(f"Updated: {conv.updated_at}")
            self.conv_list.addItem(item)
            if conv.id == active_id:
                selected_item = item
        if selected_item is not None:
            self.conv_list.setCurrentItem(selected_item)
        self.conv_list.blockSignals(False)

    def set_conversation_title(self, title: str) -> None:
        self.active_title_label.setText(title)

    def load_messages(self, messages: list[Message]) -> None:
        self._clear_chat_widgets()
        if not messages:
            self.append_message(
                "assistant",
                f"At your service. {self._settings.assistant_name} interface is initialized and telemetry is live.",
                "",
            )
            return
        for msg in messages:
            ts = msg.created_at[11:16] if len(msg.created_at) >= 16 else ""
            self.append_message(msg.role, msg.content, ts)

    def append_message(self, role: str, text: str, timestamp: str = "") -> None:
        bubble = ChatBubble(role, text, timestamp)
        idx = max(0, self.chat_layout.count() - 1)
        self.chat_layout.insertWidget(idx, bubble)
        QTimer.singleShot(25, self._scroll_to_bottom)

    def set_assistant_state(self, state: str, caption: str | None = None) -> None:
        self.hud.set_state(state)
        is_active = state in ("listening", "transcribing", "thinking", "speaking")
        self.waveform.set_active(is_active)

        default_captions = {
            "idle": "Standing by for voice or text command.",
            "listening": "Microphone active — speak now (click Stop Mic when done).",
            "transcribing": "Transcribing your speech...",
            "thinking": "Analyzing request and preparing response...",
            "speaking": "Speaking response aloud...",
            "error": "Check the message log for details.",
        }
        self.state_caption_label.setText(caption or default_captions.get(state, ""))

        self._is_listening = state == "listening"
        self.voice_btn.setText("■  Stop Mic" if self._is_listening else "●  Mic")
        if self._is_listening:
            self.voice_btn.setStyleSheet(
                f"background-color: {COLORS.accent_surface}; color: {COLORS.accent}; "
                f"border: 1px solid {COLORS.accent}; border-radius: 8px; padding: 7px 13px; font-weight: 600;"
            )
        else:
            self.voice_btn.setStyleSheet("")
        self._is_busy = state in ("thinking", "transcribing")
        self.send_btn.setEnabled(not self._is_busy)

    def set_audio_level(self, level: float) -> None:
        self.hud.set_level(level)
        self.waveform.set_level(level)

    def set_recognized_speech(self, text: str) -> None:
        self.recognized_label.setText(f'Heard: "{text}"' if text else "")

    def set_muted_ui(self, muted: bool) -> None:
        self._is_muted = muted
        self.mute_btn.setText("Unmute" if muted else "Mute")

    def set_wake_word_ui(self, enabled: bool) -> None:
        self.wake_btn.setText("ARISE: ON" if enabled else "ARISE: OFF")
        self.wake_btn.setStyleSheet(
            f"color: {COLORS.accent}; background-color: {COLORS.accent_surface}; "
            f"border: 1px solid {COLORS.accent_dim}; border-radius: 8px; padding: 3px 11px; font-weight: 600;"
            if enabled
            else ""
        )

    # ------------------------------------------------------------------
    # Internal slots (100% preserved)
    # ------------------------------------------------------------------

    def _clear_chat_widgets(self) -> None:
        while self.chat_layout.count() > 1:
            item = self.chat_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _scroll_to_bottom(self) -> None:
        sb = self.chat_scroll.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _on_send_clicked(self) -> None:
        text = self.input_box.text().strip()
        if not text or self._is_busy:
            return
        self.input_box.clear()
        self.send_message_requested.emit(text)

    def _on_conv_selection_changed(self, current: QListWidgetItem | None, _prev) -> None:
        if current is None:
            return
        conv_id = current.data(Qt.ItemDataRole.UserRole)
        if conv_id is not None and conv_id != self._active_conversation_id:
            self.select_conversation_requested.emit(int(conv_id))

    def _on_delete_conv_clicked(self) -> None:
        item = self.conv_list.currentItem()
        if item is None:
            return
        conv_id = int(item.data(Qt.ItemDataRole.UserRole))
        if confirm_action_dialog(
            self,
            "Delete Conversation",
            "Permanently delete this saved conversation and all of its messages?",
            confirm_label="Delete",
            danger=True,
        ):
            self.delete_conversation_requested.emit(conv_id)

    def _on_clear_all_clicked(self) -> None:
        if self.conv_list.count() == 0:
            return
        if confirm_action_dialog(
            self,
            "Clear All Memory",
            "Permanently delete every saved conversation from the SQLite database?",
            confirm_label="Clear All",
            danger=True,
        ):
            self.clear_conversations_requested.emit()

    def _on_launch_clicked(self, app: ApprovedApp) -> None:
        confirmed = True
        if app.requires_confirmation:
            confirmed = confirm_action_dialog(
                self,
                f"Launch {app.display_name}",
                f"{app.description}\n\nProceed with {app.display_name}?",
                confirm_label="Confirm" if app.app_id in ("shutdown_laptop", "restart_laptop") else "Launch",
                danger=app.app_id in ("shutdown_laptop", "restart_laptop"),
            )
            if not confirmed:
                return
        self.launch_app_requested.emit(app.app_id, confirmed)

    def set_minimize_to_tray(self, enabled: bool) -> None:
        self._minimize_to_tray = bool(enabled)

    def prepare_force_quit(self) -> None:
        self._force_quit = True

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self._switching_mode or self._force_quit:
            super().closeEvent(event)
            return
        if self._minimize_to_tray:
            event.ignore()
            self.hide()
            self.hide_to_tray_requested.emit()
            return
        self.quit_requested.emit()
        super().closeEvent(event)
