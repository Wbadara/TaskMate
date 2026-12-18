"""Small, thread-safe SQLite access layer for TaskMate.

A new SQLite connection is created for each operation. This avoids sharing a
single connection across the server's client-handler threads.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Sequence, Any


class DatabaseManager:
    """Owns database connections and provides basic query operations."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        project_root = Path(__file__).resolve().parent.parent
        self.db_path = Path(db_path) if db_path else project_root / "data" / "taskmate.db"
        self.schema_path = Path(__file__).resolve().parent / "schema.sql"

        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """Create, configure, and safely close one connection."""
        connection = sqlite3.connect(str(self.db_path), timeout=5.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")

        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        """Create the database tables and indexes if they do not exist."""
        schema = self.schema_path.read_text(encoding="utf-8")
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(schema)

    def execute(self, query: str, parameters: Sequence[Any] = ()) -> int:
        """Execute INSERT/UPDATE/DELETE and return the affected row count.

        SQL values must be passed through ``parameters`` rather than formatted
        into the query string. This helps prevent SQL injection.
        """
        with self._connection() as connection:
            cursor = connection.execute(query, tuple(parameters))
            return cursor.rowcount

    def insert(self, query: str, parameters: Sequence[Any] = ()) -> int:
        """Execute an INSERT statement and return the new row ID."""
        with self._connection() as connection:
            cursor = connection.execute(query, tuple(parameters))
            return int(cursor.lastrowid)

    def fetch_one(
        self, query: str, parameters: Sequence[Any] = ()
    ) -> dict[str, Any] | None:
        """Return one row as a dictionary, or None when no row matches."""
        with self._connection() as connection:
            row = connection.execute(query, tuple(parameters)).fetchone()
            return dict(row) if row is not None else None

    def fetch_all(
        self, query: str, parameters: Sequence[Any] = ()
    ) -> list[dict[str, Any]]:
        """Return all matching rows as dictionaries."""
        with self._connection() as connection:
            rows = connection.execute(query, tuple(parameters)).fetchall()
            return [dict(row) for row in rows]
