"""Tests for password hashing and verification."""

import unittest

from shared.security import hash_password, verify_password


class PasswordSecurityTests(unittest.TestCase):
    def test_password_is_hashed_and_can_be_verified(self) -> None:
        salt, digest = hash_password("StrongPassword123!")
        self.assertNotEqual(digest, "StrongPassword123!")
        self.assertTrue(verify_password("StrongPassword123!", salt, digest))

    def test_wrong_password_is_rejected(self) -> None:
        salt, digest = hash_password("StrongPassword123!")
        self.assertFalse(verify_password("wrong-password", salt, digest))

    def test_empty_password_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            hash_password("")


if __name__ == "__main__":
    unittest.main(verbosity=2)
