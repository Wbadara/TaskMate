"""Threaded TCP client with request/response correlation and event queue."""

from __future__ import annotations

import queue
import socket
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any

from shared.protocol import MAX_MESSAGE_BYTES, ProtocolError, decode_message, encode_message, make_request


class NetworkClientError(ConnectionError):
    """Raised when a request cannot be completed due to network failure."""


@dataclass
class _PendingRequest:
    event: threading.Event = field(default_factory=threading.Event)
    response: dict[str, Any] | None = None
    error: Exception | None = None


class NetworkClient:
    """A socket client whose receiver thread never directly touches the GUI."""

    def __init__(self) -> None:
        self._socket: socket.socket | None = None
        self._reader = None
        self._receiver_thread: threading.Thread | None = None
        self._send_lock = threading.Lock()
        self._state_lock = threading.RLock()
        self._pending: dict[str, _PendingRequest] = {}
        self._events: queue.Queue[dict[str, Any]] = queue.Queue()
        self._connected = False
        self._current_user: dict[str, Any] | None = None

    @property
    def connected(self) -> bool:
        with self._state_lock:
            return self._connected

    @property
    def current_user(self) -> dict[str, Any] | None:
        with self._state_lock:
            return dict(self._current_user) if self._current_user else None

    def connect(self, host: str = "127.0.0.1", port: int = 5050, timeout: float = 3.0) -> None:
        """Connect to the server and start the background receive thread."""
        with self._state_lock:
            if self._connected:
                raise NetworkClientError("Client is already connected.")

        connection = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        connection.settimeout(timeout)
        try:
            connection.connect((host, port))
            connection.settimeout(None)
            reader = connection.makefile("rb")
        except OSError as exc:
            connection.close()
            raise NetworkClientError(f"Could not connect to {host}:{port}: {exc}") from exc

        with self._state_lock:
            self._socket = connection
            self._reader = reader
            self._connected = True
            self._current_user = None

        self._receiver_thread = threading.Thread(
            target=self._receive_loop,
            name="TaskMate-Receiver",
            daemon=True,
        )
        self._receiver_thread.start()

    def send_request(
        self,
        action: str,
        data: dict[str, Any] | None = None,
        timeout: float = 5.0,
    ) -> dict[str, Any]:
        """Send one request and wait for its matching response."""
        if timeout <= 0:
            raise ValueError("timeout must be greater than zero.")
        request_id = uuid.uuid4().hex
        request = make_request(request_id, action, data)
        pending = _PendingRequest()

        with self._state_lock:
            if not self._connected or self._socket is None:
                raise NetworkClientError("Client is not connected to a server.")
            self._pending[request_id] = pending
            connection = self._socket

        try:
            frame = encode_message(request)
            with self._send_lock:
                connection.sendall(frame)
        except (OSError, ProtocolError) as exc:
            with self._state_lock:
                self._pending.pop(request_id, None)
            raise NetworkClientError(f"Could not send request: {exc}") from exc

        if not pending.event.wait(timeout):
            with self._state_lock:
                self._pending.pop(request_id, None)
            raise TimeoutError(f"No response received for action {action!r} within {timeout} seconds.")

        if pending.error:
            raise NetworkClientError(str(pending.error)) from pending.error
        if pending.response is None:
            raise NetworkClientError("Connection closed before a response was received.")
        return pending.response

    def register(self, username: str, password: str, timeout: float = 5.0) -> dict[str, Any]:
        """Create a TaskMate account through the server."""
        return self.send_request("REGISTER", {"username": username, "password": password}, timeout)

    def login(self, username: str, password: str, timeout: float = 5.0) -> dict[str, Any]:
        """Authenticate this TCP connection and remember the public user profile."""
        response = self.send_request("LOGIN", {"username": username, "password": password}, timeout)
        with self._state_lock:
            if response.get("status") == "OK":
                self._current_user = response.get("data", {}).get("user")
        return response

    def logout(self, timeout: float = 5.0) -> dict[str, Any]:
        """End the server-side session for this connection."""
        response = self.send_request("LOGOUT", timeout=timeout)
        if response.get("status") == "OK":
            with self._state_lock:
                self._current_user = None
        return response

    def get_tasks(self, timeout: float = 5.0) -> dict[str, Any]:
        """Fetch the shared task list from the server."""
        return self.send_request("GET_TASKS", timeout=timeout)

    def create_task(
        self,
        title: str,
        description: str = "",
        priority: str = "MEDIUM",
        timeout: float = 5.0,
    ) -> dict[str, Any]:
        """Create a task through the server."""
        return self.send_request(
            "CREATE_TASK",
            {"title": title, "description": description, "priority": priority},
            timeout,
        )

    def update_task(self, task_id: int, timeout: float = 5.0, **updates: Any) -> dict[str, Any]:
        """Update task fields; server enforces creator/status permissions."""
        return self.send_request("UPDATE_TASK", {"task_id": task_id, **updates}, timeout)

    def delete_task(self, task_id: int, timeout: float = 5.0) -> dict[str, Any]:
        """Delete a task created by the current user."""
        return self.send_request("DELETE_TASK", {"task_id": task_id}, timeout)

    def get_messages(self, limit: int = 100, timeout: float = 5.0) -> dict[str, Any]:
        """Fetch recent shared chat history from the server."""
        return self.send_request("GET_MESSAGES", {"limit": limit}, timeout)

    def send_chat_message(self, content: str, timeout: float = 5.0) -> dict[str, Any]:
        """Send a chat message through the authenticated server connection."""
        return self.send_request("SEND_MESSAGE", {"content": content}, timeout)

    def get_event(self, timeout: float | None = None) -> dict[str, Any]:
        """Wait for the next asynchronous server event."""
        try:
            return self._events.get(timeout=timeout)
        except queue.Empty as exc:
            raise TimeoutError("No server event received before timeout.") from exc

    def _receive_loop(self) -> None:
        reader = self._reader
        try:
            while reader is not None:
                frame = reader.readline(MAX_MESSAGE_BYTES + 2)
                if not frame:
                    break
                if len(frame) > MAX_MESSAGE_BYTES + 1 or not frame.endswith(b"\n"):
                    raise ProtocolError("Server sent an oversized or incomplete frame.")
                message = decode_message(frame)
                self._route_message(message)
        except (OSError, ProtocolError, ValueError) as exc:
            self._fail_pending(exc)
        finally:
            self._mark_disconnected()

    def _route_message(self, message: dict[str, Any]) -> None:
        kind = message.get("kind")
        if kind == "RESPONSE":
            request_id = message.get("request_id")
            with self._state_lock:
                pending = self._pending.pop(request_id, None) if isinstance(request_id, str) else None
            if pending is not None:
                pending.response = message
                pending.event.set()
        elif kind == "EVENT" or kind == "ERROR":
            self._events.put(message)
        else:
            self._events.put({
                "kind": "ERROR",
                "code": "UNEXPECTED_MESSAGE",
                "message": "Server sent an unsupported message type.",
            })

    def _fail_pending(self, error: Exception) -> None:
        with self._state_lock:
            pending_requests = tuple(self._pending.values())
            self._pending.clear()
        for pending in pending_requests:
            pending.error = error
            pending.event.set()

    def _mark_disconnected(self) -> None:
        with self._state_lock:
            was_connected = self._connected
            self._connected = False
            self._current_user = None
            connection = self._socket
            reader = self._reader
            self._socket = None
            self._reader = None
        if was_connected:
            self._fail_pending(NetworkClientError("Server connection was closed."))
        if reader is not None:
            try:
                reader.close()
            except OSError:
                pass
        if connection is not None:
            try:
                connection.close()
            except OSError:
                pass

    def disconnect(self) -> None:
        """Ask the server to disconnect cleanly, then close local resources."""
        if not self.connected:
            return
        try:
            self.send_request("DISCONNECT", timeout=1.0)
        except (NetworkClientError, TimeoutError):
            pass
        self._mark_disconnected()
        if self._receiver_thread and self._receiver_thread.is_alive():
            self._receiver_thread.join(timeout=1.0)
