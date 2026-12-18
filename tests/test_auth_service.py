"""Unit tests for account registration and server-side authentication sessions."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from database.database_manager import DatabaseManager
from server.auth_service import AuthError, AuthService


class AuthServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        database = DatabaseManager(Path(self.temp_dir.name) / "auth_test.db")
        database.initialize()
        self.database = database
        self.auth = AuthService(database)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_register_creates_public_user_and_stores_hash(self) -> None:
        user = self.auth.register("student01", "safe-pass-123")
        record = self.database.fetch_one(
            "SELECT username, password_hash, password_salt FROM users WHERE id = ?",
            (user.id,),
        )
        self.assertEqual(user.username, "student01")
        self.assertNotIn("password_hash", user.__dict__)
        self.assertNotEqual(record["password_hash"], "safe-pass-123")
        self.assertTrue(record["password_salt"])

    def test_duplicate_username_is_rejected_case_insensitively(self) -> None:
        self.auth.register("Student01", "safe-pass-123")
        with self.assertRaises(AuthError) as context:
            self.auth.register("student01", "safe-pass-456")
        self.assertEqual(context.exception.code, "USERNAME_TAKEN")

    def test_invalid_username_is_rejected(self) -> None:
        with self.assertRaises(AuthError) as context:
            self.auth.register("ab", "safe-pass-123")
        self.assertEqual(context.exception.code, "INVALID_USERNAME")

    def test_short_password_is_rejected(self) -> None:
        with self.assertRaises(AuthError) as context:
            self.auth.register("student01", "short")
        self.assertEqual(context.exception.code, "INVALID_PASSWORD")

    def test_login_creates_session_and_returns_user(self) -> None:
        registered = self.auth.register("student01", "safe-pass-123")
        login_result = self.auth.login("STUDENT01", "safe-pass-123")
        self.assertIsNotNone(login_result)
        token, user = login_result
        self.assertEqual(user.id, registered.id)
        self.assertEqual(self.auth.get_session_user(token), user)
        self.assertEqual(self.auth.active_session_count, 1)

    def test_invalid_credentials_do_not_create_session(self) -> None:
        self.auth.register("student01", "safe-pass-123")
        self.assertIsNone(self.auth.login("student01", "wrong-password"))
        self.assertIsNone(self.auth.login("unknown01", "safe-pass-123"))
        self.assertEqual(self.auth.active_session_count, 0)

    def test_logout_invalidates_session(self) -> None:
        self.auth.register("student01", "safe-pass-123")
        token, _ = self.auth.login("student01", "safe-pass-123")
        self.assertTrue(self.auth.logout(token))
        self.assertIsNone(self.auth.get_session_user(token))
        self.assertFalse(self.auth.logout(token))


if __name__ == "__main__":
    unittest.main(verbosity=2)
