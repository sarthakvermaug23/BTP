"""SQLite storage. One file (data/study.db by default).

The `events` table is append-only: database triggers refuse UPDATE and DELETE,
so a logged click cannot be changed afterwards.
"""
import sqlite3
import threading
import time
from contextlib import contextmanager

from app.config import path

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY, participant_code TEXT UNIQUE, condition TEXT,
    stage TEXT, next_pos INTEGER DEFAULT 1, practice_pos INTEGER DEFAULT 1, break_done INTEGER DEFAULT 0,
    started_at_ms INTEGER, ended_at_ms INTEGER, data_kept INTEGER,   -- data_kept: 1 keep, 0 withdrawn, NULL not asked yet
    config_json TEXT, stream_json TEXT);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, server_ts_ms INTEGER,
    session_id TEXT, participant_code TEXT, condition TEXT, event_type TEXT, action_id TEXT,
    stream_position INTEGER, shown_at_ms INTEGER, decided_at_ms INTEGER, latency_ms REAL, decision TEXT,
    tier TEXT, was_planted INTEGER, undo_clicked INTEGER, undo_latency_ms REAL, post_break INTEGER,
    mouse_path_json TEXT, is_practice INTEGER DEFAULT 0);

CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'events is append-only'); END;

CREATE TABLE IF NOT EXISTS labels (
    id INTEGER PRIMARY KEY AUTOINCREMENT, participant_code TEXT, action_id TEXT,
    risk_label TEXT, reversibility_label TEXT, latency_ms REAL, risk_latency_ms REAL,
    reversibility_latency_ms REAL, labelled_at_ms INTEGER, UNIQUE (participant_code, action_id));

CREATE TABLE IF NOT EXISTS questionnaire (
    session_id TEXT PRIMARY KEY, participant_code TEXT, answers_json TEXT, free_text TEXT, submitted_at_ms INTEGER);
"""

EVENT_COLUMNS = ["session_id", "participant_code", "condition", "event_type", "action_id", "stream_position",
                 "shown_at_ms", "decided_at_ms", "latency_ms", "decision", "tier", "was_planted", "undo_clicked",
                 "undo_latency_ms", "post_break", "mouse_path_json", "is_practice"]


def now_ms():
    return int(time.time() * 1000)


class Store:
    """A thin wrapper around one SQLite connection, safe to use from several threads."""

    def __init__(self, db_path):
        full = path(db_path)
        full.parent.mkdir(parents=True, exist_ok=True)
        self.path = full
        self.con = sqlite3.connect(full, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA journal_mode=WAL")   # survives a crash mid-write
        self.con.execute("PRAGMA synchronous=FULL")   # every commit is flushed to disk
        self.con.executescript(SCHEMA)
        self.lock = threading.RLock()

    @contextmanager
    def transaction(self):
        with self.lock:
            if self.con.in_transaction:
                yield
            else:
                with self.con:
                    self.con.execute("BEGIN IMMEDIATE")
                    yield

    def write(self, sql, args=()):
        with self.transaction():
            cur = self.con.execute(sql, args)
            return cur.lastrowid

    def rows(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.con.execute(sql, args).fetchall()]

    def columns(self, sql):
        with self.lock:
            return [item[0] for item in self.con.execute(sql).description]

    def close(self):
        with self.lock:
            self.con.close()

    def one(self, sql, args=()):
        found = self.rows(sql, args)
        return found[0] if found else None

    def log_event(self, **fields):
        """Append one event. Unknown fields are an error so typos cannot be lost silently."""
        extra = set(fields) - set(EVENT_COLUMNS)
        if extra:
            raise ValueError(f"unknown event fields: {extra}")
        cols = ["server_ts_ms"] + list(fields)
        marks = ",".join("?" * len(cols))
        return self.write(f"INSERT INTO events ({','.join(cols)}) VALUES ({marks})", [now_ms()] + list(fields.values()))

    def is_synthetic(self):
        row = self.one("SELECT value FROM meta WHERE key = 'synthetic'")
        return bool(row and row["value"] == "1")
