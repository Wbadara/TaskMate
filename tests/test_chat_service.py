"""Unit tests for TaskMate chat validation and message persistence."""

import tempfile
import unittest
from pathlib import Path

from database.database_manager import DatabaseManager
from server.chat_service import ChatError, ChatService


class ChatServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = DatabaseManager(Path(self.temp_dir.name) / "chat.db")
        self.database.initialize()
        self.service = ChatService(self.database)
        self.user_id = self.database.insert(
            "INSERT INTO users (username, password_hash, password_salt) VALUES (?, ?, ?)",
            ("student01", "test-hash", "test-salt"),
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_send_message_persists_sender_and_content(self) -> None:
        message = self.service.send_message(self.user_id, "  Hello, team!  ")
        self.assertEqual(message["sender_id"], self.user_id)
        self.assertEqual(message["sender_username"], "student01")
        self.assertEqual(message["content"], "Hello, team!")
        self.assertGreater(message["id"], 0)
        self.assertTrue(message["created_at"])

    def test_get_messages_returns_chronological_history(self) -> None:
        first = self.service.send_message(self.user_id, "First")
        second = self.service.send_message(self.user_id, "Second")
        history = self.service.get_messages()
        self.assertEqual([item["id"] for item in history], [first["id"], second["id"]])

    def test_get_messages_limits_to_latest_items(self) -> None:
        for content in ("First", "Second", "Third"):
            self.service.send_message(self.user_id, content)
        history = self.service.get_messages(limit=2)
        self.assertEqual([item["content"] for item in history], ["Second", "Third"])

    def test_blank_message_is_rejected(self) -> None:
        with self.assertRaises(ChatError) as context:
            self.service.send_message(self.user_id, "   ")
        self.assertEqual(context.exception.code, "INVALID_MESSAGE")

    def test_non_text_message_is_rejected(self) -> None:
        with self.assertRaises(ChatError) as context:
            self.service.send_message(self.user_id, 123)  # type: ignore[arg-type]
        self.assertEqual(context.exception.code, "INVALID_MESSAGE")

    def test_oversized_message_is_rejected(self) -> None:
        with self.assertRaises(ChatError) as context:
            self.service.send_message(self.user_id, "x" * (self.service.MAX_CONTENT_LENGTH + 1))
        self.assertEqual(context.exception.code, "MESSAGE_TOO_LONG")

    def test_invalid_history_limit_is_rejected(self) -> None:
        for invalid in (True, 0, -1, 201, "10"):
            with self.subTest(limit=invalid):
                with self.assertRaises(ChatError) as context:
                    self.service.get_messages(invalid)  # type: ignore[arg-type]
                self.assertEqual(context.exception.code, "INVALID_LIMIT")


    def test_unicode_message_is_preserved(self) -> None:
        message = self.service.send_message(self.user_id, "TaskMate 👋 你好")
        self.assertEqual(message["content"], "TaskMate 👋 你好")

    def test_nonexistent_sender_is_rejected(self) -> None:
        with self.assertRaises(ChatError) as context:
            self.service.send_message(9999, "Hello")
        self.assertEqual(context.exception.code, "USER_NOT_FOUND")


if __name__ == "__main__":
    unittest.main(verbosity=2)
