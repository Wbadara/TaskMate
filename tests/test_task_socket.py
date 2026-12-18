"""Socket integration tests for task CRUD, authorization, and live events."""

import tempfile
import time
import unittest
from pathlib import Path

from client.network_client import NetworkClient
from server.server import TaskMateServer


class TaskSocketTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.server = TaskMateServer(
            "127.0.0.1", 0, db_path=Path(self.temp_dir.name) / "task_socket.db"
        )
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

    def test_task_list_requires_login(self) -> None:
        client = NetworkClient()
        client.connect(self.host, self.port)
        self.clients.append(client)
        response = client.get_tasks()
        self.assertEqual(response["code"], "AUTH_REQUIRED")

    def test_create_and_read_task_over_socket(self) -> None:
        client = self.make_client("student01")
        response = client.create_task("Final Project PBO", "Build TaskMate", "HIGH")
        self.assertEqual(response["status"], "OK")
        task = response["data"]["task"]
        self.assertEqual(task["title"], "Final Project PBO")
        self.assertEqual(task["created_by_username"], "student01")
        listed = client.get_tasks()
        self.assertEqual(len(listed["data"]["tasks"]), 1)

    def test_owner_can_update_and_delete_task(self) -> None:
        client = self.make_client("student01")
        created = client.create_task("Original title")
        task_id = created["data"]["task"]["id"]
        updated = client.update_task(task_id, title="New title", status="IN_PROGRESS")
        self.assertEqual(updated["status"], "OK")
        self.assertEqual(updated["data"]["task"]["title"], "New title")
        deleted = client.delete_task(task_id)
        self.assertEqual(deleted["status"], "OK")
        self.assertEqual(client.get_tasks()["data"]["tasks"], [])

    def test_another_user_can_change_status(self) -> None:
        owner = self.make_client("owner01")
        member = self.make_client("member01")
        created = owner.create_task("Shared task")
        task_id = created["data"]["task"]["id"]
        result = member.update_task(task_id, status="DONE")
        self.assertEqual(result["status"], "OK")
        self.assertEqual(result["data"]["task"]["status"], "DONE")

    def test_another_user_cannot_edit_details_or_delete(self) -> None:
        owner = self.make_client("owner01")
        member = self.make_client("member01")
        task_id = owner.create_task("Owner task")["data"]["task"]["id"]
        edit = member.update_task(task_id, title="Unauthorized change")
        delete = member.delete_task(task_id)
        self.assertEqual(edit["code"], "FORBIDDEN")
        self.assertEqual(delete["code"], "FORBIDDEN")

    def test_task_creation_broadcasts_only_to_authenticated_clients(self) -> None:
        first = self.make_client("student01")
        second = self.make_client("student02")
        guest = NetworkClient()
        guest.connect(self.host, self.port)
        self.clients.append(guest)

        created = first.create_task("Broadcast task")
        task_id = created["data"]["task"]["id"]
        first_event = first.get_event(timeout=2)
        second_event = second.get_event(timeout=2)
        self.assertEqual(first_event["event"], "TASK_CREATED")
        self.assertEqual(second_event["event"], "TASK_CREATED")
        self.assertEqual(first_event["data"]["task"]["id"], task_id)
        with self.assertRaises(TimeoutError):
            guest.get_event(timeout=0.15)

    def test_invalid_task_fields_return_clear_error(self) -> None:
        client = self.make_client("student01")
        response = client.create_task("", priority="MEDIUM")
        self.assertEqual(response["status"], "ERROR")
        self.assertEqual(response["code"], "INVALID_TITLE")

    def test_invalid_status_is_rejected(self) -> None:
        client = self.make_client("student01")
        task_id = client.create_task("Status validation")["data"]["task"]["id"]
        response = client.update_task(task_id, status="STARTED")
        self.assertEqual(response["status"], "ERROR")
        self.assertEqual(response["code"], "INVALID_STATUS")

    def test_task_deleted_event_is_sent_after_successful_delete(self) -> None:
        owner = self.make_client("owner01")
        member = self.make_client("member01")
        task_id = owner.create_task("Delete event task")["data"]["task"]["id"]
        owner.get_event(timeout=2)
        member.get_event(timeout=2)

        response = owner.delete_task(task_id)
        self.assertEqual(response["status"], "OK")
        owner_event = owner.get_event(timeout=2)
        member_event = member.get_event(timeout=2)
        self.assertEqual(owner_event["event"], "TASK_DELETED")
        self.assertEqual(member_event["data"]["task_id"], task_id)

    def test_task_event_is_sent_to_members_after_status_update(self) -> None:
        owner = self.make_client("owner01")
        member = self.make_client("member01")
        task_id = owner.create_task("Status task")["data"]["task"]["id"]
        # Consume the creation event before checking the next event.
        owner.get_event(timeout=2)
        member.get_event(timeout=2)
        member.update_task(task_id, status="DONE")
        owner_event = owner.get_event(timeout=2)
        member_event = member.get_event(timeout=2)
        self.assertEqual(owner_event["event"], "TASK_UPDATED")
        self.assertEqual(member_event["data"]["task"]["status"], "DONE")


if __name__ == "__main__":
    unittest.main(verbosity=2)
