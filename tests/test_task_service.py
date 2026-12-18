"""Unit tests for TaskMate task validation, persistence, and permissions."""

import tempfile
import unittest
from pathlib import Path

from database.database_manager import DatabaseManager
from server.task_service import TaskError, TaskService


class TaskServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = DatabaseManager(Path(self.temp_dir.name) / "tasks.db")
        self.database.initialize()
        self.service = TaskService(self.database)
        self.owner_id = self._create_user("owner01")
        self.other_id = self._create_user("other01")

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _create_user(self, username: str) -> int:
        return self.database.insert(
            "INSERT INTO users (username, password_hash, password_salt) VALUES (?, ?, ?)",
            (username, "test-hash", "test-salt"),
        )

    def _create_task(self) -> dict:
        return self.service.create_task(
            self.owner_id,
            {"title": "Finish PBO", "description": "Socket project", "priority": "HIGH"},
        )

    def test_create_task_uses_expected_defaults_and_owner(self) -> None:
        task = self.service.create_task(self.owner_id, {"title": "  Review OOP  "})
        self.assertEqual(task["title"], "Review OOP")
        self.assertEqual(task["description"], "")
        self.assertEqual(task["status"], "TODO")
        self.assertEqual(task["priority"], "MEDIUM")
        self.assertEqual(task["created_by"], self.owner_id)
        self.assertEqual(task["created_by_username"], "owner01")

    def test_get_tasks_returns_shared_tasks(self) -> None:
        self._create_task()
        self.assertEqual(len(self.service.get_tasks()), 1)

    def test_create_task_rejects_blank_title(self) -> None:
        with self.assertRaises(TaskError) as context:
            self.service.create_task(self.owner_id, {"title": "  "})
        self.assertEqual(context.exception.code, "INVALID_TITLE")

    def test_create_task_rejects_invalid_priority(self) -> None:
        with self.assertRaises(TaskError) as context:
            self.service.create_task(self.owner_id, {"title": "Task", "priority": "URGENT"})
        self.assertEqual(context.exception.code, "INVALID_PRIORITY")

    def test_create_task_rejects_unknown_fields(self) -> None:
        with self.assertRaises(TaskError) as context:
            self.service.create_task(self.owner_id, {"title": "Task", "created_by": self.other_id})
        self.assertEqual(context.exception.code, "INVALID_FIELDS")

    def test_owner_can_update_task_details(self) -> None:
        task = self._create_task()
        updated = self.service.update_task(
            task["id"], self.owner_id, {"title": "Updated title", "priority": "LOW"}
        )
        self.assertEqual(updated["title"], "Updated title")
        self.assertEqual(updated["priority"], "LOW")

    def test_other_user_can_change_status_but_not_task_details(self) -> None:
        task = self._create_task()
        updated = self.service.update_task(task["id"], self.other_id, {"status": "DONE"})
        self.assertEqual(updated["status"], "DONE")
        with self.assertRaises(TaskError) as context:
            self.service.update_task(task["id"], self.other_id, {"title": "Hijacked"})
        self.assertEqual(context.exception.code, "FORBIDDEN")

    def test_other_user_cannot_delete_task(self) -> None:
        task = self._create_task()
        with self.assertRaises(TaskError) as context:
            self.service.delete_task(task["id"], self.other_id)
        self.assertEqual(context.exception.code, "FORBIDDEN")
        self.assertEqual(len(self.service.get_tasks()), 1)

    def test_owner_can_delete_task(self) -> None:
        task = self._create_task()
        result = self.service.delete_task(task["id"], self.owner_id)
        self.assertEqual(result, {"task_id": task["id"]})
        self.assertEqual(self.service.get_tasks(), [])

    def test_missing_task_returns_not_found(self) -> None:
        with self.assertRaises(TaskError) as context:
            self.service.update_task(999, self.owner_id, {"status": "DONE"})
        self.assertEqual(context.exception.code, "TASK_NOT_FOUND")

    def test_empty_update_is_rejected(self) -> None:
        task = self._create_task()
        with self.assertRaises(TaskError) as context:
            self.service.update_task(task["id"], self.owner_id, {})
        self.assertEqual(context.exception.code, "INVALID_INPUT")


if __name__ == "__main__":
    unittest.main(verbosity=2)
