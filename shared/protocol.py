"""Newline-delimited JSON protocol for TaskMate TCP messages.

Each TCP application message is one UTF-8 JSON object followed by ``\\n``.
TCP is a byte stream, so callers must read complete lines rather than assume
one recv() call corresponds to one application message.
"""

from __future__ import annotations

import json
from typing import Any

MAX_MESSAGE_BYTES = 1_048_576  # 1 MiB per message


class ProtocolError(ValueError):
    """Raised when a message cannot be encoded or decoded safely."""


def encode_message(message: dict[str, Any]) -> bytes:
    """Encode a message dictionary as one newline-terminated UTF-8 frame."""
    if not isinstance(message, dict):
        raise ProtocolError("A protocol message must be a JSON object.")

    try:
        payload = json.dumps(
            message,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ProtocolError(f"Message is not JSON serializable: {exc}") from exc

    if len(payload) > MAX_MESSAGE_BYTES:
        raise ProtocolError("Message exceeds the 1 MiB protocol limit.")

    return payload + b"\n"


def decode_message(frame: bytes) -> dict[str, Any]:
    """Decode one complete frame, accepting an optional trailing newline."""
    if not isinstance(frame, bytes):
        raise ProtocolError("A protocol frame must be bytes.")

    payload = frame[:-1] if frame.endswith(b"\n") else frame
    if payload.endswith(b"\r"):
        payload = payload[:-1]

    if not payload:
        raise ProtocolError("Empty protocol messages are not allowed.")
    if len(payload) > MAX_MESSAGE_BYTES:
        raise ProtocolError("Message exceeds the 1 MiB protocol limit.")

    try:
        decoded = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError(f"Invalid JSON frame: {exc}") from exc

    if not isinstance(decoded, dict):
        raise ProtocolError("A protocol message must decode to a JSON object.")

    return decoded


def make_request(request_id: str, action: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    """Create a consistently shaped client request."""
    if not request_id or not action:
        raise ProtocolError("request_id and action are required.")
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ProtocolError("Request data must be a JSON object.")

    return {
        "kind": "REQUEST",
        "request_id": request_id,
        "action": action,
        "data": data,
    }


def make_response(
    request_id: str,
    status: str,
    data: dict[str, Any] | None = None,
    message: str | None = None,
) -> dict[str, Any]:
    """Create a consistently shaped server response."""
    response: dict[str, Any] = {
        "kind": "RESPONSE",
        "request_id": request_id,
        "status": status,
        "data": data or {},
    }
    if message:
        response["message"] = message
    return response


def make_event(event: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    """Create a server-pushed event for connected clients."""
    if not event:
        raise ProtocolError("Event name is required.")
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ProtocolError("Event data must be a JSON object.")
    return {"kind": "EVENT", "event": event, "data": data}
