"""Business rules and persistence operations for TaskMate chat messages."""

from __future__ import annotations

import sqlite3
from typing import Any

from database.database_manager import DatabaseManager
from shared.models import ChatMessage


class ChatError(ValueError):
    """A chat validation or persistence error safe to report to a client."""

    def __init__(self, message: str, code: str = "CHAT_ERROR") -> None:
        super().__init__(message)
        self.code = code


class ChatService:
    """Store shared chat messages and return them in chronological order."""

    MAX_CONTENT_LENGTH = 2_000
    DEFAULT_HISTORY_LIMIT = 100
    MAX_HISTORY_LIMIT = 200

    def __init__(self, database: DatabaseManager) -> None:
        self.database = database

    @staticmethod
    def _validate_user_id(user_id: Any) -> int:
        if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
            raise ChatError("A valid sender user ID is required.", "INVALID_USER_ID")
        return user_id

    @classmethod
    def _validate_content(cls, content: Any) -> str:
        if not isinstance(content, str):
            raise ChatError("Message content must be text.", "INVALID_MESSAGE")
        normalized = content.strip()
        if not normalized:
            raise ChatError("Message content cannot be empty.", "INVALID_MESSAGE")
        if len(normalized) > cls.MAX_CONTENT_LENGTH:
            raise ChatError(
                f"Message content must be at most {cls.MAX_CONTENT_LENGTH} characters.",
                "MESSAGE_TOO_LONG",
            )
        return normalized

    @classmethod
    def _validate_limit(cls, limit: Any) -> int:
        if limit is None:
            return cls.DEFAULT_HISTORY_LIMIT
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ChatError("Message history limit must be an integer.", "INVALID_LIMIT")
        if not 1 <= limit <= cls.MAX_HISTORY_LIMIT:
            raise ChatError(
                f"Message history limit must be between 1 and {cls.MAX_HISTORY_LIMIT}.",
                "INVALID_LIMIT",
            )
        return limit

    @staticmethod
    def _message_query() -> str:
        return """SELECT m.id, m.sender_id, m.content, m.created_at,
                         u.username AS sender_username
                  FROM messages AS m
                  JOIN users AS u ON u.id = m.sender_id"""

    def send_message(self, sender_id: int, content: str) -> dict[str, Any]:
        """Validate and persist a chat message, returning its public data."""
        sender_id = self._validate_user_id(sender_id)
        normalized_content = self._validate_content(content)
        try:
            message_id = self.database.insert(
                "INSERT INTO messages (sender_id, content) VALUES (?, ?)",
                (sender_id, normalized_content),
            )
        except sqlite3.IntegrityError as exc:
            raise ChatError("The sender account does not exist.", "USER_NOT_FOUND") from exc

        record = self.database.fetch_one(
            self._message_query() + " WHERE m.id = ?", (message_id,)
        )
        if record is None:
            raise RuntimeError("The saved chat message could not be loaded.")
        return ChatMessage.from_record(record).to_dict()

    def get_messages(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Return the latest messages in chronological order (oldest first)."""
        valid_limit = self._validate_limit(limit)
        rows = self.database.fetch_all(
            self._message_query() + " ORDER BY m.id DESC LIMIT ?",
            (valid_limit,),
        )
        rows.reverse()
        return [ChatMessage.from_record(row).to_dict() for row in rows]
