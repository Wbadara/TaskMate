"""Data models shared by the TaskMate client and server."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Mapping, Any


class TaskStatus(str, Enum):
    TODO = "TODO"
    IN_PROGRESS = "IN_PROGRESS"
    DONE = "DONE"


class TaskPriority(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


@dataclass(frozen=True)
class User:
    id: int
    username: str
    created_at: str

    @classmethod
    def from_record(cls, record: Mapping[str, Any]) -> "User":
        """Build a public User model; password fields are intentionally omitted."""
        return cls(
            id=int(record["id"]),
            username=str(record["username"]),
            created_at=str(record["created_at"]),
        )


@dataclass(frozen=True)
class Task:
    id: int
    title: str
    description: str
    status: TaskStatus
    priority: TaskPriority
    created_by: int
    created_at: str
    updated_at: str
    created_by_username: str | None = None

    @classmethod
    def from_record(cls, record: Mapping[str, Any]) -> "Task":
        return cls(
            id=int(record["id"]),
            title=str(record["title"]),
            description=str(record["description"]),
            status=TaskStatus(str(record["status"])),
            priority=TaskPriority(str(record["priority"])),
            created_by=int(record["created_by"]),
            created_at=str(record["created_at"]),
            updated_at=str(record["updated_at"]),
            created_by_username=(
                str(record["created_by_username"])
                if record.get("created_by_username") is not None
                else None
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-friendly representation of the task."""
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "status": self.status.value,
            "priority": self.priority.value,
            "created_by": self.created_by,
            "created_by_username": self.created_by_username,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass(frozen=True)
class ChatMessage:
    id: int
    sender_id: int
    content: str
    created_at: str
    sender_username: str | None = None

    @classmethod
    def from_record(cls, record: Mapping[str, Any]) -> "ChatMessage":
        return cls(
            id=int(record["id"]),
            sender_id=int(record["sender_id"]),
            content=str(record["content"]),
            created_at=str(record["created_at"]),
            sender_username=(
                str(record["sender_username"])
                if record.get("sender_username") is not None
                else None
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-friendly representation of the chat message."""
        return {
            "id": self.id,
            "sender_id": self.sender_id,
            "sender_username": self.sender_username,
            "content": self.content,
            "created_at": self.created_at,
        }
