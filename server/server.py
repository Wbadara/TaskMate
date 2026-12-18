"""TCP server for TaskMate client connections and authentication."""

from __future__ import annotations

import socket
import threading
from pathlib import Path
from typing import Any

from database.database_manager import DatabaseManager
from server.auth_service import AuthService
from server.client_handler import ClientHandler
from server.client_registry import ClientRegistry
from server.chat_service import ChatService
from server.task_service import TaskService


class TaskMateServer:
    """Accept multiple clients and give each connection its own handler thread."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 5050,
        db_path: str | Path | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.database = DatabaseManager(db_path)
        self.database.initialize()
        self.auth_service = AuthService(self.database)
        self.task_service = TaskService(self.database)
        self.chat_service = ChatService(self.database)
        self.registry = ClientRegistry()
        self._server_socket: socket.socket | None = None
        self._accept_thread: threading.Thread | None = None
        self._handlers: set[ClientHandler] = set()
        self._handlers_lock = threading.Lock()
        self._stopping = threading.Event()

    @property
    def stopping(self) -> bool:
        return self._stopping.is_set()

    @property
    def address(self) -> tuple[str, int]:
        """Return the actual bound address (useful when port=0 in tests)."""
        if self._server_socket is None:
            raise RuntimeError("Server has not been started.")
        host, port = self._server_socket.getsockname()[:2]
        return str(host), int(port)

    def start(self) -> tuple[str, int]:
        """Bind and start the background accept loop."""
        if self._server_socket is not None:
            raise RuntimeError("Server has already been started.")

        server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server_socket.bind((self.host, self.port))
        server_socket.listen()
        server_socket.settimeout(0.5)
        self._server_socket = server_socket

        self._accept_thread = threading.Thread(
            target=self._accept_loop,
            name="TaskMate-AcceptLoop",
            daemon=True,
        )
        self._accept_thread.start()
        return self.address

    def _accept_loop(self) -> None:
        assert self._server_socket is not None
        while not self.stopping:
            try:
                connection, address = self._server_socket.accept()
            except socket.timeout:
                continue
            except OSError:
                if self.stopping:
                    break
                continue

            handler = ClientHandler(connection, address, self)
            with self._handlers_lock:
                self._handlers.add(handler)
            handler.start()

    def broadcast_event(self, event: str, data: dict[str, Any] | None = None) -> int:
        """Broadcast an asynchronous event to connected clients."""
        from shared.protocol import make_event
        return self.registry.broadcast(make_event(event, data or {}))

    def broadcast_authenticated(self, event: str, data: dict[str, Any] | None = None) -> int:
        """Broadcast a task event only to currently authenticated clients."""
        from shared.protocol import make_event
        return self.registry.broadcast_authenticated(make_event(event, data or {}))

    def handler_finished(self, handler: ClientHandler) -> None:
        with self._handlers_lock:
            self._handlers.discard(handler)

    def stop(self) -> None:
        """Stop accepting connections and close active client sockets."""
        if self.stopping:
            return
        self._stopping.set()
        if self._server_socket is not None:
            try:
                self._server_socket.close()
            except OSError:
                pass

        with self._handlers_lock:
            handlers = tuple(self._handlers)
        for handler in handlers:
            handler.close()
        if self._accept_thread and self._accept_thread.is_alive():
            self._accept_thread.join(timeout=2.0)
        for handler in handlers:
            if handler.is_alive() and handler is not threading.current_thread():
                handler.join(timeout=1.0)

    def serve_forever(self) -> None:
        """Convenience method for a foreground server process."""
        self.start()
        try:
            self._stopping.wait()
        except KeyboardInterrupt:
            self.stop()
