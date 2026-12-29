"""SQLite persistence.

Schema changes are append-only migrations tracked with ``PRAGMA user_version``. One
connection is shared between request threads and background workers, guarded by a
re-entrant lock. Domain events raised inside a transaction are delivered to
subscribers only after it commits.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

Row = dict[str, Any]
Listener = Callable[[str, dict[str, Any]], None]

MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE stories (
      id TEXT PRIMARY KEY, epic TEXT, title TEXT NOT NULL, priority TEXT, story TEXT,
      acceptance TEXT NOT NULL DEFAULT '[]',
      linear_id TEXT, linear_identifier TEXT, linear_url TEXT
    );
    CREATE TABLE test_cases (
      id TEXT PRIMARY KEY, title TEXT NOT NULL, story_id TEXT, covers TEXT NOT NULL DEFAULT '[]',
      type TEXT, priority TEXT, automation TEXT, preconditions TEXT, steps TEXT NOT NULL DEFAULT '[]',
      source TEXT NOT NULL DEFAULT 'repo', status TEXT NOT NULL DEFAULT 'active', created_at TEXT,
      linear_id TEXT, linear_identifier TEXT, linear_url TEXT
    );
    CREATE TABLE runs (
      id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT, suite TEXT, grep TEXT, projects TEXT,
      status TEXT NOT NULL, trigger TEXT, started_at TEXT, finished_at TEXT,
      total INTEGER DEFAULT 0, passed INTEGER DEFAULT 0, failed INTEGER DEFAULT 0,
      flaky INTEGER DEFAULT 0, skipped INTEGER DEFAULT 0,
      duration_ms INTEGER DEFAULT 0, faults TEXT DEFAULT '[]', exit_code INTEGER, error TEXT
    );
    CREATE TABLE results (
      id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
      key TEXT, title TEXT, title_path TEXT, file TEXT, line INTEGER, project TEXT,
      test_case_ids TEXT, story_ids TEXT, tags TEXT, outcome TEXT, duration_ms INTEGER, retries INTEGER,
      error_message TEXT, error_stack TEXT, error_location TEXT, steps TEXT, attachments TEXT,
      annotations TEXT, defect_id INTEGER
    );
    CREATE INDEX results_run ON results(run_id);
    CREATE INDEX results_key ON results(key);
    CREATE TABLE manual_results (
      id INTEGER PRIMARY KEY AUTOINCREMENT, test_case_id TEXT NOT NULL, status TEXT NOT NULL,
      notes TEXT, tester TEXT, created_at TEXT NOT NULL
    );
    CREATE TABLE defects (
      id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, severity TEXT NOT NULL, priority TEXT,
      status TEXT NOT NULL, signature TEXT, test_key TEXT, test_case_id TEXT, story_id TEXT,
      test_title TEXT, project TEXT, environment TEXT, steps TEXT DEFAULT '[]', expected TEXT,
      actual TEXT, error TEXT, evidence TEXT DEFAULT '[]',
      occurrences INTEGER DEFAULT 1, first_run_id INTEGER, last_run_id INTEGER, last_seen_at TEXT,
      passing_since_run INTEGER, faults TEXT DEFAULT '[]', triage TEXT, source TEXT DEFAULT 'automation',
      created_at TEXT NOT NULL, updated_at TEXT NOT NULL, fixed_at TEXT, closed_at TEXT,
      reopen_count INTEGER DEFAULT 0,
      linear_id TEXT, linear_identifier TEXT, linear_url TEXT, linear_state TEXT
    );
    CREATE INDEX defects_sig ON defects(signature);
    CREATE TABLE defect_events (
      id INTEGER PRIMARY KEY AUTOINCREMENT, defect_id INTEGER NOT NULL REFERENCES defects(id) ON DELETE CASCADE,
      at TEXT NOT NULL, type TEXT NOT NULL, from_status TEXT, to_status TEXT, note TEXT, actor TEXT
    );
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE explorer_sessions (
      id INTEGER PRIMARY KEY AUTOINCREMENT, charter TEXT, mode TEXT, status TEXT, started_at TEXT,
      finished_at TEXT, max_steps INTEGER, steps TEXT DEFAULT '[]', findings TEXT DEFAULT '[]',
      summary TEXT, error TEXT
    );
    CREATE TABLE ai_log (
      id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, feature TEXT, model TEXT,
      input_tokens INTEGER, output_tokens INTEGER
    );
    """,
)


class Database:
    def __init__(self, path: Path | str) -> None:
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript("PRAGMA journal_mode = WAL; PRAGMA foreign_keys = ON; PRAGMA busy_timeout = 3000;")
        self._lock = threading.RLock()
        self._depth = 0
        self._pending: list[tuple[str, dict[str, Any]]] = []
        self._listeners: list[Listener] = []
        self._migrate()

    def _migrate(self) -> None:
        version = self._conn.execute("PRAGMA user_version").fetchone()[0]
        for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
            try:
                self._conn.executescript(f"BEGIN; {script}; PRAGMA user_version = {number}; COMMIT;")
            except sqlite3.Error:
                self._conn.rollback()
                raise

    # ---------------------------------------------------------------- queries
    def all(self, query: str, *params: object) -> list[Row]:
        with self._lock:
            return [dict(row) for row in self._conn.execute(query, params).fetchall()]

    def get(self, query: str, *params: object) -> Row | None:
        with self._lock:
            row = self._conn.execute(query, params).fetchone()
        return dict(row) if row else None

    def run(self, query: str, *params: object) -> int:
        """Executes a statement and returns the number of affected rows."""
        with self._lock:
            return self._conn.execute(query, params).rowcount

    def insert(self, query: str, *params: object) -> int:
        """Executes an INSERT and returns the new row id."""
        with self._lock:
            row_id = self._conn.execute(query, params).lastrowid
        assert row_id is not None
        return row_id

    @contextmanager
    def tx(self) -> Iterator[None]:
        """Runs a block atomically. Nested blocks join the outer transaction."""
        with self._lock:
            if self._depth == 0:
                self._conn.execute("BEGIN")
            self._depth += 1
            try:
                yield
            except BaseException:
                self._depth -= 1
                if self._depth == 0:
                    self._conn.execute("ROLLBACK")
                    self._pending.clear()
                raise
            self._depth -= 1
            if self._depth:
                return
            self._conn.execute("COMMIT")
            events, self._pending = self._pending, []
        for event, payload in events:
            self._deliver(event, payload)

    # ---------------------------------------------------------------- domain events
    def subscribe(self, listener: Listener) -> None:
        self._listeners.append(listener)

    def emit(self, event: str, payload: dict[str, Any]) -> None:
        with self._lock:
            if self._depth:
                self._pending.append((event, payload))
                return
        self._deliver(event, payload)

    def _deliver(self, event: str, payload: dict[str, Any]) -> None:
        for listener in self._listeners:
            listener(event, payload)

    # ---------------------------------------------------------------- settings
    def setting(self, key: str, fallback: Any) -> Any:
        row = self.get("SELECT value FROM settings WHERE key = ?", key)
        return json.loads(row["value"]) if row else fallback

    def set_setting(self, key: str, value: object) -> None:
        self.run(
            "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            key,
            json.dumps(value),
        )

    def close(self) -> None:
        with self._lock:
            self._conn.close()
