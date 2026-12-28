"""Append-only event ledger helpers."""
import json
import sqlite3
from typing import Any


def log(conn: sqlite3.Connection, actor: str, type_: str, entity_type: str | None = None,
        entity_id: int | None = None, detail: dict[str, Any] | None = None) -> None:
    conn.execute(
        "INSERT INTO events (actor, type, entity_type, entity_id, detail) VALUES (?,?,?,?,?)",
        (actor, type_, entity_type, entity_id, json.dumps(detail) if detail else None),
    )


def recent(conn: sqlite3.Connection, limit: int = 200, type_prefix: str | None = None) -> list[dict]:
    q = "SELECT * FROM events"
    args: list[Any] = []
    if type_prefix:
        q += " WHERE type LIKE ?"
        args.append(type_prefix + "%")
    q += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    rows = conn.execute(q, args).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["detail"] = json.loads(d["detail"]) if d["detail"] else None
        out.append(d)
    return out
