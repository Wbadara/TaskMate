"""Socket integration tests for TaskMate real-time chat."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from client.network_client import NetworkClient
from server.server import TaskMateServer


class ChatSocketTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "chat_socket.db"
        self.server = TaskMateServer("127.0.0.1", 0, db_path=self.db_path)
        self.host, self.port = self.server.start()
        self.clients: list[NetworkClient] = []

    def tearDown(self) -> None:
        for client in self.clients:
            client.disconnect()
        self.server.stop()
        self.temp_dir.cleanup()

    def make_client(self, username: str) -> NetworkClient:
        client = NetworkClient()
        client.connect(self.host, self.port)
        self.clients.append(client)
        self.assertEqual(client.register(username, "safe-pass-123")["status"], "OK")
        self.assertEqual(client.login(username, "safe-pass-123")["status"], "OK")
        return client

    def test_get_messages_requires_login(self) -> None:
        guest = NetworkClient()
        guest.connect(self.host, self.port)
        self.clients.append(guest)
        response = guest.get_messages()
        self.assertEqual(response["status"], "ERROR")
        self.assertEqual(response["code"], "AUTH_REQUIRED")

    def test_send_message_broadcasts_to_all_authenticated_clients(self) -> None:
        first = self.make_client("student01")
        second = self.make_client("student02")
        guest = NetworkClient()
        guest.connect(self.host, self.port)
        self.clients.append(guest)

        response = first.send_chat_message("Hello from Student 1")
        self.assertEqual(response["status"], "OK")
        saved = response["data"]["message"]
        self.assertEqual(saved["sender_username"], "student01")
        self.assertEqual(saved["content"], "Hello from Student 1")

        first_event = first.get_event(timeout=2)
        second_event = second.get_event(timeout=2)
        self.assertEqual(first_event["event"], "NEW_MESSAGE")
        self.assertEqual(second_event["event"], "NEW_MESSAGE")
        self.assertEqual(first_event["data"]["message"]["id"], saved["id"])
        self.assertEqual(second_event["data"]["message"]["content"], "Hello from Student 1")
        with self.assertRaises(TimeoutError):
            guest.get_event(timeout=0.15)

    def test_message_history_is_persistent_and_chronological(self) -> None:
        sender = self.make_client("student01")
        sender.send_chat_message("First message")
        sender.get_event(timeout=2)
        sender.send_chat_message("Second message")
        sender.get_event(timeout=2)

        history_response = sender.get_messages(limit=10)
        self.assertEqual(history_response["status"], "OK")
        self.assertEqual(
            [item["content"] for item in history_response["data"]["messages"]],
            ["First message", "Second message"],
        )

    def test_blank_message_is_rejected_over_socket(self) -> None:
        client = self.make_client("student01")
        response = client.send_chat_message("   ")
        self.assertEqual(response["status"], "ERROR")
        self.assertEqual(response["code"], "INVALID_MESSAGE")

    def test_oversized_message_is_rejected_over_socket(self) -> None:
        client = self.make_client("student01")
        response = client.send_chat_message("x" * 2001)
        self.assertEqual(response["status"], "ERROR")
        self.assertEqual(response["code"], "MESSAGE_TOO_LONG")

    def test_unknown_chat_request_fields_are_rejected(self) -> None:
        client = self.make_client("student01")
        response = client.send_request("SEND_MESSAGE", {"content": "Hello", "sender_id": 999})
        self.assertEqual(response["status"], "ERROR")
        self.assertEqual(response["code"], "INVALID_FIELDS")

    def test_logout_removes_chat_access(self) -> None:
        client = self.make_client("student01")
        self.assertEqual(client.logout()["status"], "OK")
        response = client.send_chat_message("Should not send")
        self.assertEqual(response["code"], "AUTH_REQUIRED")


    def test_unicode_message_is_preserved(self) -> None:
        sender = self.make_client("student01")
        response = sender.send_chat_message("Halo tim! 👋 你好")
        self.assertEqual(response["status"], "OK")
        self.assertEqual(response["data"]["message"]["content"], "Halo tim! 👋 你好")

    def test_concurrent_messages_are_saved_and_broadcast(self) -> None:
        first = self.make_client("student01")
        second = self.make_client("student02")

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(first.send_chat_message, "Message from student01"),
                executor.submit(second.send_chat_message, "Message from student02"),
            ]
            responses = [future.result(timeout=5) for future in futures]

        self.assertTrue(all(response["status"] == "OK" for response in responses))
        first_events = [first.get_event(timeout=2), first.get_event(timeout=2)]
        second_events = [second.get_event(timeout=2), second.get_event(timeout=2)]
        expected_contents = {"Message from student01", "Message from student02"}
        self.assertEqual(
            {event["data"]["message"]["content"] for event in first_events},
            expected_contents,
        )
        self.assertEqual(
            {event["data"]["message"]["content"] for event in second_events},
            expected_contents,
        )
        history = first.get_messages(limit=10)["data"]["messages"]
        self.assertEqual(
            {message["content"] for message in history},
            expected_contents,
        )

    def test_chat_history_survives_server_restart(self) -> None:
        sender = self.make_client("student01")
        response = sender.send_chat_message("Persistent after restart")
        self.assertEqual(response["status"], "OK")
        sender.get_event(timeout=2)
        sender.disconnect()

        self.server.stop()
        self.server = TaskMateServer("127.0.0.1", 0, db_path=self.db_path)
        self.host, self.port = self.server.start()

        reconnected = NetworkClient()
        reconnected.connect(self.host, self.port)
        self.clients.append(reconnected)
        login = reconnected.login("student01", "safe-pass-123")
        self.assertEqual(login["status"], "OK")
        history = reconnected.get_messages()
        self.assertEqual(history["status"], "OK")
        self.assertEqual(
            history["data"]["messages"][-1]["content"],
            "Persistent after restart",
        )

    def test_chat_survives_sender_disconnect(self) -> None:
        sender = self.make_client("student01")
        recipient = self.make_client("student02")
        sender.send_chat_message("Message before disconnect")
        sender.get_event(timeout=2)
        recipient.get_event(timeout=2)
        sender.disconnect()

        history = recipient.get_messages()
        self.assertEqual(history["status"], "OK")
        self.assertEqual(history["data"]["messages"][-1]["content"], "Message before disconnect")
        self.assertTrue(recipient.connected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
