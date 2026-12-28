"""Reusable graphite & metallic silver PySide6 widgets for ASHBORN."""

from __future__ import annotations

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.config import AVAILABLE_MODELS, Settings
from core.memory import MemoryStore
from core.speaker_id import (
    DEFAULT_SENSITIVITY,
    SENSITIVITY_PRESETS,
    SpeakerVerifier,
    record_enrollment_clip,
)
from core.voice import DEFAULT_VOICE_PRESET, VOICE_PRESETS
from interface.animations import animate_progress
from interface.theme import COLORS


class MetricCard(QFrame):
    """Compact telemetry card with rounded dark-charcoal surface & cyan indicator."""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("card")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(5)

        header_row = QHBoxLayout()
        header_row.setSpacing(6)
        self.title_label = QLabel(title.upper())
        self.title_label.setObjectName("subheading")
        self.subtitle_label = QLabel("--")
        self.subtitle_label.setObjectName("muted")
        self.subtitle_label.setStyleSheet(
            f"color: {COLORS.text_muted}; font-size: 10px; border: none; background: transparent;"
        )
        self.subtitle_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header_row.addWidget(self.title_label)
        header_row.addWidget(self.subtitle_label)

        self.value_label = QLabel("--")
        self.value_label.setObjectName("metricValue")
        self.value_label.setStyleSheet(
            f"color: {COLORS.text_primary}; font-family: Consolas, 'Cascadia Mono', monospace; "
            "font-size: 20px; font-weight: 600; border: none; background: transparent;"
        )

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(5)

        layout.addLayout(header_row)
        layout.addWidget(self.value_label)
        layout.addWidget(self.bar)

    def update_metric(self, value_text: str, subtitle: str, percent: float | None) -> None:
        self.value_label.setText(value_text)
        self.subtitle_label.setText(subtitle)
        if percent is None:
            self.bar.setVisible(False)
        else:
            self.bar.setVisible(True)
            animate_progress(self.bar, int(round(max(0.0, min(100.0, percent)))))


class ChatBubble(QFrame):
    """Minimal ASHBORN 2.0 chat message card with subtle electric-cyan identity."""

    def __init__(
        self,
        role: str,
        text: str,
        timestamp: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        is_user = role == "user"
        is_system = role == "system"

        if is_user:
            bg = COLORS.bg_elevated
            border = COLORS.border_default
            left_accent = COLORS.border_strong
            sender = "YOU"
            sender_color = COLORS.text_secondary
        elif is_system:
            bg = "#121B24"
            border = COLORS.border_subtle
            left_accent = COLORS.status_warn
            sender = "SYSTEM"
            sender_color = COLORS.status_warn
        else:
            bg = COLORS.bg_surface
            border = COLORS.border_subtle
            left_accent = COLORS.accent
            sender = "ASHBORN"
            sender_color = COLORS.accent

        self.setStyleSheet(
            f"""
            QFrame {{
                background-color: {bg};
                border: 1px solid {border};
                border-left: 3px solid {left_accent};
                border-radius: 12px;
            }}
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 11, 15, 11)
        layout.setSpacing(5)

        meta_row = QHBoxLayout()
        sender_lbl = QLabel(sender)
        sender_lbl.setStyleSheet(
            f"border: none; background: transparent; color: {sender_color}; "
            "font-size: 10px; font-weight: 700; letter-spacing: 1.5px;"
        )
        time_lbl = QLabel(timestamp)
        time_lbl.setStyleSheet(
            f"border: none; background: transparent; color: {COLORS.text_muted}; font-size: 10px;"
        )
        time_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        meta_row.addWidget(sender_lbl)
        meta_row.addWidget(time_lbl)

        body_lbl = QLabel(text)
        body_lbl.setWordWrap(True)
        body_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body_lbl.setStyleSheet(
            f"border: none; background: transparent; color: {COLORS.text_primary}; "
            "font-size: 13px; line-height: 1.5;"
        )

        layout.addLayout(meta_row)
        layout.addWidget(body_lbl)


def confirm_action_dialog(
    parent: QWidget | None,
    title: str,
    message: str,
    *,
    confirm_label: str = "Confirm",
    danger: bool = False,
) -> bool:
    """Display a graphite/silver confirmation modal before consequential actions."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setModal(True)
    dialog.setMinimumWidth(380)

    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(20, 18, 20, 18)
    layout.setSpacing(14)

    heading = QLabel(title.upper())
    heading.setObjectName("subheading")

    body = QLabel(message)
    body.setWordWrap(True)
    body.setStyleSheet(f"color: {COLORS.text_primary}; font-size: 13px;")

    btn_row = QHBoxLayout()
    btn_row.addStretch()

    cancel_btn = QPushButton("Cancel")
    cancel_btn.setObjectName("ghostButton")
    cancel_btn.clicked.connect(dialog.reject)

    confirm_btn = QPushButton(confirm_label)
    confirm_btn.setObjectName("dangerButton" if danger else "primaryButton")
    confirm_btn.clicked.connect(dialog.accept)

    btn_row.addWidget(cancel_btn)
    btn_row.addWidget(confirm_btn)

    layout.addWidget(heading)
    layout.addWidget(body)
    layout.addLayout(btn_row)

    return dialog.exec() == QDialog.DialogCode.Accepted


class _EnrollClipWorker(QThread):
    progress_updated = Signal(int)
    clip_finished = Signal(object, str)  # pcm bytes or None, error message

    def __init__(self, duration_seconds: float = 3.2) -> None:
        super().__init__()
        self._duration = duration_seconds

    def run(self) -> None:
        try:
            pcm = record_enrollment_clip(
                duration_seconds=self._duration,
                progress_callback=self.progress_updated.emit,
            )
            self.clip_finished.emit(pcm, "")
        except Exception as exc:
            self.clip_finished.emit(None, str(exc))


class VoiceEnrollmentDialog(QDialog):
    """3-sample local voiceprint enrollment dialog for 'Only My Voice' lock."""

    _PROMPTS: tuple[str, ...] = (
        '"ARISE... ASHBORN, systems online."',
        '"ARISE... Check my laptop status and battery."',
        '"ARISE... All systems nominal, standing by."',
    )

    def __init__(
        self,
        verifier: SpeakerVerifier,
        on_pause_wakeword=None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._verifier = verifier
        self._on_pause_wakeword = on_pause_wakeword
        self._samples: list[bytes] = []
        self._worker: _EnrollClipWorker | None = None

        self.setWindowTitle("Enroll My Voice — ASHBORN")
        self.setModal(True)
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)

        hdr = QLabel("VOICEPRINT ENROLLMENT (OFFLINE)")
        hdr.setObjectName("subheading")
        layout.addWidget(hdr)

        info = QLabel(
            "Record 3 short samples so ASHBORN recognizes ONLY your voice locally on your laptop. "
            "No audio leaves your device."
        )
        info.setWordWrap(True)
        info.setObjectName("muted")
        layout.addWidget(info)

        self.step_label = QLabel("Sample 1 of 3 — Click 'Record Sample' and speak:")
        self.step_label.setStyleSheet(f"color: {COLORS.text_primary}; font-weight: 600;")
        layout.addWidget(self.step_label)

        self.phrase_label = QLabel(self._PROMPTS[0])
        self.phrase_label.setStyleSheet(
            f"background-color: {COLORS.bg_elevated}; color: {COLORS.text_silver}; "
            f"border: 1px solid {COLORS.border_default}; border-radius: 8px; padding: 10px; font-style: italic;"
        )
        layout.addWidget(self.phrase_label)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        layout.addWidget(self.progress)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        self.status_label.setObjectName("muted")
        layout.addWidget(self.status_label)

        btn_row = QHBoxLayout()
        self.cancel_btn = QPushButton("Close")
        self.cancel_btn.setObjectName("ghostButton")
        self.cancel_btn.clicked.connect(self.reject)

        self.record_btn = QPushButton("Record Sample 1")
        self.record_btn.setObjectName("primaryButton")
        self.record_btn.clicked.connect(self._start_recording)

        btn_row.addWidget(self.cancel_btn)
        btn_row.addStretch()
        btn_row.addWidget(self.record_btn)
        layout.addLayout(btn_row)

    def _start_recording(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        if self._on_pause_wakeword is not None:
            self._on_pause_wakeword(True)
        self.record_btn.setEnabled(False)
        self.progress.setValue(0)
        self.status_label.setText("Listening... speak naturally now.")
        self._worker = _EnrollClipWorker(duration_seconds=3.2)
        self._worker.progress_updated.connect(self.progress.setValue)
        self._worker.clip_finished.connect(self._on_clip_done)
        self._worker.start()

    def _on_clip_done(self, pcm_obj: object, err: str) -> None:
        self._worker = None
        self.record_btn.setEnabled(True)
        if err or not pcm_obj:
            self.status_label.setText(f"Microphone error: {err or 'No audio captured.'}")
            return

        self._samples.append(pcm_obj)  # type: ignore[arg-type]
        count = len(self._samples)
        if count < 3:
            self.step_label.setText(f"Sample {count + 1} of 3 — Click 'Record Sample' and speak:")
            self.phrase_label.setText(self._PROMPTS[count])
            self.record_btn.setText(f"Record Sample {count + 1}")
            self.progress.setValue(0)
            self.status_label.setText(f"Captured sample {count} of 3 cleanly.")
            return

        ok, msg = self._verifier.enroll_from_pcm_samples(self._samples)
        if ok:
            self._verifier.set_enabled(True)
            self.status_label.setText(msg)
            self.accept()
        else:
            self._samples.clear()
            self.step_label.setText("Sample 1 of 3 — Please try again:")
            self.phrase_label.setText(self._PROMPTS[0])
            self.record_btn.setText("Record Sample 1")
            self.status_label.setText(msg)

    def done(self, result: int) -> None:
        if self._on_pause_wakeword is not None:
            self._on_pause_wakeword(False)
        super().done(result)


class SettingsDialog(QDialog):
    """Configuration dialog for AI model, voice, speaker lock, and laptop integration."""

    def __init__(
        self,
        settings: Settings,
        current_model: str,
        voice_enabled: bool,
        start_mode: str,
        minimize_to_tray: bool = True,
        autostart_enabled: bool = False,
        voice_preset: str = DEFAULT_VOICE_PRESET,
        wake_word_enabled: bool = False,
        wake_word_target: str = "floating",
        speaker_verifier: SpeakerVerifier | None = None,
        on_pause_wakeword=None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._speaker_verifier = speaker_verifier
        self._on_pause_wakeword = on_pause_wakeword
        self.setWindowTitle("ASHBORN Settings")
        self.setModal(True)
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(16)

        title = QLabel("SYSTEM CONFIGURATION")
        title.setObjectName("subheading")
        layout.addWidget(title)

        form = QFormLayout()
        form.setSpacing(12)

        key_status = QLabel(settings.masked_api_key)
        key_status.setStyleSheet(
            f"color: {COLORS.text_primary if settings.has_api_key else COLORS.status_warn}; font-weight: 500;"
        )
        form.addRow("Gemini API Key (.env):", key_status)

        self.model_combo = QComboBox()
        models = list(AVAILABLE_MODELS)
        if current_model and current_model not in models:
            models.insert(0, current_model)
        self.model_combo.addItems(models)
        self.model_combo.setCurrentText(current_model)
        form.addRow("AI Model:", self.model_combo)

        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["dashboard", "floating"])
        self.mode_combo.setCurrentText(start_mode if start_mode in ("dashboard", "floating") else "dashboard")
        form.addRow("Default Startup Mode:", self.mode_combo)

        self.voice_checkbox = QCheckBox("Enable voice input and speech output")
        self.voice_checkbox.setChecked(voice_enabled)
        form.addRow("Voice Engine:", self.voice_checkbox)

        self.voice_preset_combo = QComboBox()
        for preset_id, label in VOICE_PRESETS.items():
            self.voice_preset_combo.addItem(label, preset_id)
        idx = self.voice_preset_combo.findData(
            voice_preset if voice_preset in VOICE_PRESETS else DEFAULT_VOICE_PRESET
        )
        if idx >= 0:
            self.voice_preset_combo.setCurrentIndex(idx)
        form.addRow("Voice Style:", self.voice_preset_combo)

        self.tray_checkbox = QCheckBox("Keep running in system tray when closed (X)")
        self.tray_checkbox.setChecked(minimize_to_tray)
        form.addRow("Background Mode:", self.tray_checkbox)

        self.autostart_checkbox = QCheckBox("Launch automatically on Windows sign-in")
        self.autostart_checkbox.setChecked(autostart_enabled)
        form.addRow("Windows Startup:", self.autostart_checkbox)

        self.wake_checkbox = QCheckBox('Listen offline for "ARISE" wake word')
        self.wake_checkbox.setChecked(wake_word_enabled)
        form.addRow("Wake Word:", self.wake_checkbox)

        self.wake_target_combo = QComboBox()
        self.wake_target_combo.addItem("Floating PC Bot", "floating")
        self.wake_target_combo.addItem("Full Dashboard", "dashboard")
        wt_idx = self.wake_target_combo.findData(
            wake_word_target if wake_word_target in ("floating", "dashboard") else "floating"
        )
        if wt_idx >= 0:
            self.wake_target_combo.setCurrentIndex(wt_idx)
        form.addRow('"ARISE" Opens:', self.wake_target_combo)

        # --- Speaker Verification ("Only My Voice") ---
        self.speaker_checkbox = QCheckBox("Only respond to my enrolled voice (offline)")
        self.speaker_checkbox.setChecked(
            speaker_verifier.enabled if speaker_verifier is not None else False
        )
        form.addRow("Voice Lock:", self.speaker_checkbox)

        self.sensitivity_combo = QComboBox()
        for key, (label, _val) in SENSITIVITY_PRESETS.items():
            self.sensitivity_combo.addItem(label, key)
        cur_sens = speaker_verifier.sensitivity if speaker_verifier is not None else DEFAULT_SENSITIVITY
        s_idx = self.sensitivity_combo.findData(cur_sens)
        if s_idx >= 0:
            self.sensitivity_combo.setCurrentIndex(s_idx)
        form.addRow("Match Sensitivity:", self.sensitivity_combo)

        if speaker_verifier is not None:
            enroll_row = QHBoxLayout()
            self.voiceprint_status = QLabel(speaker_verifier.status_label())
            self.voiceprint_status.setObjectName("muted")
            enroll_btn = QPushButton("Enroll My Voice...")
            enroll_btn.clicked.connect(self._open_enrollment)
            clear_btn = QPushButton("Clear")
            clear_btn.setObjectName("ghostButton")
            clear_btn.clicked.connect(self._clear_voiceprint)
            enroll_row.addWidget(self.voiceprint_status, stretch=1)
            enroll_row.addWidget(enroll_btn)
            enroll_row.addWidget(clear_btn)
            form.addRow("Voiceprint:", enroll_row)

        hotkey_lbl = QLabel("Ctrl + Alt + A  (summon from anywhere)")
        hotkey_lbl.setStyleSheet(f"color: {COLORS.text_silver};")
        form.addRow("Global Hotkey:", hotkey_lbl)

        layout.addLayout(form)

        note = QLabel(
            "API credentials are read exclusively from your local .env file and are never stored in SQLite."
        )
        note.setWordWrap(True)
        note.setObjectName("muted")
        layout.addWidget(note)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.setObjectName("ghostButton")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Save Settings")
        save_btn.setObjectName("primaryButton")
        save_btn.clicked.connect(self.accept)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        layout.addLayout(btn_row)

    def _open_enrollment(self) -> None:
        if self._speaker_verifier is None:
            return
        dlg = VoiceEnrollmentDialog(
            self._speaker_verifier,
            on_pause_wakeword=self._on_pause_wakeword,
            parent=self,
        )
        if dlg.exec():
            self.speaker_checkbox.setChecked(True)
        self.voiceprint_status.setText(self._speaker_verifier.status_label())

    def _clear_voiceprint(self) -> None:
        if self._speaker_verifier is None:
            return
        self._speaker_verifier.clear()
        self.speaker_checkbox.setChecked(False)
        self.voiceprint_status.setText(self._speaker_verifier.status_label())

    def values(self) -> dict[str, object]:
        return {
            "model": self.model_combo.currentText().strip(),
            "start_mode": self.mode_combo.currentText().strip(),
            "voice_enabled": self.voice_checkbox.isChecked(),
            "voice_preset": str(self.voice_preset_combo.currentData()),
            "minimize_to_tray": self.tray_checkbox.isChecked(),
            "autostart_enabled": self.autostart_checkbox.isChecked(),
            "wake_word_enabled": self.wake_checkbox.isChecked(),
            "wake_word_target": str(self.wake_target_combo.currentData()),
            "speaker_verify_enabled": self.speaker_checkbox.isChecked(),
            "speaker_verify_sensitivity": str(self.sensitivity_combo.currentData()),
        }


class NotesRemindersDialog(QDialog):
    """Manage saved personal notes and timed reminders stored in SQLite."""

    def __init__(self, memory: MemoryStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._memory = memory
        self.setWindowTitle("Notes & Reminders")
        self.setModal(True)
        self.resize(520, 440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        tabs = QTabWidget()

        # --- Notes tab ---
        notes_tab = QWidget()
        n_layout = QVBoxLayout(notes_tab)
        n_layout.setSpacing(8)
        self.notes_list = QListWidget()
        n_layout.addWidget(self.notes_list, stretch=1)

        n_form = QHBoxLayout()
        self.note_title_in = QLineEdit()
        self.note_title_in.setPlaceholderText("Title")
        self.note_title_in.setMaximumWidth(140)
        self.note_body_in = QLineEdit()
        self.note_body_in.setPlaceholderText("Write a note...")
        add_note_btn = QPushButton("Add")
        add_note_btn.setObjectName("primaryButton")
        add_note_btn.clicked.connect(self._add_note)
        del_note_btn = QPushButton("Delete")
        del_note_btn.setObjectName("dangerButton")
        del_note_btn.clicked.connect(self._delete_note)
        n_form.addWidget(self.note_title_in)
        n_form.addWidget(self.note_body_in, stretch=1)
        n_form.addWidget(add_note_btn)
        n_form.addWidget(del_note_btn)
        n_layout.addLayout(n_form)
        tabs.addTab(notes_tab, "Notes")

        # --- Reminders tab ---
        rem_tab = QWidget()
        r_layout = QVBoxLayout(rem_tab)
        r_layout.setSpacing(8)
        self.rem_list = QListWidget()
        r_layout.addWidget(self.rem_list, stretch=1)

        r_form = QHBoxLayout()
        self.rem_msg_in = QLineEdit()
        self.rem_msg_in.setPlaceholderText("Reminder message...")
        self.rem_mins_in = QDoubleSpinBox()
        self.rem_mins_in.setRange(0.25, 10080.0)
        self.rem_mins_in.setValue(5.0)
        self.rem_mins_in.setSuffix(" min")
        add_rem_btn = QPushButton("Set")
        add_rem_btn.setObjectName("primaryButton")
        add_rem_btn.clicked.connect(self._add_reminder)
        del_rem_btn = QPushButton("Delete")
        del_rem_btn.setObjectName("dangerButton")
        del_rem_btn.clicked.connect(self._delete_reminder)
        r_form.addWidget(self.rem_msg_in, stretch=1)
        r_form.addWidget(self.rem_mins_in)
        r_form.addWidget(add_rem_btn)
        r_form.addWidget(del_rem_btn)
        r_layout.addLayout(r_form)
        tabs.addTab(rem_tab, "Reminders & Timers")

        layout.addWidget(tabs, stretch=1)

        close_row = QHBoxLayout()
        close_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        close_row.addWidget(close_btn)
        layout.addLayout(close_row)

        self._refresh()

    def _refresh(self) -> None:
        self.notes_list.clear()
        for note in self._memory.list_notes():
            item = QListWidgetItem(f"{note.title} — {note.content}")
            item.setData(Qt.ItemDataRole.UserRole, note.id)
            self.notes_list.addItem(item)

        self.rem_list.clear()
        for rem in self._memory.list_reminders(include_done=False):
            due_short = rem.due_at[11:16] if len(rem.due_at) >= 16 else rem.due_at
            item = QListWidgetItem(f"[{due_short} UTC]  {rem.message}")
            item.setData(Qt.ItemDataRole.UserRole, rem.id)
            self.rem_list.addItem(item)

    def _add_note(self) -> None:
        body = self.note_body_in.text().strip()
        if not body:
            return
        self._memory.add_note(self.note_title_in.text().strip(), body)
        self.note_title_in.clear()
        self.note_body_in.clear()
        self._refresh()

    def _delete_note(self) -> None:
        item = self.notes_list.currentItem()
        if item is not None:
            self._memory.delete_note(int(item.data(Qt.ItemDataRole.UserRole)))
            self._refresh()

    def _add_reminder(self) -> None:
        msg = self.rem_msg_in.text().strip()
        if not msg:
            return
        self._memory.add_reminder(msg, float(self.rem_mins_in.value()))
        self.rem_msg_in.clear()
        self._refresh()

    def _delete_reminder(self) -> None:
        item = self.rem_list.currentItem()
        if item is not None:
            self._memory.delete_reminder(int(item.data(Qt.ItemDataRole.UserRole)))
            self._refresh()
