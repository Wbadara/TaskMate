"""Thread-safe registry of active TaskMate client connections."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from server.client_handler import ClientHandler


class ClientRegistry:
    """Tracks handlers and provides safe server-to-client broadcasting."""

    def __init__(self) -> None:
        self._clients: set[ClientHandler] = set()
        self._lock = threading.RLock()

    def add(self, client: "ClientHandler") -> None:
        with self._lock:
            self._clients.add(client)

    def remove(self, client: "ClientHandler") -> None:
        with self._lock:
            self._clients.discard(client)

    def snapshot(self) -> tuple["ClientHandler", ...]:
        """Return a stable snapshot so sending never holds the registry lock."""
        with self._lock:
            return tuple(self._clients)

    def count(self) -> int:
        with self._lock:
            return len(self._clients)

    def broadcast(self, message: dict, exclude: "ClientHandler | None" = None) -> int:
        """Send a message to all connected clients; return successful sends."""
        sent = 0
        for client in self.snapshot():
            if client is exclude:
                continue
            try:
                client.send_message(message)
                sent += 1
            except OSError:
                # The handler's run loop will perform final cleanup.
                client.close()
        return sent

    def broadcast_authenticated(self, message: dict) -> int:
        """Broadcast to authenticated clients only; return successful sends."""
        sent = 0
        for client in self.snapshot():
            if client.authenticated_user is None:
                continue
            try:
                client.send_message(message)
                sent += 1
            except OSError:
                client.close()
        return sent
