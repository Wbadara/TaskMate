"""Authentication and connection-session management for TaskMate."""

from __future__ import annotations

import re
import secrets
import sqlite3
import threading
from typing import Any

from database.database_manager import DatabaseManager
from shared.models import User
from shared.security import hash_password, verify_password


class AuthError(ValueError):
    """A validation or registration error safe to report to the client."""

    def __init__(self, message: str, code: str = "AUTH_ERROR") -> None:
        super().__init__(message)
        self.code = code


class AuthService:
    """Register users, verify credentials, and maintain server-side sessions.

    A session token is generated after successful login and kept by the
    connection handler. The token is not sent back to the client: the server
    associates the authenticated identity with that TCP connection.
    """

    USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,24}$")
    MIN_PASSWORD_LENGTH = 8
    MAX_PASSWORD_LENGTH = 128

    def __init__(self, database: DatabaseManager) -> None:
        self.database = database
        self._sessions: dict[str, User] = {}
        self._lock = threading.RLock()

    @classmethod
    def validate_credentials(cls, username: Any, password: Any) -> tuple[str, str]:
        if not isinstance(username, str) or not isinstance(password, str):
            raise AuthError("Username and password must be text.", "INVALID_INPUT")

        normalized_username = username.strip()
        if not cls.USERNAME_PATTERN.fullmatch(normalized_username):
            raise AuthError(
                "Username must be 3–24 characters and use only letters, numbers, '.', '_' or '-'.",
                "INVALID_USERNAME",
            )
        if not cls.MIN_PASSWORD_LENGTH <= len(password) <= cls.MAX_PASSWORD_LENGTH:
            raise AuthError(
                "Password must contain between 8 and 128 characters.",
                "INVALID_PASSWORD",
            )
        return normalized_username, password

    def register(self, username: str, password: str) -> User:
        """Create an account and return a public user model."""
        normalized_username, valid_password = self.validate_credentials(username, password)
        salt, digest = hash_password(valid_password)
        try:
            user_id = self.database.insert(
                """INSERT INTO users (username, password_hash, password_salt)
                   VALUES (?, ?, ?)""",
                (normalized_username, digest, salt),
            )
        except sqlite3.IntegrityError as exc:
            raise AuthError("That username is already registered.", "USERNAME_TAKEN") from exc

        record = self.database.fetch_one(
            "SELECT id, username, created_at FROM users WHERE id = ?", (user_id,)
        )
        if record is None:  # Defensive: an inserted row should always be readable.
            raise RuntimeError("The new user could not be loaded from the database.")
        return User.from_record(record)

    def login(self, username: str, password: str) -> tuple[str, User] | None:
        """Return a new server-side session and public user, or None on bad credentials."""
        if not isinstance(username, str) or not isinstance(password, str):
            return None
        normalized_username = username.strip()
        if not normalized_username or not password:
            return None

        record = self.database.fetch_one(
            """SELECT id, username, created_at, password_hash, password_salt
               FROM users WHERE username = ?""",
            (normalized_username,),
        )
        if record is None or not verify_password(
            password, record["password_salt"], record["password_hash"]
        ):
            return None

        user = User.from_record(record)
        session_token = secrets.token_urlsafe(32)
        with self._lock:
            self._sessions[session_token] = user
        return session_token, user

    def get_session_user(self, session_token: str | None) -> User | None:
        if not session_token:
            return None
        with self._lock:
            return self._sessions.get(session_token)

    def logout(self, session_token: str | None) -> bool:
        if not session_token:
            return False
        with self._lock:
            return self._sessions.pop(session_token, None) is not None

    @property
    def active_session_count(self) -> int:
        with self._lock:
            return len(self._sessions)
