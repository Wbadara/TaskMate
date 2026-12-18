# TaskMate — Student Collaboration & Task Management Application

TaskMate is a Tkinter desktop application backed by a multi-client TCP server and SQLite database.

## Features

- User registration, login, logout, and connection-bound server sessions.
- Shared task board: create, list, edit, status update, and delete.
- Server-enforced ownership rules for task detail editing and deletion.
- Shared real-time team chat with persistent message history.
- TCP communication using newline-delimited UTF-8 JSON.
- Multithreaded server and client receiver; Tkinter-safe worker queues.
- Connection and exception handling for server/client disconnects.

## Technology

Python 3.10+, Tkinter/ttk, TCP sockets, `threading`, `queue`, SQLite, JSON, `hashlib`, and `unittest`. No third-party runtime dependencies are required.

## Run

Start the server from this folder:

```bash
py -3 -m server.main
```

In a second terminal:

```bash
py -3 -m client.main
```

## Tests

```bash
py -3 -m unittest discover -s tests -v
```

## Documentation

See `docs/` for:

- `user-manual.md` — user instructions and permission rules.
- `protocol.md` — protocol and request/event reference.

## Database

The server creates `data/taskmate.db` automatically. Back up this file to preserve users, tasks, and chat messages. Do not distribute a database containing personal test accounts.

## Important limitations

The project uses plain TCP (no TLS), in-memory login sessions, one shared task workspace, and one global chat room. It is intended for local/trusted-LAN and should not be exposed to untrusted public networks.
