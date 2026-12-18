"""One thread responsible for one connected TCP client."""

from __future__ import annotations

import socket
import threading
from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from server.auth_service import AuthError
from server.chat_service import ChatError
from server.task_service import TaskError
from shared.protocol import (
    MAX_MESSAGE_BYTES,
    ProtocolError,
    decode_message,
    encode_message,
    make_response,
)

if TYPE_CHECKING:
    from server.server import TaskMateServer


class ClientHandler(threading.Thread):
    """Read requests from one socket and send corresponding responses."""

    PROTECTED_ACTIONS = {
        "GET_PROFILE",
        "GET_TASKS",
        "CREATE_TASK",
        "UPDATE_TASK",
        "DELETE_TASK",
        "GET_MESSAGES",
        "SEND_MESSAGE",
    }

    def __init__(
        self,
        connection: socket.socket,
        address: tuple[str, int],
        server: "TaskMateServer",
    ) -> None:
        super().__init__(name=f"TaskMateClient-{address[0]}:{address[1]}", daemon=True)
        self.connection = connection
        self.address = address
        self.server = server
        self.session_token: str | None = None
        self.authenticated_user: dict[str, Any] | None = None
        self._send_lock = threading.Lock()
        self._close_lock = threading.Lock()
        self._closed = False

    def send_message(self, message: dict[str, Any]) -> None:
        """Serialize writes so concurrent broadcasts cannot interleave bytes."""
        frame = encode_message(message)
        with self._send_lock:
            if self._closed:
                raise OSError("Client connection is closed.")
            self.connection.sendall(frame)

    def close(self) -> None:
        """Idempotently shut down the socket to unblock a pending read."""
        with self._close_lock:
            if self._closed:
                return
            self._closed = True
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.connection.close()
            except OSError:
                pass

    def run(self) -> None:
        self.server.registry.add(self)
        try:
            with self.connection.makefile("rb") as reader:
                while not self.server.stopping:
                    frame = reader.readline(MAX_MESSAGE_BYTES + 2)
                    if not frame:
                        break
                    if len(frame) > MAX_MESSAGE_BYTES + 1 or not frame.endswith(b"\n"):
                        self._send_protocol_error("Message is too large or missing newline framing.")
                        break

                    try:
                        message = decode_message(frame)
                    except ProtocolError as exc:
                        self._send_protocol_error(str(exc))
                        break

                    if self._handle_request(message):
                        break
        except (ConnectionResetError, BrokenPipeError, OSError):
            pass
        finally:
            self._clear_session()
            self.server.registry.remove(self)
            self.close()
            self.server.handler_finished(self)

    def _clear_session(self) -> None:
        if self.session_token:
            self.server.auth_service.logout(self.session_token)
            self.session_token = None
            self.authenticated_user = None

    def _send_protocol_error(self, detail: str) -> None:
        try:
            self.send_message({
                "kind": "ERROR",
                "code": "PROTOCOL_ERROR",
                "message": detail,
            })
        except OSError:
            pass

    def _send_error(self, request_id: str, code: str, message: str) -> None:
        response = make_response(request_id, "ERROR", message=message)
        response["code"] = code
        self.send_message(response)

    def _handle_request(self, message: dict[str, Any]) -> bool:
        """Validate and dispatch transport and authentication actions."""
        request_id = message.get("request_id")
        if message.get("kind") != "REQUEST":
            self._send_protocol_error("Expected a REQUEST message.")
            return False
        if not isinstance(request_id, str) or not request_id:
            self._send_protocol_error("A non-empty request_id is required.")
            return False

        action = message.get("action")
        data = message.get("data", {})
        if not isinstance(action, str) or not isinstance(data, dict):
            self._send_error(request_id, "INVALID_REQUEST", "action must be text and data must be an object.")
            return False

        if action == "PING":
            self.send_message(make_response(request_id, "OK", {"reply": "PONG"}))
            return False
        if action == "ECHO":
            self.send_message(make_response(request_id, "OK", {"echo": data}))
            return False
        if action == "REGISTER":
            return self._register(request_id, data)
        if action == "LOGIN":
            return self._login(request_id, data)
        if action == "LOGOUT":
            return self._logout(request_id)
        if action == "DISCONNECT":
            self._clear_session()
            self.send_message(make_response(request_id, "OK", {"message": "Goodbye."}))
            return True

        if action in self.PROTECTED_ACTIONS:
            user = self.server.auth_service.get_session_user(self.session_token)
            if user is None:
                self._send_error(request_id, "AUTH_REQUIRED", "Please log in before using this feature.")
                return False

            if action == "GET_PROFILE":
                self.send_message(make_response(request_id, "OK", {"user": asdict(user)}))
            elif action in {"GET_TASKS", "CREATE_TASK", "UPDATE_TASK", "DELETE_TASK"}:
                self._handle_task_action(request_id, action, data, user.id)
            elif action in {"GET_MESSAGES", "SEND_MESSAGE"}:
                self._handle_chat_action(request_id, action, data, user.id)
            else:
                self._send_error(request_id, "NOT_IMPLEMENTED", f"Action {action} is not implemented yet.")
            return False

        self._send_error(request_id, "UNKNOWN_ACTION", f"Unknown action: {action}")
        return False

    def _register(self, request_id: str, data: dict[str, Any]) -> bool:
        try:
            user = self.server.auth_service.register(data.get("username"), data.get("password"))
        except AuthError as exc:
            self._send_error(request_id, exc.code, str(exc))
            return False
        except Exception:
            self._send_error(request_id, "INTERNAL_ERROR", "Registration could not be completed.")
            return False

        self.send_message(make_response(
            request_id,
            "OK",
            {"user": {"id": user.id, "username": user.username, "created_at": user.created_at}},
        ))
        return False

    def _login(self, request_id: str, data: dict[str, Any]) -> bool:
        if self.session_token:
            self._send_error(request_id, "ALREADY_AUTHENTICATED", "This connection is already logged in.")
            return False

        try:
            result = self.server.auth_service.login(data.get("username"), data.get("password"))
        except Exception:
            self._send_error(request_id, "INTERNAL_ERROR", "Login could not be completed.")
            return False
        if result is None:
            self._send_error(request_id, "INVALID_CREDENTIALS", "Invalid username or password.")
            return False

        token, user = result
        self.session_token = token
        self.authenticated_user = {"id": user.id, "username": user.username, "created_at": user.created_at}
        self.send_message(make_response(request_id, "OK", {"user": self.authenticated_user}))
        return False

    def _logout(self, request_id: str) -> bool:
        if not self.session_token:
            self._send_error(request_id, "NOT_AUTHENTICATED", "This connection is not logged in.")
            return False
        self._clear_session()
        self.send_message(make_response(request_id, "OK", {"message": "You have been logged out."}))
        return False

    def _handle_task_action(
        self, request_id: str, action: str, data: dict[str, Any], user_id: int
    ) -> None:
        """Run one task service operation and publish its change to logged-in clients."""
        try:
            if action == "GET_TASKS":
                tasks = self.server.task_service.get_tasks()
                self.send_message(make_response(request_id, "OK", {"tasks": tasks}))
                return

            if action == "CREATE_TASK":
                task = self.server.task_service.create_task(user_id, data)
                self.send_message(make_response(request_id, "OK", {"task": task}))
                self.server.broadcast_authenticated("TASK_CREATED", {"task": task})
                return

            if action == "UPDATE_TASK":
                task_id = data.get("task_id")
                updates = {key: value for key, value in data.items() if key != "task_id"}
                task = self.server.task_service.update_task(task_id, user_id, updates)
                self.send_message(make_response(request_id, "OK", {"task": task}))
                self.server.broadcast_authenticated("TASK_UPDATED", {"task": task})
                return

            if action == "DELETE_TASK":
                result = self.server.task_service.delete_task(data.get("task_id"), user_id)
                self.send_message(make_response(request_id, "OK", result))
                self.server.broadcast_authenticated("TASK_DELETED", result)
                return

        except TaskError as exc:
            self._send_error(request_id, exc.code, str(exc))
        except Exception:
            # Keep internal database/implementation details out of network responses.
            self._send_error(request_id, "INTERNAL_ERROR", "The task operation could not be completed.")


    def _handle_chat_action(
        self, request_id: str, action: str, data: dict[str, Any], user_id: int
    ) -> None:
        """Run one chat operation and publish new messages to logged-in clients."""
        try:
            if action == "GET_MESSAGES":
                unknown = set(data) - {"limit"}
                if unknown:
                    raise ChatError(
                        f"Unsupported chat field(s): {', '.join(sorted(unknown))}.",
                        "INVALID_FIELDS",
                    )
                messages = self.server.chat_service.get_messages(data.get("limit"))
                self.send_message(make_response(request_id, "OK", {"messages": messages}))
                return

            if action == "SEND_MESSAGE":
                unknown = set(data) - {"content"}
                if unknown:
                    raise ChatError(
                        f"Unsupported chat field(s): {', '.join(sorted(unknown))}.",
                        "INVALID_FIELDS",
                    )
                message = self.server.chat_service.send_message(user_id, data.get("content"))
                # Persist first, then publish. Broadcasting before the direct
                # response ensures other members still receive the message if
                # the sender's connection disappears immediately after send.
                self.server.broadcast_authenticated("NEW_MESSAGE", {"message": message})
                self.send_message(make_response(request_id, "OK", {"message": message}))
                return

        except ChatError as exc:
            self._send_error(request_id, exc.code, str(exc))
        except Exception:
            # Keep internal database/implementation details out of network responses.
            self._send_error(request_id, "INTERNAL_ERROR", "The chat operation could not be completed.")
