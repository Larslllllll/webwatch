"""SQLite history so every check is auditable and versions can be replayed."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .extract import Snapshot

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL,
    digest TEXT NOT NULL,
    text TEXT NOT NULL,
    prices TEXT NOT NULL DEFAULT '',
    availability TEXT NOT NULL DEFAULT '',
    seen_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_snapshots_url_time ON snapshots(url, seen_at DESC);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL,
    kinds TEXT NOT NULL,
    summary TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str | Path = "webwatch.db"):
        self.path = str(path)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self): return self
    def __exit__(self, *exc): self.close()

    def latest(self, url: str) -> Snapshot | None:
        row = self.conn.execute(
            "SELECT * FROM snapshots WHERE url=? ORDER BY id DESC LIMIT 1", (url,)
        ).fetchone()
        if row is None:
            return None
        return Snapshot(
            url=row["url"], text=row["text"],
            prices=[p for p in row["prices"].split(",") if p],
            availability=[a for a in row["availability"].split(",") if a],
        )

    def save(self, snap: Snapshot) -> int:
        row = snap.to_row()
        cur = self.conn.execute(
            "INSERT INTO snapshots(url,digest,text,prices,availability,seen_at)"
            " VALUES(:url,:digest,:text,:prices,:availability,:seen_at)",
            {**row, "seen_at": _now()},
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def record_event(self, url: str, kinds: list[str], summary: str) -> None:
        self.conn.execute(
            "INSERT INTO events(url,kinds,summary,created_at) VALUES(?,?,?,?)",
            (url, ",".join(kinds), summary, _now()),
        )
        self.conn.commit()

    def history(self, url: str, limit: int = 20) -> list[dict]:
        rows = self.conn.execute(
            "SELECT id,url,digest,prices,availability,seen_at FROM snapshots"
            " WHERE url=? ORDER BY id DESC LIMIT ?", (url, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def events(self, limit: int = 20) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]
