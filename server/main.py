"""Command-line entry point for the TaskMate TCP server."""

from __future__ import annotations

import argparse
import logging
import threading

from server.server import TaskMateServer


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the TaskMate TCP server.")
    parser.add_argument("--host", default="0.0.0.0", help="Interface to bind (default: all interfaces).")
    parser.add_argument("--port", type=int, default=5050, help="TCP port (default: 5050).")
    parser.add_argument("--db", default=None, help="Optional SQLite database file path.")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    server = TaskMateServer(args.host, args.port, db_path=args.db)
    host, port = server.start()
    print(f"TaskMate server listening on {host}:{port}. Press Ctrl+C to stop.")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        print("Stopping TaskMate server...")
        server.stop()


if __name__ == "__main__":
    main()
