"""Socket-level tests for authentication and authorization behavior."""

import tempfile
import time
import unittest
from pathlib import Path

from client.network_client import NetworkClient
from server.server import TaskMateServer


class AuthSocketTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "socket_auth.db"
        self.server = TaskMateServer("127.0.0.1", 0, db_path=db_path)
        self.host, self.port = self.server.start()
        self.clients: list[NetworkClient] = []

    def tearDown(self) -> None:
        for client in self.clients:
            client.disconnect()
        self.server.stop()
        self.temp_dir.cleanup()

    def make_client(self) -> NetworkClient:
        client = NetworkClient()
        client.connect(self.host, self.port)
        self.clients.append(client)
        return client

    def test_register_and_login_over_socket(self) -> None:
        client = self.make_client()
        registration = client.register("student01", "safe-pass-123")
        self.assertEqual(registration["status"], "OK")
        login = client.login("student01", "safe-pass-123")
        self.assertEqual(login["status"], "OK")
        self.assertEqual(client.current_user["username"], "student01")

    def test_duplicate_registration_returns_clear_error(self) -> None:
        client = self.make_client()
        client.register("student01", "safe-pass-123")
        duplicate = client.register("student01", "another-pass-123")
        self.assertEqual(duplicate["status"], "ERROR")
        self.assertEqual(duplicate["code"], "USERNAME_TAKEN")

    def test_invalid_login_is_rejected(self) -> None:
        client = self.make_client()
        client.register("student01", "safe-pass-123")
        response = client.login("student01", "wrong-password")
        self.assertEqual(response["status"], "ERROR")
        self.assertEqual(response["code"], "INVALID_CREDENTIALS")
        self.assertIsNone(client.current_user)

    def test_protected_action_requires_login(self) -> None:
        client = self.make_client()
        response = client.send_request("GET_PROFILE")
        self.assertEqual(response["status"], "ERROR")
        self.assertEqual(response["code"], "AUTH_REQUIRED")

    def test_authenticated_client_can_get_profile(self) -> None:
        client = self.make_client()
        client.register("student01", "safe-pass-123")
        client.login("student01", "safe-pass-123")
        response = client.send_request("GET_PROFILE")
        self.assertEqual(response["status"], "OK")
        self.assertEqual(response["data"]["user"]["username"], "student01")

    def test_logout_removes_access_to_protected_actions(self) -> None:
        client = self.make_client()
        client.register("student01", "safe-pass-123")
        client.login("student01", "safe-pass-123")
        self.assertEqual(client.logout()["status"], "OK")
        self.assertIsNone(client.current_user)
        response = client.send_request("GET_PROFILE")
        self.assertEqual(response["code"], "AUTH_REQUIRED")

    def test_disconnect_cleans_up_server_side_session(self) -> None:
        client = self.make_client()
        client.register("student01", "safe-pass-123")
        client.login("student01", "safe-pass-123")
        self.assertEqual(self.server.auth_service.active_session_count, 1)
        client.disconnect()
        deadline = time.time() + 2
        while self.server.auth_service.active_session_count and time.time() < deadline:
            time.sleep(0.01)
        self.assertEqual(self.server.auth_service.active_session_count, 0)

    def test_two_clients_have_independent_sessions(self) -> None:
        first = self.make_client()
        second = self.make_client()
        first.register("student01", "safe-pass-123")
        first.login("student01", "safe-pass-123")
        denied = second.send_request("GET_PROFILE")
        self.assertEqual(denied["code"], "AUTH_REQUIRED")
        second.login("student01", "safe-pass-123")
        allowed = second.send_request("GET_PROFILE")
        self.assertEqual(allowed["status"], "OK")
        self.assertEqual(self.server.auth_service.active_session_count, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
