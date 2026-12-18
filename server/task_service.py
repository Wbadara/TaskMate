"""Business rules and persistence operations for TaskMate tasks."""

from __future__ import annotations

import sqlite3
from typing import Any

from database.database_manager import DatabaseManager
from shared.models import Task, TaskPriority, TaskStatus


class TaskError(ValueError):
    """A task validation or authorization error safe to return to a client."""

    def __init__(self, message: str, code: str = "TASK_ERROR") -> None:
        super().__init__(message)
        self.code = code


class TaskService:
    """Create, read, update, and delete shared tasks.

    All authenticated users may view tasks and change a task's status. Only the
    user who created a task may change its title, description, priority, or
    delete it. The service is the single place where those rules are enforced.
    """

    ALLOWED_UPDATE_FIELDS = {"title", "description", "status", "priority"}
    OWNER_ONLY_FIELDS = {"title", "description", "priority"}
    MAX_TITLE_LENGTH = 120
    MAX_DESCRIPTION_LENGTH = 2_000

    def __init__(self, database: DatabaseManager) -> None:
        self.database = database

    @staticmethod
    def _validate_user_id(user_id: Any) -> int:
        if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
            raise TaskError("A valid authenticated user is required.", "INVALID_USER")
        return user_id

    @staticmethod
    def _validate_task_id(task_id: Any) -> int:
        if isinstance(task_id, bool) or not isinstance(task_id, int) or task_id <= 0:
            raise TaskError("task_id must be a positive integer.", "INVALID_TASK_ID")
        return task_id

    @classmethod
    def _validate_title(cls, title: Any) -> str:
        if not isinstance(title, str):
            raise TaskError("Task title must be text.", "INVALID_TITLE")
        value = title.strip()
        if not value:
            raise TaskError("Task title cannot be empty.", "INVALID_TITLE")
        if len(value) > cls.MAX_TITLE_LENGTH:
            raise TaskError(
                f"Task title must be at most {cls.MAX_TITLE_LENGTH} characters.",
                "INVALID_TITLE",
            )
        return value

    @classmethod
    def _validate_description(cls, description: Any) -> str:
        if not isinstance(description, str):
            raise TaskError("Task description must be text.", "INVALID_DESCRIPTION")
        value = description.strip()
        if len(value) > cls.MAX_DESCRIPTION_LENGTH:
            raise TaskError(
                f"Task description must be at most {cls.MAX_DESCRIPTION_LENGTH} characters.",
                "INVALID_DESCRIPTION",
            )
        return value

    @staticmethod
    def _validate_choice(value: Any, enum_type: type[TaskStatus] | type[TaskPriority], field: str) -> str:
        if not isinstance(value, str):
            raise TaskError(f"{field} must be text.", f"INVALID_{field.upper()}")
        normalized = value.strip().upper()
        allowed = {item.value for item in enum_type}
        if normalized not in allowed:
            readable = ", ".join(sorted(allowed))
            raise TaskError(
                f"{field} must be one of: {readable}.",
                f"INVALID_{field.upper()}",
            )
        return normalized

    @staticmethod
    def _task_query() -> str:
        return """SELECT t.id, t.title, t.description, t.status, t.priority,
                         t.created_by, u.username AS created_by_username,
                         t.created_at, t.updated_at
                  FROM tasks AS t
                  JOIN users AS u ON u.id = t.created_by"""

    def get_tasks(self) -> list[dict[str, Any]]:
        """Return all shared tasks, newest-updated first."""
        rows = self.database.fetch_all(
            self._task_query() + " ORDER BY t.updated_at DESC, t.id DESC"
        )
        return [Task.from_record(row).to_dict() for row in rows]

    def create_task(self, user_id: int, task_data: dict[str, Any]) -> dict[str, Any]:
        """Create a task owned by the authenticated user."""
        user_id = self._validate_user_id(user_id)
        if not isinstance(task_data, dict):
            raise TaskError("Task data must be an object.", "INVALID_INPUT")

        allowed = {"title", "description", "priority"}
        unknown = set(task_data) - allowed
        if unknown:
            raise TaskError(
                f"Unsupported task field(s): {', '.join(sorted(unknown))}.",
                "INVALID_FIELDS",
            )

        title = self._validate_title(task_data.get("title"))
        description = self._validate_description(task_data.get("description", ""))
        priority = self._validate_choice(
            task_data.get("priority", TaskPriority.MEDIUM.value),
            TaskPriority,
            "priority",
        )
        try:
            task_id = self.database.insert(
                """INSERT INTO tasks (title, description, priority, created_by)
                   VALUES (?, ?, ?, ?)""",
                (title, description, priority, user_id),
            )
        except sqlite3.IntegrityError as exc:
            raise TaskError("Task could not be created with the supplied data.", "TASK_CREATE_FAILED") from exc

        task = self.database.fetch_one(
            self._task_query() + " WHERE t.id = ?", (task_id,)
        )
        if task is None:
            raise RuntimeError("Created task could not be loaded.")
        return Task.from_record(task).to_dict()

    def update_task(
        self,
        task_id: int,
        user_id: int,
        updates: dict[str, Any],
    ) -> dict[str, Any]:
        """Update an existing task under the shared-workspace permission rules."""
        task_id = self._validate_task_id(task_id)
        user_id = self._validate_user_id(user_id)
        if not isinstance(updates, dict) or not updates:
            raise TaskError("At least one task field must be supplied.", "INVALID_INPUT")

        unknown = set(updates) - self.ALLOWED_UPDATE_FIELDS
        if unknown:
            raise TaskError(
                f"Unsupported task field(s): {', '.join(sorted(unknown))}.",
                "INVALID_FIELDS",
            )

        current = self.database.fetch_one(
            "SELECT id, created_by FROM tasks WHERE id = ?", (task_id,)
        )
        if current is None:
            raise TaskError("Task was not found.", "TASK_NOT_FOUND")

        changes: dict[str, Any] = {}
        if "title" in updates:
            changes["title"] = self._validate_title(updates["title"])
        if "description" in updates:
            changes["description"] = self._validate_description(updates["description"])
        if "status" in updates:
            changes["status"] = self._validate_choice(updates["status"], TaskStatus, "status")
        if "priority" in updates:
            changes["priority"] = self._validate_choice(updates["priority"], TaskPriority, "priority")

        includes_owner_fields = bool(set(changes) & self.OWNER_ONLY_FIELDS)
        if includes_owner_fields and int(current["created_by"]) != user_id:
            raise TaskError(
                "Only the task creator may edit its title, description, or priority.",
                "FORBIDDEN",
            )

        # Column names come only from the fixed allow-list above; values are bound.
        assignments = ", ".join(f"{field} = ?" for field in changes)
        values = list(changes.values()) + [task_id]
        try:
            changed = self.database.execute(
                f"UPDATE tasks SET {assignments}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                values,
            )
        except sqlite3.IntegrityError as exc:
            raise TaskError("Task update violates a data constraint.", "TASK_UPDATE_FAILED") from exc
        if changed == 0:
            raise TaskError("Task was not found.", "TASK_NOT_FOUND")

        updated = self.database.fetch_one(
            self._task_query() + " WHERE t.id = ?", (task_id,)
        )
        if updated is None:
            raise TaskError("Task was not found.", "TASK_NOT_FOUND")
        return updated

    def delete_task(self, task_id: int, user_id: int) -> dict[str, int]:
        """Delete a task only when the authenticated user created it."""
        task_id = self._validate_task_id(task_id)
        user_id = self._validate_user_id(user_id)
        current = self.database.fetch_one(
            "SELECT id, created_by FROM tasks WHERE id = ?", (task_id,)
        )
        if current is None:
            raise TaskError("Task was not found.", "TASK_NOT_FOUND")
        if int(current["created_by"]) != user_id:
            raise TaskError("Only the task creator may delete it.", "FORBIDDEN")

        deleted = self.database.execute(
            "DELETE FROM tasks WHERE id = ? AND created_by = ?",
            (task_id, user_id),
        )
        if deleted == 0:
            raise TaskError("Task was not found.", "TASK_NOT_FOUND")
        return {"task_id": task_id}
