"""Tkinter GUI smoke/integration tests (run under a real or virtual display)."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from client import gui_app
from client.gui_app import DashboardFrame, LoginFrame, TaskMateApp
from client.network_client import NetworkClient
from server.server import TaskMateServer


def _display_is_available() -> bool:
    display = os.environ.get("DISPLAY", "")
    if not display:
        return False
    # Avoid opening a Tk connection during test discovery when DISPLAY is set
    # to a stale socket (common in headless containers). Xvfb creates this socket
    # before the test process starts.
    display_number = display.rsplit(":", 1)[-1].split(".", 1)[0]
    if display.startswith(":") or display.startswith("unix:"):
        socket_path = Path("/tmp/.X11-unix") / f"X{display_number}"
        if not socket_path.exists():
            return False
    try:
        probe = gui_app.tk.Tk()
        probe.withdraw()
        probe.destroy()
        return True
    except gui_app.tk.TclError:
        return False


@unittest.skipUnless(_display_is_available(), "Tkinter integration tests require a display (try xvfb-run).")
class TkinterIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temp_dir.name) / "gui_test.db"
        self.server = TaskMateServer("127.0.0.1", 0, db_path=database_path)
        self.host, self.port = self.server.start()
        self._messagebox_patches = [
            mock.patch.object(gui_app.messagebox, "showinfo", return_value=None),
            mock.patch.object(gui_app.messagebox, "showwarning", return_value=None),
            mock.patch.object(gui_app.messagebox, "showerror", return_value=None),
        ]
        for patcher in self._messagebox_patches:
            patcher.start()
        self.root = gui_app.tk.Tk()
        self.app = TaskMateApp(self.root, host=self.host, port=self.port)
        self.extra_clients: list[NetworkClient] = []

    def tearDown(self) -> None:
        for client in self.extra_clients:
            try:
                client.disconnect()
            except Exception:
                pass
        try:
            self.app.close()
        except Exception:
            pass
        self.server.stop()
        for patcher in reversed(self._messagebox_patches):
            patcher.stop()
        self.temp_dir.cleanup()

    def wait_for(self, predicate, timeout: float = 6.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                self.root.update()
            except gui_app.tk.TclError:
                break
            if predicate():
                return
            time.sleep(0.02)
        self.fail("Timed out waiting for GUI condition.")

    def test_register_login_task_chat_and_server_disconnect(self) -> None:
        self.assertIsInstance(self.app.current_view, LoginFrame)

        initial_login_view = self.app.current_view
        self.app.do_register("gui_student", "safe-pass-123", "safe-pass-123")
        self.wait_for(lambda: self.server.database.fetch_one(
            "SELECT id FROM users WHERE username = ?", ("gui_student",)
        ) is not None)
        self.wait_for(lambda: self.app.current_view is not initial_login_view)
        self.assertIsInstance(self.app.current_view, LoginFrame)

        self.app.do_login("gui_student", "safe-pass-123", self.host, str(self.port))
        self.wait_for(lambda: isinstance(self.app.current_view, DashboardFrame))
        dashboard = self.app.current_view
        self.assertTrue(self.app.client.connected)

        created = self.app.response_data(self.app.client.create_task(
            "GUI integration task", "Created during GUI smoke test", "HIGH"
        ))
        self.assertIn("task", created)
        dashboard.refresh_tasks()
        self.wait_for(lambda: len(dashboard.task_tree.get_children()) == 1)
        row = dashboard.task_tree.item(dashboard.task_tree.get_children()[0], "values")
        self.assertEqual(row[1], "GUI integration task")

        # A second independent client updates the shared task; the GUI must
        # receive the server event and refresh its Treeview automatically.
        second_client = NetworkClient()
        self.extra_clients.append(second_client)
        second_client.connect(self.host, self.port)
        self.assertEqual(second_client.register("gui_student2", "safe-pass-123")["status"], "OK")
        self.assertEqual(second_client.login("gui_student2", "safe-pass-123")["status"], "OK")
        task_id = int(created["task"]["id"])
        self.assertEqual(second_client.update_task(task_id, status="IN_PROGRESS")["status"], "OK")
        self.wait_for(lambda: dashboard.task_tree.item(str(task_id), "values")[2] == "IN_PROGRESS")

        dashboard.chat_input_var.set("Hello from the Tkinter GUI")
        dashboard.send_chat()
        self.wait_for(lambda: "Hello from the Tkinter GUI" in dashboard.chat_text.get("1.0", "end"))
        second_client.send_chat_message("Hello from the second client")
        self.wait_for(lambda: "Hello from the second client" in dashboard.chat_text.get("1.0", "end"))

        self.server.stop()
        self.wait_for(lambda: isinstance(self.app.current_view, LoginFrame))
        self.assertFalse(self.app.client.connected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
