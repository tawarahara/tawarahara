"""再発注待ちの記録(SQLite)。元注文IDを主キーにして二重発注を防ぐ。"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import date, datetime

from .calendar_jp import JST

PENDING = "pending"     # 再発注待ち
SENDING = "sending"     # 送信開始済み(結果未確定。自動では再送しない)
SENT = "sent"           # 再発注済み
FAILED = "failed"       # 発注失敗(自動では再送しない)
SKIPPED = "skipped"     # 対象外

_SCHEMA = """
CREATE TABLE IF NOT EXISTS reorders (
    orig_order_id TEXT PRIMARY KEY,
    product       INTEGER NOT NULL,
    symbol        TEXT NOT NULL,
    expire_day    TEXT NOT NULL,
    generation    INTEGER NOT NULL,
    payload       TEXT,
    status        TEXT NOT NULL,
    reason        TEXT,
    new_order_id  TEXT,
    detected_at   TEXT NOT NULL,
    processed_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_reorders_new ON reorders(new_order_id);
"""


def _now() -> str:
    return datetime.now(JST).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    def has(self, orig_order_id: str) -> bool:
        cur = self._db.execute(
            "SELECT 1 FROM reorders WHERE orig_order_id = ?", (orig_order_id,))
        return cur.fetchone() is not None

    def generation_for(self, order_id: str) -> int:
        """この注文が期限切れになった場合の再発注回数(初回=1)。"""
        cur = self._db.execute(
            "SELECT generation FROM reorders WHERE new_order_id = ?", (order_id,))
        row = cur.fetchone()
        return (row["generation"] + 1) if row else 1

    def add(self, orig_order_id: str, product: int, symbol: str, expire_day: date,
            generation: int, payload: dict | None, status: str, reason: str = "") -> bool:
        """記録を追加する。既に同じ元注文IDがあれば何もしないで False。"""
        cur = self._db.execute(
            "INSERT OR IGNORE INTO reorders (orig_order_id, product, symbol, expire_day,"
            " generation, payload, status, reason, detected_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (orig_order_id, product, symbol, expire_day.isoformat(), generation,
             json.dumps(payload, ensure_ascii=False) if payload is not None else None,
             status, reason, _now()))
        self._db.commit()
        return cur.rowcount == 1

    def pending(self) -> list[dict]:
        cur = self._db.execute(
            "SELECT * FROM reorders WHERE status = ? ORDER BY expire_day, orig_order_id",
            (PENDING,))
        return [self._row(r) for r in cur.fetchall()]

    def all(self) -> list[dict]:
        cur = self._db.execute("SELECT * FROM reorders ORDER BY detected_at, orig_order_id")
        return [self._row(r) for r in cur.fetchall()]

    def get(self, orig_order_id: str) -> dict | None:
        cur = self._db.execute(
            "SELECT * FROM reorders WHERE orig_order_id = ?", (orig_order_id,))
        row = cur.fetchone()
        return self._row(row) if row else None

    def mark(self, orig_order_id: str, status: str, reason: str = "",
             new_order_id: str | None = None) -> None:
        self._db.execute(
            "UPDATE reorders SET status = ?, reason = ?, new_order_id = ?, processed_at = ?"
            " WHERE orig_order_id = ?",
            (status, reason, new_order_id, _now(), orig_order_id))
        self._db.commit()

    @staticmethod
    def _row(row: sqlite3.Row) -> dict:
        d = dict(row)
        d["payload"] = json.loads(d["payload"]) if d["payload"] else None
        d["expire_day"] = date.fromisoformat(d["expire_day"])
        return d
