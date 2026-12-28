"""SQLite storage. The `events` table is the append-only ledger (design section 4.12)."""
import sqlite3
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,              -- doc | image | voice | text
    pillar TEXT NOT NULL,            -- professional | personal
    name TEXT NOT NULL,
    path TEXT,
    text TEXT,
    status TEXT NOT NULL DEFAULT 'uploaded',  -- uploaded | processed | failed
    error TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER REFERENCES sources(id),
    pillar TEXT NOT NULL,
    category TEXT NOT NULL,
    content TEXT NOT NULL,
    confidence REAL NOT NULL DEFAULT 0.7,
    status TEXT NOT NULL DEFAULT 'proposed',   -- proposed | confirmed | rejected
    privacy TEXT NOT NULL DEFAULT 'public_ok', -- public_ok | ask_first | private
    origin TEXT NOT NULL DEFAULT 'extracted',  -- extracted | user
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS profile_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    number INTEGER NOT NULL,
    body TEXT NOT NULL,              -- JSON
    fact_count INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    actor TEXT NOT NULL,             -- user | intake_agent | profile_agent | system
    type TEXT NOT NULL,
    entity_type TEXT,
    entity_id INTEGER,
    detail TEXT                      -- JSON (diff, reason, token usage...)
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS aspirations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pillar TEXT NOT NULL,            -- professional | personal
    platform TEXT,                   -- linkedin | instagram | youtube | NULL = general
    goal TEXT NOT NULL,
    audience TEXT,
    priority INTEGER NOT NULL DEFAULT 2,
    status TEXT NOT NULL DEFAULT 'active',   -- active | archived
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version INTEGER NOT NULL,
    reason TEXT,
    profile_version INTEGER,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS plan_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL REFERENCES plans(id),
    platform TEXT NOT NULL,
    pillar TEXT NOT NULL,
    theme TEXT,
    format TEXT NOT NULL,
    title TEXT NOT NULL,
    angle TEXT,
    rationale TEXT,
    scheduled_at TEXT,               -- local naive ISO 'YYYY-MM-DDTHH:MM'
    -- proposed|accepted|rejected|drafted|approved|scheduled|posted|failed|cancelled
    status TEXT NOT NULL DEFAULT 'proposed',
    locked INTEGER NOT NULL DEFAULT 0,
    rejection_reason TEXT,
    origin TEXT NOT NULL DEFAULT 'agent',    -- agent | user
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS media (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    path TEXT NOT NULL,
    mime TEXT NOT NULL,
    checksum TEXT NOT NULL,
    public_token TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES plan_items(id),
    version INTEGER NOT NULL,
    payload TEXT NOT NULL,           -- JSON: platform fields + media_ids
    author TEXT NOT NULL,            -- agent | user
    checks TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    draft_id INTEGER NOT NULL REFERENCES drafts(id),
    payload_hash TEXT NOT NULL,
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS publish_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    approval_id INTEGER NOT NULL REFERENCES approvals(id),
    item_id INTEGER NOT NULL REFERENCES plan_items(id),
    platform TEXT NOT NULL,
    scheduled_at TEXT NOT NULL,
    -- queued|needs_confirm|posted|manual|dry_run|failed|cancelled
    status TEXT NOT NULL DEFAULT 'queued',
    mode TEXT,                       -- live | dry_run | manual
    attempts INTEGER NOT NULL DEFAULT 0,
    external_id TEXT,
    external_url TEXT,
    error TEXT,
    verified TEXT,                   -- match | mismatch | unverifiable
    verify_note TEXT,
    posted_at TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'events is append-only'); END;
"""


def connect() -> sqlite3.Connection:
    config.ensure_dirs()
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def session():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init() -> None:
    with session() as c:
        c.executescript(SCHEMA)
