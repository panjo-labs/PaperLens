"""SQLite storage for accounts, projects, saved papers, tasks and recent activity (Python's built-in sqlite3, no server).

One small file is enough for this project's scale (the spec allows SQLite and asks for no production database unless needed).
A new connection is opened per operation: route handlers that touch the database are plain `def` functions, which FastAPI
runs in a worker thread, so a slow disk never blocks the event loop.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,          -- sha256 of the token: a stolen database cannot be used to log in
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS projects (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    archived    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS project_papers (
    id         INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    paper_id   TEXT NOT NULL,              -- Paper.id, e.g. "pubmed:123" or "crossref:10.1/x"
    paper_json TEXT NOT NULL,              -- the Paper as it was saved (so the project works without searching again)
    status     TEXT NOT NULL DEFAULT 'to_read',
    notes      TEXT NOT NULL DEFAULT '',
    tags       TEXT NOT NULL DEFAULT '[]', -- JSON list of strings
    added_at   TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (project_id, paper_id)
);
CREATE TABLE IF NOT EXISTS tasks (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
    title      TEXT NOT NULL,
    done       INTEGER NOT NULL DEFAULT 0,
    due_date   TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS activity (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    kind       TEXT NOT NULL,
    summary    TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gap_threads (
    id         INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    title      TEXT NOT NULL,
    entry_ids  TEXT NOT NULL,              -- JSON list of the project_papers ids under discussion
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gap_messages (
    id         INTEGER PRIMARY KEY,
    thread_id  INTEGER NOT NULL REFERENCES gap_threads(id) ON DELETE CASCADE,
    role       TEXT NOT NULL,              -- "user" or "assistant"
    content    TEXT NOT NULL,              -- the user's words, or the assistant's conversational message
    payload    TEXT NOT NULL DEFAULT '{}', -- assistant turns: checked points, questions, status, reasons (JSON)
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gap_threads_project ON gap_threads(project_id);
CREATE TABLE IF NOT EXISTS network_cache (
    project_id INTEGER PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    signature  TEXT NOT NULL,              -- the saved paper ids it was built from: a change means rebuild
    built_at   TEXT NOT NULL,
    network    TEXT NOT NULL               -- the ProjectNetwork as JSON
);
CREATE INDEX IF NOT EXISTS idx_projects_user ON projects(user_id);
CREATE INDEX IF NOT EXISTS idx_papers_project ON project_papers(project_id);
CREATE INDEX IF NOT EXISTS idx_tasks_user ON tasks(user_id);
CREATE INDEX IF NOT EXISTS idx_activity_user ON activity(user_id, created_at);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """One connection for one unit of work: committed on success, rolled back on any error, always closed."""
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
