"""SQLite memory store for ASHBORN conversations and user preferences.

API credentials and secrets are explicitly kept out of this database and
must remain in `.env` only.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from core.config import DEFAULT_DB_PATH

VALID_ROLES: tuple[str, ...] = ("user", "assistant", "system")

_FORBIDDEN_PREF_TOKENS: tuple[str, ...] = (
    "api_key",
    "apikey",
    "secret",
    "password",
    "access_token",
    "auth_token",
    "credential",
    "private_key",
)

DEFAULT_CONVERSATION_TITLE = "New Conversation"
_AUTO_TITLE_MAX_LEN = 48


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _truncate_title(text: str, max_len: int = _AUTO_TITLE_MAX_LEN) -> str:
    cleaned = " ".join(text.strip().split())
    if not cleaned:
        return DEFAULT_CONVERSATION_TITLE
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 3].rstrip() + "..."


def _assert_safe_preference_key(key: str) -> None:
    normalized = key.strip().lower()
    if not normalized:
        raise ValueError("Preference key cannot be empty.")
    for token in _FORBIDDEN_PREF_TOKENS:
        if token in normalized:
            raise ValueError(
                f"Refusing to store sensitive key '{key}' in SQLite. "
                "Keep credentials in .env instead."
            )


@dataclass(frozen=True)
class Conversation:
    """Metadata describing a saved conversation thread."""

    id: int
    title: str
    created_at: str
    updated_at: str
    message_count: int = 0


@dataclass(frozen=True)
class Message:
    """Single chat message belonging to a conversation."""

    id: int
    conversation_id: int
    role: str
    content: str
    created_at: str


@dataclass(frozen=True)
class Note:
    """Saved personal note stored in SQLite."""

    id: int
    title: str
    content: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class Reminder:
    """Timed reminder or countdown alert stored in SQLite."""

    id: int
    message: str
    due_at: str
    done: bool
    created_at: str


VALID_SOCIAL_PLATFORMS: tuple[str, ...] = ("linkedin", "x", "instagram", "youtube")
VALID_SOCIAL_STATUSES: tuple[str, ...] = ("draft", "scheduled", "posted")


@dataclass(frozen=True)
class SocialPost:
    """Draft, scheduled, or published social media post (no credentials stored)."""

    id: int
    platform: str
    title: str
    content: str
    hashtags: str
    scheduled_at: str
    status: str
    published_url: str
    created_at: str
    updated_at: str


class MemoryStore:
    """Thread-safe SQLite storage for conversations, messages, and preferences."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self._lock = threading.RLock()
        if db_path is None:
            resolved: str | Path = DEFAULT_DB_PATH
        elif str(db_path) == ":memory:":
            resolved = ":memory:"
        else:
            resolved = Path(db_path)

        if isinstance(resolved, Path):
            resolved.parent.mkdir(parents=True, exist_ok=True)

        self.db_path = resolved
        self._conn = sqlite3.connect(
            str(resolved),
            timeout=10.0,
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        self._initialize_schema()

    def _initialize_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON;")
            if self.db_path != ":memory:":
                self._conn.execute("PRAGMA journal_mode = WAL;")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id INTEGER NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant', 'system')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (conversation_id)
                        REFERENCES conversations(id)
                        ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_messages_conversation_id
                    ON messages(conversation_id, id);

                CREATE TABLE IF NOT EXISTS preferences (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    message TEXT NOT NULL,
                    due_at TEXT NOT NULL,
                    done INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS social_posts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    platform TEXT NOT NULL CHECK(platform IN ('linkedin', 'x', 'instagram', 'youtube')),
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    hashtags TEXT NOT NULL DEFAULT '',
                    scheduled_at TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL CHECK(status IN ('draft', 'scheduled', 'posted')) DEFAULT 'draft',
                    published_url TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        with self._lock:
            self._conn.close()

    def __enter__(self) -> "MemoryStore":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Conversations
    # ------------------------------------------------------------------

    def create_conversation(self, title: str = DEFAULT_CONVERSATION_TITLE) -> Conversation:
        """Create and return a new conversation."""
        clean_title = title.strip() or DEFAULT_CONVERSATION_TITLE
        now = _utc_now_iso()
        with self._lock:
            cursor = self._conn.execute(
                """
                INSERT INTO conversations (title, created_at, updated_at)
                VALUES (?, ?, ?)
                """,
                (clean_title, now, now),
            )
            self._conn.commit()
            conv_id = int(cursor.lastrowid)
        return Conversation(
            id=conv_id,
            title=clean_title,
            created_at=now,
            updated_at=now,
            message_count=0,
        )

    def list_conversations(self, limit: int = 100) -> list[Conversation]:
        """Return saved conversations ordered by most recently updated."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT
                    c.id,
                    c.title,
                    c.created_at,
                    c.updated_at,
                    COUNT(m.id) AS message_count
                FROM conversations c
                LEFT JOIN messages m ON m.conversation_id = c.id
                GROUP BY c.id
                ORDER BY c.updated_at DESC, c.id DESC
                LIMIT ?
                """,
                (max(1, limit),),
            ).fetchall()
        return [
            Conversation(
                id=row["id"],
                title=row["title"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                message_count=row["message_count"],
            )
            for row in rows
        ]

    def get_conversation(self, conversation_id: int) -> Conversation | None:
        """Fetch a single conversation by ID, or None if not found."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT
                    c.id,
                    c.title,
                    c.created_at,
                    c.updated_at,
                    COUNT(m.id) AS message_count
                FROM conversations c
                LEFT JOIN messages m ON m.conversation_id = c.id
                WHERE c.id = ?
                GROUP BY c.id
                """,
                (conversation_id,),
            ).fetchone()
        if row is None:
            return None
        return Conversation(
            id=row["id"],
            title=row["title"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            message_count=row["message_count"],
        )

    def rename_conversation(self, conversation_id: int, new_title: str) -> bool:
        """Rename an existing conversation. Returns True if a row was updated."""
        clean_title = new_title.strip()
        if not clean_title:
            raise ValueError("Conversation title cannot be empty.")
        now = _utc_now_iso()
        with self._lock:
            cursor = self._conn.execute(
                """
                UPDATE conversations
                SET title = ?, updated_at = ?
                WHERE id = ?
                """,
                (clean_title, now, conversation_id),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def delete_conversation(self, conversation_id: int) -> bool:
        """Delete a conversation and all of its messages (via cascade)."""
        with self._lock:
            cursor = self._conn.execute(
                "DELETE FROM conversations WHERE id = ?",
                (conversation_id,),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def clear_all_conversations(self) -> int:
        """Delete every saved conversation and message. Returns deleted count."""
        with self._lock:
            cursor = self._conn.execute("DELETE FROM conversations")
            self._conn.commit()
            return cursor.rowcount

    # ------------------------------------------------------------------
    # Messages
    # ------------------------------------------------------------------

    def add_message(self, conversation_id: int, role: str, content: str) -> Message:
        """Append a message to a conversation and refresh its timestamp."""
        normalized_role = role.strip().lower()
        if normalized_role not in VALID_ROLES:
            raise ValueError(f"Invalid role '{role}'. Expected one of {VALID_ROLES}.")
        text = content.strip()
        if not text:
            raise ValueError("Message content cannot be empty.")

        now = _utc_now_iso()
        with self._lock:
            conv_row = self._conn.execute(
                "SELECT id, title FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if conv_row is None:
                raise LookupError(f"Conversation {conversation_id} does not exist.")

            cursor = self._conn.execute(
                """
                INSERT INTO messages (conversation_id, role, content, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (conversation_id, normalized_role, text, now),
            )
            msg_id = int(cursor.lastrowid)

            # Auto-title new conversations from the first user prompt.
            if normalized_role == "user" and conv_row["title"] == DEFAULT_CONVERSATION_TITLE:
                self._conn.execute(
                    "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
                    (_truncate_title(text), now, conversation_id),
                )
            else:
                self._conn.execute(
                    "UPDATE conversations SET updated_at = ? WHERE id = ?",
                    (now, conversation_id),
                )
            self._conn.commit()

        return Message(
            id=msg_id,
            conversation_id=conversation_id,
            role=normalized_role,
            content=text,
            created_at=now,
        )

    def get_messages(self, conversation_id: int, limit: int | None = None) -> list[Message]:
        """Return messages for a conversation in chronological order.

        When `limit` is specified, the most recent `limit` messages are returned
        still ordered oldest-to-newest (ideal for AI context windows).
        """
        with self._lock:
            if limit is None:
                rows = self._conn.execute(
                    """
                    SELECT id, conversation_id, role, content, created_at
                    FROM messages
                    WHERE conversation_id = ?
                    ORDER BY id ASC
                    """,
                    (conversation_id,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT id, conversation_id, role, content, created_at
                    FROM (
                        SELECT id, conversation_id, role, content, created_at
                        FROM messages
                        WHERE conversation_id = ?
                        ORDER BY id DESC
                        LIMIT ?
                    )
                    ORDER BY id ASC
                    """,
                    (conversation_id, max(1, limit)),
                ).fetchall()

        return [
            Message(
                id=row["id"],
                conversation_id=row["conversation_id"],
                role=row["role"],
                content=row["content"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    # ------------------------------------------------------------------
    # Preferences
    # ------------------------------------------------------------------

    def set_preference(self, key: str, value: Any) -> None:
        """Store a JSON-serializable user preference (non-secret only)."""
        _assert_safe_preference_key(key)
        clean_key = key.strip()
        serialized = json.dumps(value)
        now = _utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO preferences (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (clean_key, serialized, now),
            )
            self._conn.commit()

    def get_preference(self, key: str, default: Any = None) -> Any:
        """Retrieve a preference by key, or `default` if absent."""
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM preferences WHERE key = ?",
                (key.strip(),),
            ).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except json.JSONDecodeError:
            return row["value"]

    def get_all_preferences(self) -> dict[str, Any]:
        """Return all saved preferences as a dictionary."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT key, value FROM preferences ORDER BY key ASC"
            ).fetchall()
        result: dict[str, Any] = {}
        for row in rows:
            try:
                result[row["key"]] = json.loads(row["value"])
            except json.JSONDecodeError:
                result[row["key"]] = row["value"]
        return result

    def delete_preference(self, key: str) -> bool:
        """Remove a saved preference. Returns True if a row was deleted."""
        with self._lock:
            cursor = self._conn.execute(
                "DELETE FROM preferences WHERE key = ?",
                (key.strip(),),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    # ------------------------------------------------------------------
    # Notes
    # ------------------------------------------------------------------

    def add_note(self, title: str, content: str) -> Note:
        """Save a new personal note."""
        clean_content = content.strip()
        if not clean_content:
            raise ValueError("Note content cannot be empty.")
        clean_title = title.strip() or _truncate_title(clean_content, 40)
        now = _utc_now_iso()
        with self._lock:
            cursor = self._conn.execute(
                """
                INSERT INTO notes (title, content, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (clean_title, clean_content, now, now),
            )
            self._conn.commit()
            note_id = int(cursor.lastrowid)
        return Note(id=note_id, title=clean_title, content=clean_content, created_at=now, updated_at=now)

    def list_notes(self, limit: int = 50) -> list[Note]:
        """List saved notes ordered most recently updated first."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, title, content, created_at, updated_at
                FROM notes
                ORDER BY updated_at DESC, id DESC
                LIMIT ?
                """,
                (max(1, limit),),
            ).fetchall()
        return [
            Note(
                id=row["id"],
                title=row["title"],
                content=row["content"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    def delete_note(self, note_id: int) -> bool:
        """Delete a note by ID. Returns True if deleted."""
        with self._lock:
            cursor = self._conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            self._conn.commit()
            return cursor.rowcount > 0

    # ------------------------------------------------------------------
    # Reminders & Timers
    # ------------------------------------------------------------------

    def add_reminder(self, message: str, minutes_from_now: float) -> Reminder:
        """Create a reminder due `minutes_from_now` minutes from UTC now."""
        clean_msg = message.strip()
        if not clean_msg:
            raise ValueError("Reminder message cannot be empty.")
        delay_mins = max(0.05, min(525600.0, float(minutes_from_now)))
        now_dt = datetime.now(timezone.utc)
        due_dt = now_dt + timedelta(minutes=delay_mins)
        now = now_dt.isoformat(timespec="seconds")
        due_iso = due_dt.isoformat(timespec="seconds")
        with self._lock:
            cursor = self._conn.execute(
                """
                INSERT INTO reminders (message, due_at, done, created_at)
                VALUES (?, ?, 0, ?)
                """,
                (clean_msg, due_iso, now),
            )
            self._conn.commit()
            rem_id = int(cursor.lastrowid)
        return Reminder(id=rem_id, message=clean_msg, due_at=due_iso, done=False, created_at=now)

    def list_reminders(self, *, include_done: bool = False, limit: int = 50) -> list[Reminder]:
        """List reminders ordered soonest due first."""
        with self._lock:
            if include_done:
                rows = self._conn.execute(
                    """
                    SELECT id, message, due_at, done, created_at
                    FROM reminders
                    ORDER BY done ASC, due_at ASC
                    LIMIT ?
                    """,
                    (max(1, limit),),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT id, message, due_at, done, created_at
                    FROM reminders
                    WHERE done = 0
                    ORDER BY due_at ASC
                    LIMIT ?
                    """,
                    (max(1, limit),),
                ).fetchall()
        return [
            Reminder(
                id=row["id"],
                message=row["message"],
                due_at=row["due_at"],
                done=bool(row["done"]),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def get_due_reminders(self, now_iso: str | None = None) -> list[Reminder]:
        """Return pending reminders whose `due_at` has passed."""
        cutoff = now_iso or _utc_now_iso()
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, message, due_at, done, created_at
                FROM reminders
                WHERE done = 0 AND due_at <= ?
                ORDER BY due_at ASC
                """,
                (cutoff,),
            ).fetchall()
        return [
            Reminder(
                id=row["id"],
                message=row["message"],
                due_at=row["due_at"],
                done=bool(row["done"]),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def mark_reminder_done(self, reminder_id: int) -> bool:
        """Mark a reminder completed. Returns True if updated."""
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE reminders SET done = 1 WHERE id = ?",
                (reminder_id,),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def delete_reminder(self, reminder_id: int) -> bool:
        """Delete a reminder by ID. Returns True if deleted."""
        with self._lock:
            cursor = self._conn.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
            self._conn.commit()
            return cursor.rowcount > 0

    # ------------------------------------------------------------------
    # Social Media Content Calendar & Drafts
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_social_post(row: sqlite3.Row) -> SocialPost:
        return SocialPost(
            id=row["id"],
            platform=row["platform"],
            title=row["title"],
            content=row["content"],
            hashtags=row["hashtags"],
            scheduled_at=row["scheduled_at"],
            status=row["status"],
            published_url=row["published_url"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def add_social_post(
        self,
        platform: str,
        title: str,
        content: str,
        *,
        hashtags: str = "",
        scheduled_at: str = "",
        status: str = "draft",
    ) -> SocialPost:
        plat = platform.strip().lower()
        if plat not in VALID_SOCIAL_PLATFORMS:
            raise ValueError(f"Unsupported platform '{platform}'. Use one of {VALID_SOCIAL_PLATFORMS}.")
        stat = status.strip().lower()
        if stat not in VALID_SOCIAL_STATUSES:
            raise ValueError(f"Unsupported status '{status}'. Use one of {VALID_SOCIAL_STATUSES}.")
        body = content.strip()
        if not body:
            raise ValueError("Post content cannot be empty.")
        clean_title = title.strip() or _truncate_title(body, 40)
        clean_tags = hashtags.strip()
        clean_sched = scheduled_at.strip()
        now = _utc_now_iso()
        with self._lock:
            cursor = self._conn.execute(
                """
                INSERT INTO social_posts (platform, title, content, hashtags, scheduled_at, status, published_url, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, '', ?, ?)
                """,
                (plat, clean_title, body, clean_tags, clean_sched, stat, now, now),
            )
            self._conn.commit()
            post_id = int(cursor.lastrowid)
        return SocialPost(
            id=post_id,
            platform=plat,
            title=clean_title,
            content=body,
            hashtags=clean_tags,
            scheduled_at=clean_sched,
            status=stat,
            published_url="",
            created_at=now,
            updated_at=now,
        )

    def update_social_post(
        self,
        post_id: int,
        *,
        platform: str,
        title: str,
        content: str,
        hashtags: str = "",
        scheduled_at: str = "",
        status: str = "draft",
    ) -> bool:
        plat = platform.strip().lower()
        stat = status.strip().lower()
        if plat not in VALID_SOCIAL_PLATFORMS or stat not in VALID_SOCIAL_STATUSES:
            raise ValueError("Invalid platform or status.")
        body = content.strip()
        if not body:
            raise ValueError("Post content cannot be empty.")
        now = _utc_now_iso()
        with self._lock:
            cursor = self._conn.execute(
                """
                UPDATE social_posts
                SET platform = ?, title = ?, content = ?, hashtags = ?, scheduled_at = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (plat, title.strip() or _truncate_title(body, 40), body, hashtags.strip(), scheduled_at.strip(), stat, now, post_id),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def list_social_posts(
        self,
        *,
        status: str | None = None,
        platform: str | None = None,
        limit: int = 100,
    ) -> list[SocialPost]:
        clauses: list[str] = []
        params: list[Any] = []
        if status and status.strip().lower() in VALID_SOCIAL_STATUSES:
            clauses.append("status = ?")
            params.append(status.strip().lower())
        if platform and platform.strip().lower() in VALID_SOCIAL_PLATFORMS:
            clauses.append("platform = ?")
            params.append(platform.strip().lower())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, limit))
        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT * FROM social_posts
                {where}
                ORDER BY
                    CASE status WHEN 'scheduled' THEN 0 WHEN 'draft' THEN 1 ELSE 2 END,
                    CASE WHEN scheduled_at = '' THEN updated_at ELSE scheduled_at END ASC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()
        return [self._row_to_social_post(r) for r in rows]

    def get_due_social_posts(self, now_iso: str | None = None) -> list[SocialPost]:
        cutoff = now_iso or _utc_now_iso()
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM social_posts
                WHERE status = 'scheduled' AND scheduled_at != '' AND scheduled_at <= ?
                ORDER BY scheduled_at ASC
                """,
                (cutoff,),
            ).fetchall()
        return [self._row_to_social_post(r) for r in rows]

    def mark_social_post_status(self, post_id: int, status: str, published_url: str = "") -> bool:
        stat = status.strip().lower()
        if stat not in VALID_SOCIAL_STATUSES:
            raise ValueError(f"Unsupported status '{status}'.")
        now = _utc_now_iso()
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE social_posts SET status = ?, published_url = ?, updated_at = ? WHERE id = ?",
                (stat, published_url.strip(), now, post_id),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def delete_social_post(self, post_id: int) -> bool:
        with self._lock:
            cursor = self._conn.execute("DELETE FROM social_posts WHERE id = ?", (post_id,))
            self._conn.commit()
            return cursor.rowcount > 0
