"""Graphite & metallic silver Social Media Studio dialog for ASHBORN.

Supports:
- AI Post Generation + Hashtags tailored to LinkedIn, X, Instagram & YouTube
- Live character counter with limit warning
- SQLite Content Calendar & Queue (Draft -> Scheduled -> Posted)
- One-click Copy Caption & Open Platform Composer
- Official API Direct Publishing with mandatory user confirmation dialog
"""

from __future__ import annotations

from PySide6.QtCore import QDateTime, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.brain import AshbornBrain
from core.memory import MemoryStore, SocialPost
from interface.theme import COLORS, FONT_FAMILY_MONO
from interface.widgets import confirm_action_dialog
from system.social import (
    PLATFORM_SPECS,
    TONE_OPTIONS,
    build_social_draft_prompt,
    format_caption,
    get_platform_spec,
    open_platform_composer,
    parse_ai_draft_response,
    platform_api_status,
    publish_post_via_api,
)


class _DraftWorker(QThread):
    draft_ready = Signal(bool, object)  # ok, parsed dict or error string

    def __init__(self, brain: AshbornBrain, platform: str, topic: str, tone: str) -> None:
        super().__init__()
        self._brain = brain
        self._platform = platform
        self._topic = topic
        self._tone = tone

    def run(self) -> None:
        prompt = build_social_draft_prompt(self._platform, self._topic, self._tone)
        res = self._brain.reply(prompt, tool_executor=None)
        if not res.ok:
            self.draft_ready.emit(False, res.text)
            return
        parsed = parse_ai_draft_response(res.text, fallback_title=self._topic[:48])
        self.draft_ready.emit(True, parsed)


class _PublishWorker(QThread):
    publish_done = Signal(object)  # PublishResult

    def __init__(self, platform: str, caption: str, image_url: str = "") -> None:
        super().__init__()
        self._platform = platform
        self._caption = caption
        self._image_url = image_url

    def run(self) -> None:
        result = publish_post_via_api(self._platform, self._caption, image_url=self._image_url)
        self.publish_done.emit(result)


class SocialStudioDialog(QDialog):
    """Manage AI-drafted posts, content calendar, and confirmed API publishing."""

    def __init__(
        self,
        memory: MemoryStore,
        brain: AshbornBrain,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._memory = memory
        self._brain = brain
        self._editing_post_id: int | None = None
        self._draft_worker: _DraftWorker | None = None
        self._pub_worker: _PublishWorker | None = None

        self.setWindowTitle("ASHBORN — Social Media Studio")
        self.setModal(True)
        self.resize(720, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        hdr = QLabel("SOCIAL MEDIA STUDIO")
        hdr.setObjectName("subheading")
        layout.addWidget(hdr)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_compose_tab(), "Compose & AI Draft")
        self.tabs.addTab(self._build_queue_tab(), "Content Calendar & Queue")
        layout.addWidget(self.tabs, stretch=1)

        # Masked API status footer (never displays any tokens!)
        api_map = platform_api_status()
        status_parts = [
            f"LinkedIn API: {'Ready' if api_map['linkedin'] else 'Manual/Copy'}",
            f"X API: {'Ready' if api_map['x'] else 'Manual/Copy'}",
            f"Instagram API: {'Ready' if api_map['instagram'] else 'Manual/Copy'}",
            "YouTube: Studio",
        ]
        self.api_footer = QLabel("   |   ".join(status_parts))
        self.api_footer.setObjectName("muted")
        self.api_footer.setStyleSheet(f"color: {COLORS.text_muted}; font-family: {FONT_FAMILY_MONO}; font-size: 10px;")

        bottom_row = QHBoxLayout()
        bottom_row.addWidget(self.api_footer, stretch=1)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        bottom_row.addWidget(close_btn)
        layout.addLayout(bottom_row)

        self._update_char_counter()
        self._refresh_queue()

    # ------------------------------------------------------------------
    # Tab 1: Compose & AI Draft
    # ------------------------------------------------------------------

    def _build_compose_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        ai_row = QHBoxLayout()
        self.platform_combo = QComboBox()
        for pid, spec in PLATFORM_SPECS.items():
            self.platform_combo.addItem(spec.display_name, pid)
        self.platform_combo.currentIndexChanged.connect(self._update_char_counter)

        self.tone_combo = QComboBox()
        self.tone_combo.addItems(list(TONE_OPTIONS))

        self.topic_in = QLineEdit()
        self.topic_in.setPlaceholderText("Topic for AI draft (e.g. 'Just launched my Python AI assistant ASHBORN')...")

        self.generate_btn = QPushButton("Generate with AI")
        self.generate_btn.setObjectName("primaryButton")
        self.generate_btn.clicked.connect(self._on_generate_ai)

        ai_row.addWidget(self.platform_combo)
        ai_row.addWidget(self.tone_combo)
        ai_row.addWidget(self.topic_in, stretch=1)
        ai_row.addWidget(self.generate_btn)
        layout.addLayout(ai_row)

        form = QFormLayout()
        form.setSpacing(8)
        self.title_in = QLineEdit()
        self.title_in.setPlaceholderText("Internal post title...")
        form.addRow("Title:", self.title_in)

        self.content_in = QPlainTextEdit()
        self.content_in.setPlaceholderText("Write or generate your post caption here...")
        self.content_in.textChanged.connect(self._update_char_counter)
        form.addRow("Caption:", self.content_in)

        self.hashtags_in = QLineEdit()
        self.hashtags_in.setPlaceholderText("#AI #Python #BuildInPublic")
        self.hashtags_in.textChanged.connect(self._update_char_counter)
        form.addRow("Hashtags:", self.hashtags_in)

        self.image_url_in = QLineEdit()
        self.image_url_in.setPlaceholderText("Optional public https:// image URL (required only for Instagram API)")
        form.addRow("Image URL:", self.image_url_in)

        sched_row = QHBoxLayout()
        self.schedule_dt = QDateTimeEdit(QDateTime.currentDateTime().addSecs(3600))
        self.schedule_dt.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.schedule_dt.setCalendarPopup(True)
        self.char_label = QLabel("0 / 3000")
        self.char_label.setStyleSheet(f"font-family: {FONT_FAMILY_MONO}; color: {COLORS.text_secondary};")
        sched_row.addWidget(self.schedule_dt)
        sched_row.addStretch()
        sched_row.addWidget(self.char_label)
        form.addRow("Schedule:", sched_row)
        layout.addLayout(form, stretch=1)

        self.compose_status = QLabel("")
        self.compose_status.setObjectName("muted")
        self.compose_status.setWordWrap(True)
        layout.addWidget(self.compose_status)

        btn_row = QHBoxLayout()
        save_draft_btn = QPushButton("Save Draft")
        save_draft_btn.clicked.connect(lambda: self._save_post("draft"))

        schedule_btn = QPushButton("Schedule")
        schedule_btn.clicked.connect(lambda: self._save_post("scheduled"))

        copy_btn = QPushButton("Copy Caption")
        copy_btn.clicked.connect(self._copy_current_caption)

        open_btn = QPushButton("Open Platform")
        open_btn.clicked.connect(self._open_current_platform)

        self.publish_btn = QPushButton("Publish via API...")
        self.publish_btn.setObjectName("primaryButton")
        self.publish_btn.clicked.connect(self._on_publish_current)

        btn_row.addWidget(save_draft_btn)
        btn_row.addWidget(schedule_btn)
        btn_row.addStretch()
        btn_row.addWidget(copy_btn)
        btn_row.addWidget(open_btn)
        btn_row.addWidget(self.publish_btn)
        layout.addLayout(btn_row)
        return tab

    # ------------------------------------------------------------------
    # Tab 2: Content Calendar & Queue
    # ------------------------------------------------------------------

    def _build_queue_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("Filter:"))
        self.filter_combo = QComboBox()
        self.filter_combo.addItem("All Posts", "")
        self.filter_combo.addItem("Scheduled", "scheduled")
        self.filter_combo.addItem("Drafts", "draft")
        self.filter_combo.addItem("Posted", "posted")
        self.filter_combo.currentIndexChanged.connect(self._refresh_queue)
        filter_row.addWidget(self.filter_combo)
        filter_row.addStretch()
        refresh_btn = QPushButton("Refresh")
        refresh_btn.setObjectName("ghostButton")
        refresh_btn.clicked.connect(self._refresh_queue)
        filter_row.addWidget(refresh_btn)
        layout.addLayout(filter_row)

        self.queue_list = QListWidget()
        self.queue_list.itemDoubleClicked.connect(lambda _it: self._load_selected_into_compose())
        layout.addWidget(self.queue_list, stretch=1)

        actions = QHBoxLayout()
        edit_btn = QPushButton("Edit in Composer")
        edit_btn.clicked.connect(self._load_selected_into_compose)

        copy_open_btn = QPushButton("Copy & Open")
        copy_open_btn.clicked.connect(self._copy_and_open_selected)

        mark_posted_btn = QPushButton("Mark Posted")
        mark_posted_btn.clicked.connect(self._mark_selected_posted)

        del_btn = QPushButton("Delete")
        del_btn.setObjectName("dangerButton")
        del_btn.clicked.connect(self._delete_selected_post)

        actions.addWidget(edit_btn)
        actions.addWidget(copy_open_btn)
        actions.addWidget(mark_posted_btn)
        actions.addStretch()
        actions.addWidget(del_btn)
        layout.addLayout(actions)
        return tab

    # ------------------------------------------------------------------
    # Handlers
    # ------------------------------------------------------------------

    def _current_platform_id(self) -> str:
        return str(self.platform_combo.currentData())

    def _current_formatted_caption(self) -> str:
        return format_caption(self.content_in.toPlainText(), self.hashtags_in.text())

    def _update_char_counter(self) -> None:
        spec = get_platform_spec(self._current_platform_id())
        count = len(self._current_formatted_caption())
        self.char_label.setText(f"{count} / {spec.char_limit}")
        color = COLORS.status_error if count > spec.char_limit else COLORS.text_secondary
        self.char_label.setStyleSheet(f"font-family: {FONT_FAMILY_MONO}; color: {color};")

    def _on_generate_ai(self) -> None:
        topic = self.topic_in.text().strip()
        if not topic:
            self.compose_status.setText("Enter a topic first, then click Generate with AI.")
            return
        self.generate_btn.setEnabled(False)
        self.compose_status.setText("Drafting post with Gemini...")
        self._draft_worker = _DraftWorker(
            self._brain,
            self._current_platform_id(),
            topic,
            self.tone_combo.currentText(),
        )
        self._draft_worker.draft_ready.connect(self._on_draft_ready)
        self._draft_worker.start()

    def _on_draft_ready(self, ok: bool, payload: object) -> None:
        self._draft_worker = None
        self.generate_btn.setEnabled(True)
        if not ok:
            self.compose_status.setText(str(payload))
            return
        data = payload  # type: ignore[assignment]
        self.title_in.setText(data["title"])
        self.content_in.setPlainText(data["content"])
        self.hashtags_in.setText(data["hashtags"])
        self.compose_status.setText("Draft generated. Review it, edit if desired, then save, schedule, or publish.")

    def _save_post(self, status: str) -> None:
        body = self.content_in.toPlainText().strip()
        if not body:
            self.compose_status.setText("Post caption cannot be empty.")
            return
        plat = self._current_platform_id()
        title = self.title_in.text().strip()
        tags = self.hashtags_in.text().strip()
        sched_iso = ""
        if status == "scheduled":
            sched_iso = self.schedule_dt.dateTime().toUTC().toString(Qt.DateFormat.ISODate)

        if self._editing_post_id is not None:
            self._memory.update_social_post(
                self._editing_post_id,
                platform=plat,
                title=title,
                content=body,
                hashtags=tags,
                scheduled_at=sched_iso,
                status=status,
            )
            self._editing_post_id = None
        else:
            self._memory.add_social_post(
                plat,
                title,
                body,
                hashtags=tags,
                scheduled_at=sched_iso,
                status=status,
            )
        self._refresh_queue()
        self.compose_status.setText(
            f"Scheduled for {self.schedule_dt.dateTime().toString('yyyy-MM-dd HH:mm')} (reminder alert enabled)."
            if status == "scheduled"
            else "Saved to your Social Studio drafts."
        )

    def _copy_current_caption(self) -> None:
        caption = self._current_formatted_caption()
        if not caption:
            return
        clip = QApplication.clipboard()
        if clip is not None:
            clip.setText(caption)
        self.compose_status.setText("Copied caption + hashtags to clipboard.")

    def _open_current_platform(self) -> None:
        _ok, msg = open_platform_composer(self._current_platform_id())
        self.compose_status.setText(msg)

    def _on_publish_current(self) -> None:
        plat = self._current_platform_id()
        spec = get_platform_spec(plat)
        caption = self._current_formatted_caption()
        if not caption:
            self.compose_status.setText("Write or generate a caption before publishing.")
            return
        preview = caption if len(caption) <= 220 else caption[:217] + "..."
        if not confirm_action_dialog(
            self,
            f"Publish to {spec.display_name}",
            f"Are you sure you want ASHBORN to publish this post live to {spec.display_name}?\n\n{preview}",
            confirm_label="Publish Now",
            danger=True,
        ):
            self.compose_status.setText("Publishing cancelled.")
            return

        self.publish_btn.setEnabled(False)
        self.compose_status.setText(f"Publishing to {spec.display_name} via official API...")
        self._pub_worker = _PublishWorker(plat, caption, self.image_url_in.text().strip())
        self._pub_worker.publish_done.connect(self._on_publish_done)
        self._pub_worker.start()

    def _on_publish_done(self, result) -> None:
        self._pub_worker = None
        self.publish_btn.setEnabled(True)
        self.compose_status.setText(result.message)
        if result.ok:
            if self._editing_post_id is not None:
                self._memory.mark_social_post_status(self._editing_post_id, "posted", result.published_url)
                self._editing_post_id = None
            else:
                self._memory.add_social_post(
                    result.platform,
                    self.title_in.text().strip(),
                    self.content_in.toPlainText().strip(),
                    hashtags=self.hashtags_in.text().strip(),
                    status="posted",
                )
            self._refresh_queue()

    def _selected_post(self) -> SocialPost | None:
        item = self.queue_list.currentItem()
        if item is None:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _refresh_queue(self) -> None:
        self.queue_list.clear()
        status_filter = str(self.filter_combo.currentData()) or None
        for post in self._memory.list_social_posts(status=status_filter):
            when = f"  ·  due {post.scheduled_at[:16].replace('T', ' ')}Z" if post.scheduled_at else ""
            item = QListWidgetItem(f"[{post.status.upper()} · {post.platform.upper()}]  {post.title}{when}")
            item.setData(Qt.ItemDataRole.UserRole, post)
            item.setToolTip(format_caption(post.content, post.hashtags))
            self.queue_list.addItem(item)

    def _load_selected_into_compose(self) -> None:
        post = self._selected_post()
        if post is None:
            return
        self._editing_post_id = post.id
        idx = self.platform_combo.findData(post.platform)
        if idx >= 0:
            self.platform_combo.setCurrentIndex(idx)
        self.title_in.setText(post.title)
        self.content_in.setPlainText(post.content)
        self.hashtags_in.setText(post.hashtags)
        self.tabs.setCurrentIndex(0)
        self.compose_status.setText(f"Editing post #{post.id} ({post.status}).")

    def _copy_and_open_selected(self) -> None:
        post = self._selected_post()
        if post is None:
            return
        clip = QApplication.clipboard()
        if clip is not None:
            clip.setText(format_caption(post.content, post.hashtags))
        _ok, msg = open_platform_composer(post.platform)
        self.compose_status.setText(f"Copied caption. {msg}")

    def _mark_selected_posted(self) -> None:
        post = self._selected_post()
        if post is None:
            return
        self._memory.mark_social_post_status(post.id, "posted")
        self._refresh_queue()

    def _delete_selected_post(self) -> None:
        post = self._selected_post()
        if post is None:
            return
        if confirm_action_dialog(
            self,
            "Delete Social Post",
            f"Delete '{post.title}' from Social Studio?",
            confirm_label="Delete",
            danger=True,
        ):
            self._memory.delete_social_post(post.id)
            self._refresh_queue()
