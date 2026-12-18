"""Initial tests for TaskMate's database foundation."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from database.database_manager import DatabaseManager


class DatabaseManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "test_taskmate.db"
        self.database = DatabaseManager(db_path)
        self.database.initialize()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def create_user(self, username: str = "student01") -> int:
        return self.database.insert(
            """INSERT INTO users (username, password_hash, password_salt)
               VALUES (?, ?, ?)""",
            (username, "example-hash", "example-salt"),
        )

    def test_initialize_creates_expected_tables(self) -> None:
        rows = self.database.fetch_all(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
        table_names = {row["name"] for row in rows}
        self.assertTrue({"users", "tasks", "messages"}.issubset(table_names))

    def test_insert_and_fetch_user(self) -> None:
        user_id = self.create_user()
        user = self.database.fetch_one(
            "SELECT id, username FROM users WHERE id = ?", (user_id,)
        )
        self.assertIsNotNone(user)
        self.assertEqual(user["username"], "student01")

    def test_username_is_unique_case_insensitively(self) -> None:
        self.create_user("Student01")
        with self.assertRaises(sqlite3.IntegrityError):
            self.create_user("student01")

    def test_task_must_reference_existing_user(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            self.database.insert(
                "INSERT INTO tasks (title, created_by) VALUES (?, ?)",
                ("Test task", 9999),
            )

    def test_task_can_be_created_and_read(self) -> None:
        user_id = self.create_user()
        task_id = self.database.insert(
            "INSERT INTO tasks (title, created_by) VALUES (?, ?)",
            ("Finish PBO project", user_id),
        )
        task = self.database.fetch_one(
            "SELECT title, status, priority FROM tasks WHERE id = ?", (task_id,)
        )
        self.assertEqual(task["title"], "Finish PBO project")
        self.assertEqual(task["status"], "TODO")
        self.assertEqual(task["priority"], "MEDIUM")

    def test_invalid_task_status_is_rejected(self) -> None:
        user_id = self.create_user()
        with self.assertRaises(sqlite3.IntegrityError):
            self.database.insert(
                "INSERT INTO tasks (title, status, created_by) VALUES (?, ?, ?)",
                ("Invalid task", "STARTED", user_id),
            )

    def test_message_can_be_created(self) -> None:
        user_id = self.create_user()
        message_id = self.database.insert(
            "INSERT INTO messages (sender_id, content) VALUES (?, ?)",
            (user_id, "Hello, team!"),
        )
        message = self.database.fetch_one(
            "SELECT content FROM messages WHERE id = ?", (message_id,)
        )
        self.assertEqual(message["content"], "Hello, team!")


if __name__ == "__main__":
    unittest.main(verbosity=2)
