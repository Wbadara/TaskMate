# TaskMate — Communication Protocol Reference

## Transport

- TCP/IPv4 stream socket.
- UTF-8 JSON messages, exactly one JSON object per line (`\n`).
- Maximum JSON payload is 1 MiB.
- Client-generated `request_id` identifies a request/response pair.
- Server events are asynchronous and delivered through the same TCP connection.

## Request envelope

```json
{"kind":"REQUEST","request_id":"req-001","action":"PING","data":{}}
```

## Response envelope

```json
{"kind":"RESPONSE","request_id":"req-001","status":"OK","data":{"reply":"PONG"}}
```

Error response has `status: ERROR`, `code`, and `message`.

## Event envelope

```json
{"kind":"EVENT","event":"TASK_CREATED","data":{"task":{"id":5,"title":"PBO"}}}
```

## Actions

| Action | Authentication | Input data | Successful result |
|---|---|---|---|
| PING | No | `{}` | `reply: PONG` |
| ECHO | No | Any JSON object | `echo` mirrors submitted data |
| REGISTER | No | `username`, `password` | `user` public profile |
| LOGIN | No | `username`, `password` | `user` public profile; server binds session to socket |
| LOGOUT | Yes | `{}` | Session revoked |
| DISCONNECT | No | `{}` | Response then socket closed |
| GET_PROFILE | Yes | `{}` | `user` profile |
| GET_TASKS | Yes | `{}` | `tasks` array |
| CREATE_TASK | Yes | `title`, optional `description`, optional `priority` | `task`; broadcasts `TASK_CREATED` |
| UPDATE_TASK | Yes | `task_id` and supported task fields | `task`; broadcasts `TASK_UPDATED` |
| DELETE_TASK | Yes | `task_id` | `task_id`; broadcasts `TASK_DELETED` |
| GET_MESSAGES | Yes | optional `limit` (1–200) | chronological `messages` array |
| SEND_MESSAGE | Yes | `content` (1–2,000 chars) | saved `message`; broadcasts `NEW_MESSAGE` |

## Event names

- `TASK_CREATED`: task object in `data.task`.
- `TASK_UPDATED`: updated task object in `data.task`.
- `TASK_DELETED`: task ID in `data.task_id`.
- `NEW_MESSAGE`: saved message object in `data.message`.

## Authorization and validation

- Session is bound to the TCP connection; client does not supply a session token.
- All authenticated users may list tasks, create tasks, update task status, and use chat.
- Only the creator may update task title, description, priority, or delete the task.
- Chat sender ID and username are derived by server from the authenticated user.
- Unknown fields are rejected by task/chat services.

## Framing note

TCP does not preserve application message boundaries. The receiver must collect bytes until a newline frame is complete. It must not assume one `recv()` call equals one JSON message.
