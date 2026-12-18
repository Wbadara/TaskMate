"""Tkinter desktop interface for TaskMate.

All socket requests run in worker threads. Results and server-pushed events are
handed back to Tk's main thread through queues and ``after()`` callbacks; no
background thread ever mutates a Tk widget.
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Callable

from client.network_client import NetworkClient, NetworkClientError


class ApiError(RuntimeError):
    """A server response with status ERROR, suitable for showing to a user."""


class TaskMateApp:
    """Own the Tk root, network client, current user, and screen navigation."""

    def __init__(
        self,
        root: tk.Tk,
        host: str = "127.0.0.1",
        port: int = 5050,
        network_client: NetworkClient | None = None,
    ) -> None:
        self.root = root
        self.client = network_client or NetworkClient()
        self.host = host
        self.port = port
        self.current_user: dict[str, Any] | None = None
        self.current_view: ttk.Frame | None = None
        self._worker_results: queue.Queue[tuple[Callable[[Any], None], Callable[[Exception], None], Any, Exception | None]] = queue.Queue()
        self._last_connected = self.client.connected
        self._closing = False

        self.root.title("TaskMate | Student Collaboration")
        self.root.geometry("1120x740")
        self.root.minsize(900, 620)
        self._configure_style()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.show_login()
        self.root.after(80, self._poll_workers)
        self.root.after(120, self._poll_network)

    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("App.TFrame", padding=18)
        style.configure("Title.TLabel", font=("Segoe UI", 22, "bold"))
        style.configure("Subtitle.TLabel", font=("Segoe UI", 10))
        style.configure("Section.TLabel", font=("Segoe UI", 13, "bold"))
        style.configure("Primary.TButton", padding=(12, 7))
        style.configure("Treeview", rowheight=28)
        style.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"))

    @staticmethod
    def response_data(response: dict[str, Any]) -> dict[str, Any]:
        """Return response data or raise ApiError for a server-side failure."""
        if not isinstance(response, dict):
            raise ApiError("The server returned an invalid response.")
        if response.get("status") != "OK":
            message = response.get("message") or response.get("code") or "The request failed."
            raise ApiError(str(message))
        data = response.get("data", {})
        return data if isinstance(data, dict) else {}

    def run_async(
        self,
        operation: Callable[[], Any],
        on_success: Callable[[Any], None],
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        """Run blocking work away from Tk and deliver its result on the UI thread."""
        error_handler = on_error or self._show_error

        def worker() -> None:
            try:
                result = operation()
                self._worker_results.put((on_success, error_handler, result, None))
            except Exception as exc:  # Convert worker failures into a UI-thread callback.
                self._worker_results.put((on_success, error_handler, None, exc))

        threading.Thread(target=worker, name="TaskMate-GUI-Worker", daemon=True).start()

    def _poll_workers(self) -> None:
        if self._closing:
            return
        while True:
            try:
                success, failure, result, error = self._worker_results.get_nowait()
            except queue.Empty:
                break
            if error is None:
                success(result)
            else:
                failure(error)
        self.root.after(80, self._poll_workers)

    def _poll_network(self) -> None:
        if self._closing:
            return

        # Receiver-thread messages are queued by NetworkClient; consume them only
        # here, on Tk's main thread.
        for _ in range(100):
            try:
                event = self.client.get_event(timeout=0)
            except TimeoutError:
                break
            if event.get("kind") == "EVENT" and isinstance(self.current_view, DashboardFrame):
                self.current_view.handle_server_event(event)
            elif event.get("kind") == "ERROR":
                self._show_error(ApiError(str(event.get("message", "Network protocol error."))))

        connected = self.client.connected
        if self._last_connected and not connected and self.current_user is not None:
            self.current_user = None
            messagebox.showwarning(
                "Connection lost",
                "The connection to the TaskMate server was lost. Please connect and log in again.",
                parent=self.root,
            )
            self.show_login()
        self._last_connected = connected

        if isinstance(self.current_view, DashboardFrame):
            self.current_view.update_connection_status(connected)
        self.root.after(120, self._poll_network)

    def _show_error(self, error: Exception) -> None:
        messagebox.showerror("TaskMate", str(error), parent=self.root)

    def _replace_view(self, view: ttk.Frame) -> None:
        if self.current_view is not None:
            self.current_view.destroy()
        self.current_view = view
        self.current_view.pack(fill="both", expand=True)

    def show_login(self, username: str = "") -> None:
        self._replace_view(LoginFrame(self.root, self, username=username))

    def show_register(self) -> None:
        self._replace_view(RegisterFrame(self.root, self))

    def show_dashboard(self, user: dict[str, Any]) -> None:
        self.current_user = user
        self._last_connected = self.client.connected
        self._replace_view(DashboardFrame(self.root, self, user))

    def do_login(self, username: str, password: str, host: str, port_text: str) -> None:
        username = username.strip()
        host = host.strip()
        if not username or not password or not host:
            messagebox.showwarning("Missing information", "Enter username, password, server host, and port.", parent=self.root)
            return
        try:
            port = int(port_text)
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            messagebox.showwarning("Invalid port", "Port must be a number between 1 and 65535.", parent=self.root)
            return
        self.host, self.port = host, port

        def operation() -> dict[str, Any]:
            if not self.client.connected:
                self.client.connect(self.host, self.port)
            data = self.response_data(self.client.login(username, password))
            user = data.get("user")
            if not isinstance(user, dict):
                raise ApiError("The server did not return a valid user profile.")
            return user

        self.run_async(operation, self.show_dashboard)

    def do_register(self, username: str, password: str, confirm_password: str) -> None:
        username = username.strip()
        if not username or not password:
            messagebox.showwarning("Missing information", "Enter a username and password.", parent=self.root)
            return
        if password != confirm_password:
            messagebox.showwarning("Password mismatch", "The password confirmation does not match.", parent=self.root)
            return

        def operation() -> dict[str, Any]:
            if not self.client.connected:
                self.client.connect(self.host, self.port)
            return self.response_data(self.client.register(username, password))

        def registered(_data: dict[str, Any]) -> None:
            messagebox.showinfo("Account created", "Your account was created. You can now log in.", parent=self.root)
            self.show_login(username=username)

        self.run_async(operation, registered)

    def do_logout(self) -> None:
        def operation() -> None:
            if self.client.connected and self.client.current_user:
                self.response_data(self.client.logout())

        def logged_out(_result: Any) -> None:
            self.current_user = None
            self.show_login()

        self.run_async(operation, logged_out, on_error=lambda _exc: logged_out(None))

    def close(self) -> None:
        if self._closing:
            return
        self._closing = True
        try:
            if self.client.connected:
                self.client.disconnect()
        except (NetworkClientError, OSError):
            pass
        self.root.destroy()


class LoginFrame(ttk.Frame):
    """Login screen with configurable server address."""

    def __init__(self, parent: tk.Misc, app: TaskMateApp, username: str = "") -> None:
        super().__init__(parent, style="App.TFrame")
        self.app = app
        card = ttk.Frame(self, padding=28)
        card.place(relx=0.5, rely=0.48, anchor="center")

        ttk.Label(card, text="TaskMate", style="Title.TLabel").pack(anchor="center", pady=(0, 4))
        ttk.Label(card, text="Student Collaboration & Task Management", style="Subtitle.TLabel").pack(anchor="center", pady=(0, 24))

        form = ttk.Frame(card)
        form.pack(fill="x")
        self.username_var = tk.StringVar(value=username)
        self.password_var = tk.StringVar()
        self.host_var = tk.StringVar(value=app.host)
        self.port_var = tk.StringVar(value=str(app.port))
        self.status_var = tk.StringVar(value="Connect to your TaskMate server to continue.")

        self._field(form, "Username", self.username_var)
        password_entry = self._field(form, "Password", self.password_var, show="*")
        password_entry.bind("<Return>", lambda _event: self._login())
        self._field(form, "Server host", self.host_var)
        self._field(form, "Server port", self.port_var)

        buttons = ttk.Frame(card)
        buttons.pack(fill="x", pady=(18, 8))
        ttk.Button(buttons, text="Log in", style="Primary.TButton", command=self._login).pack(side="left", fill="x", expand=True, padx=(0, 5))
        ttk.Button(buttons, text="Create account", command=self._open_registration).pack(side="left", fill="x", expand=True, padx=(5, 0))
        ttk.Label(card, textvariable=self.status_var, wraplength=360).pack(pady=(8, 0))

    @staticmethod
    def _field(parent: ttk.Frame, label: str, variable: tk.StringVar, show: str | None = None) -> ttk.Entry:
        group = ttk.Frame(parent)
        group.pack(fill="x", pady=5)
        ttk.Label(group, text=label).pack(anchor="w")
        entry = ttk.Entry(group, textvariable=variable, width=38, show=show)
        entry.pack(fill="x", pady=(3, 0))
        return entry

    def _login(self) -> None:
        self.status_var.set("Connecting and signing in...")
        self.app.do_login(self.username_var.get(), self.password_var.get(), self.host_var.get(), self.port_var.get())

    def _open_registration(self) -> None:
        host = self.host_var.get().strip()
        try:
            port = int(self.port_var.get())
            if not host or not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            messagebox.showwarning("Invalid server address", "Enter a valid server host and port.", parent=self)
            return
        self.app.host, self.app.port = host, port
        self.app.show_register()


class RegisterFrame(ttk.Frame):
    """Account registration screen."""

    def __init__(self, parent: tk.Misc, app: TaskMateApp) -> None:
        super().__init__(parent, style="App.TFrame")
        self.app = app
        card = ttk.Frame(self, padding=28)
        card.place(relx=0.5, rely=0.48, anchor="center")
        ttk.Label(card, text="Create your account", style="Title.TLabel").pack(anchor="center", pady=(0, 5))
        ttk.Label(card, text=f"Server: {app.host}:{app.port}", style="Subtitle.TLabel").pack(anchor="center", pady=(0, 20))

        self.username_var = tk.StringVar()
        self.password_var = tk.StringVar()
        self.confirm_var = tk.StringVar()
        for label, variable, show in (
            ("Username (3–24 characters)", self.username_var, None),
            ("Password (8–128 characters)", self.password_var, "*"),
            ("Confirm password", self.confirm_var, "*"),
        ):
            group = ttk.Frame(card)
            group.pack(fill="x", pady=5)
            ttk.Label(group, text=label).pack(anchor="w")
            ttk.Entry(group, textvariable=variable, width=38, show=show).pack(fill="x", pady=(3, 0))

        buttons = ttk.Frame(card)
        buttons.pack(fill="x", pady=(18, 0))
        ttk.Button(buttons, text="Create account", style="Primary.TButton", command=self._register).pack(side="left", fill="x", expand=True, padx=(0, 5))
        ttk.Button(buttons, text="Back to login", command=self.app.show_login).pack(side="left", fill="x", expand=True, padx=(5, 0))

    def _register(self) -> None:
        self.app.do_register(self.username_var.get(), self.password_var.get(), self.confirm_var.get())


class DashboardFrame(ttk.Frame):
    """Main application window containing task management and chat tabs."""

    TASK_STATUSES = ("TODO", "IN_PROGRESS", "DONE")
    TASK_PRIORITIES = ("LOW", "MEDIUM", "HIGH")

    def __init__(self, parent: tk.Misc, app: TaskMateApp, user: dict[str, Any]) -> None:
        super().__init__(parent, style="App.TFrame")
        self.app = app
        self.user = user
        self.tasks_by_id: dict[int, dict[str, Any]] = {}
        self.messages_by_id: dict[int, dict[str, Any]] = {}

        header = ttk.Frame(self)
        header.pack(fill="x", pady=(0, 14))
        title_area = ttk.Frame(header)
        title_area.pack(side="left", fill="x", expand=True)
        ttk.Label(title_area, text="TaskMate", style="Title.TLabel").pack(anchor="w")
        ttk.Label(title_area, text="Shared workspace for your study group", style="Subtitle.TLabel").pack(anchor="w")

        right = ttk.Frame(header)
        right.pack(side="right")
        self.connection_var = tk.StringVar(value="● Connected")
        self.connection_label = ttk.Label(right, textvariable=self.connection_var)
        self.connection_label.pack(side="left", padx=(0, 16))
        ttk.Label(right, text=f"Signed in as {user.get('username', 'student')}").pack(side="left", padx=(0, 12))
        ttk.Button(right, text="Log out", command=self.app.do_logout).pack(side="left")

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True)
        self.task_tab = ttk.Frame(self.notebook, padding=12)
        self.chat_tab = ttk.Frame(self.notebook, padding=12)
        self.notebook.add(self.task_tab, text="Tasks")
        self.notebook.add(self.chat_tab, text="Team Chat")
        self._build_task_tab()
        self._build_chat_tab()
        self.refresh_tasks()
        self.refresh_messages()

    def update_connection_status(self, connected: bool) -> None:
        self.connection_var.set("● Connected" if connected else "● Disconnected")
        self.connection_label.configure(foreground="#16803c" if connected else "#b42318")

    def _build_task_tab(self) -> None:
        toolbar = ttk.Frame(self.task_tab)
        toolbar.pack(fill="x", pady=(0, 10))
        ttk.Label(toolbar, text="Shared tasks", style="Section.TLabel").pack(side="left")
        ttk.Button(toolbar, text="Refresh", command=self.refresh_tasks).pack(side="right", padx=(6, 0))
        ttk.Button(toolbar, text="Delete", command=self.delete_selected_task).pack(side="right", padx=(6, 0))
        ttk.Button(toolbar, text="Change status", command=self.change_selected_status).pack(side="right", padx=(6, 0))
        ttk.Button(toolbar, text="Edit details", command=self.edit_selected_task).pack(side="right", padx=(6, 0))
        ttk.Button(toolbar, text="+ New task", style="Primary.TButton", command=self.create_task_dialog).pack(side="right", padx=(6, 0))

        table_area = ttk.Frame(self.task_tab)
        table_area.pack(fill="both", expand=True)
        columns = ("id", "title", "status", "priority", "creator", "updated")
        self.task_tree = ttk.Treeview(table_area, columns=columns, show="headings", selectmode="browse")
        headings = {
            "id": ("ID", 55), "title": ("Task", 300), "status": ("Status", 120),
            "priority": ("Priority", 90), "creator": ("Created by", 130), "updated": ("Last updated", 160),
        }
        for column, (heading, width) in headings.items():
            self.task_tree.heading(column, text=heading)
            self.task_tree.column(column, width=width, minwidth=50, anchor="w")
        scrollbar = ttk.Scrollbar(table_area, orient="vertical", command=self.task_tree.yview)
        self.task_tree.configure(yscrollcommand=scrollbar.set)
        self.task_tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.task_tree.bind("<Double-1>", lambda _event: self.change_selected_status())

        footer = ttk.Label(self.task_tab, text="All members can change task status. Only the task creator can edit details or delete it.", style="Subtitle.TLabel")
        footer.pack(side="bottom", fill="x", anchor="w", pady=(9, 0))

    def _build_chat_tab(self) -> None:
        ttk.Label(self.chat_tab, text="Team conversation", style="Section.TLabel").pack(anchor="w", pady=(0, 8))
        conversation = ttk.Frame(self.chat_tab)
        conversation.pack(fill="both", expand=True)
        self.chat_text = tk.Text(conversation, wrap="word", state="disabled", height=20, padx=10, pady=10)
        chat_scroll = ttk.Scrollbar(conversation, orient="vertical", command=self.chat_text.yview)
        self.chat_text.configure(yscrollcommand=chat_scroll.set)
        self.chat_text.pack(side="left", fill="both", expand=True)
        chat_scroll.pack(side="right", fill="y")
        self.chat_text.tag_configure("sender", font=("Segoe UI", 9, "bold"), foreground="#2457a6")
        self.chat_text.tag_configure("time", font=("Segoe UI", 8), foreground="#777777")

        composer = ttk.Frame(self.chat_tab)
        composer.pack(fill="x", pady=(10, 0))
        self.chat_input_var = tk.StringVar()
        self.chat_entry = ttk.Entry(composer, textvariable=self.chat_input_var)
        self.chat_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.chat_entry.bind("<Return>", self._send_chat_enter)
        ttk.Button(composer, text="Send", style="Primary.TButton", command=self.send_chat).pack(side="right")

    def _selected_task(self) -> dict[str, Any] | None:
        selection = self.task_tree.selection()
        if not selection:
            messagebox.showinfo("Select a task", "Select a task from the list first.", parent=self)
            return None
        try:
            task_id = int(selection[0])
        except ValueError:
            return None
        return self.tasks_by_id.get(task_id)

    def refresh_tasks(self) -> None:
        def operation() -> list[dict[str, Any]]:
            data = self.app.response_data(self.app.client.get_tasks())
            tasks = data.get("tasks", [])
            return tasks if isinstance(tasks, list) else []

        def loaded(tasks: list[dict[str, Any]]) -> None:
            self.tasks_by_id = {int(task["id"]): task for task in tasks}
            for item in self.task_tree.get_children():
                self.task_tree.delete(item)
            for task in tasks:
                self.task_tree.insert(
                    "", "end", iid=str(task["id"]),
                    values=(task["id"], task["title"], task["status"], task["priority"],
                            task.get("created_by_username") or "Unknown", task.get("updated_at", "")),
                )

        self.app.run_async(operation, loaded)

    def create_task_dialog(self) -> None:
        dialog = tk.Toplevel(self)
        dialog.title("Create task")
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        dialog.resizable(False, False)
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        title_var, description_var, priority_var = tk.StringVar(), tk.StringVar(), tk.StringVar(value="MEDIUM")
        self._dialog_field(body, "Title", title_var)
        self._dialog_field(body, "Description", description_var)
        self._dialog_choice(body, "Priority", priority_var, self.TASK_PRIORITIES)

        def save() -> None:
            title = title_var.get().strip()
            if not title:
                messagebox.showwarning("Missing title", "Enter a task title.", parent=dialog)
                return

            def operation() -> dict[str, Any]:
                return self.app.response_data(self.app.client.create_task(title, description_var.get(), priority_var.get()))

            def created(_data: dict[str, Any]) -> None:
                dialog.destroy()
                self.refresh_tasks()

            self.app.run_async(operation, created)

        self._dialog_buttons(body, save, dialog)

    def edit_selected_task(self) -> None:
        task = self._selected_task()
        if task is None:
            return
        if int(task.get("created_by", -1)) != int(self.user.get("id", -2)):
            messagebox.showwarning("Permission denied", "Only the task creator can edit task details.", parent=self)
            return

        dialog = tk.Toplevel(self)
        dialog.title("Edit task details")
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        title_var = tk.StringVar(value=task.get("title", ""))
        description_var = tk.StringVar(value=task.get("description", ""))
        priority_var = tk.StringVar(value=task.get("priority", "MEDIUM"))
        self._dialog_field(body, "Title", title_var)
        self._dialog_field(body, "Description", description_var)
        self._dialog_choice(body, "Priority", priority_var, self.TASK_PRIORITIES)

        def save() -> None:
            def operation() -> dict[str, Any]:
                return self.app.response_data(self.app.client.update_task(
                    int(task["id"]), title=title_var.get(),
                    description=description_var.get(), priority=priority_var.get(),
                ))

            def updated(_data: dict[str, Any]) -> None:
                dialog.destroy()
                self.refresh_tasks()

            self.app.run_async(operation, updated)

        self._dialog_buttons(body, save, dialog)

    def change_selected_status(self) -> None:
        task = self._selected_task()
        if task is None:
            return
        dialog = tk.Toplevel(self)
        dialog.title("Change task status")
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        status_var = tk.StringVar(value=task.get("status", "TODO"))
        self._dialog_choice(body, "New status", status_var, self.TASK_STATUSES)

        def save() -> None:
            def operation() -> dict[str, Any]:
                return self.app.response_data(self.app.client.update_task(int(task["id"]), status=status_var.get()))

            def updated(_data: dict[str, Any]) -> None:
                dialog.destroy()
                self.refresh_tasks()

            self.app.run_async(operation, updated)

        self._dialog_buttons(body, save, dialog)

    def delete_selected_task(self) -> None:
        task = self._selected_task()
        if task is None:
            return
        if int(task.get("created_by", -1)) != int(self.user.get("id", -2)):
            messagebox.showwarning("Permission denied", "Only the task creator can delete this task.", parent=self)
            return
        if not messagebox.askyesno("Delete task", f"Delete '{task.get('title', 'this task')}'?", parent=self):
            return

        def operation() -> dict[str, Any]:
            return self.app.response_data(self.app.client.delete_task(int(task["id"])))

        self.app.run_async(operation, lambda _data: self.refresh_tasks())

    @staticmethod
    def _dialog_field(parent: ttk.Frame, label: str, variable: tk.StringVar) -> None:
        group = ttk.Frame(parent)
        group.pack(fill="x", pady=5)
        ttk.Label(group, text=label).pack(anchor="w")
        ttk.Entry(group, textvariable=variable, width=48).pack(fill="x", pady=(3, 0))

    @staticmethod
    def _dialog_choice(parent: ttk.Frame, label: str, variable: tk.StringVar, values: tuple[str, ...]) -> None:
        group = ttk.Frame(parent)
        group.pack(fill="x", pady=5)
        ttk.Label(group, text=label).pack(anchor="w")
        ttk.Combobox(group, textvariable=variable, values=values, state="readonly", width=45).pack(fill="x", pady=(3, 0))

    @staticmethod
    def _dialog_buttons(parent: ttk.Frame, save_callback: Callable[[], None], dialog: tk.Toplevel) -> None:
        buttons = ttk.Frame(parent)
        buttons.pack(fill="x", pady=(14, 0))
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(buttons, text="Save", style="Primary.TButton", command=save_callback).pack(side="right")

    def refresh_messages(self) -> None:
        def operation() -> list[dict[str, Any]]:
            data = self.app.response_data(self.app.client.get_messages(limit=200))
            messages = data.get("messages", [])
            return messages if isinstance(messages, list) else []

        def loaded(messages: list[dict[str, Any]]) -> None:
            for message in messages:
                self.messages_by_id[int(message["id"])] = message
            self._render_messages()

        self.app.run_async(operation, loaded)

    def send_chat(self) -> None:
        content = self.chat_input_var.get().strip()
        if not content:
            return

        def operation() -> dict[str, Any]:
            return self.app.response_data(self.app.client.send_chat_message(content))

        def sent(_data: dict[str, Any]) -> None:
            self.chat_input_var.set("")
            self.chat_entry.focus_set()

        self.app.run_async(operation, sent)

    def _send_chat_enter(self, _event: tk.Event) -> str:
        self.send_chat()
        return "break"

    def handle_server_event(self, event: dict[str, Any]) -> None:
        event_name = event.get("event")
        data = event.get("data", {})
        if not isinstance(data, dict):
            return
        if event_name in {"TASK_CREATED", "TASK_UPDATED", "TASK_DELETED"}:
            self.refresh_tasks()
        elif event_name == "NEW_MESSAGE":
            message = data.get("message")
            if isinstance(message, dict) and isinstance(message.get("id"), int):
                self.messages_by_id[int(message["id"])] = message
                self._render_messages()

    def _render_messages(self) -> None:
        self.chat_text.configure(state="normal")
        self.chat_text.delete("1.0", "end")
        for message_id in sorted(self.messages_by_id):
            message = self.messages_by_id[message_id]
            sender = str(message.get("sender_username") or "Unknown")
            timestamp = str(message.get("created_at") or "")
            content = str(message.get("content") or "")
            self.chat_text.insert("end", f"{sender}  ", "sender")
            self.chat_text.insert("end", f"{timestamp}\n", "time")
            self.chat_text.insert("end", f"{content}\n\n")
        self.chat_text.configure(state="disabled")
        self.chat_text.see("end")
