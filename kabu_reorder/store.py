"""再発注待ちの記録(SQLite)。元注文IDを主キーにして二重発注を防ぐ。

入力: 検出した期限切れ注文の情報、発注結果
出力: SQLite ファイル(設定の db_path)への保存、および保存済み記録の読み出し

記録 1 件は期限切れになった元注文 1 件に対応する。状態は次のように変わる。
  pending → sending → sent     (発注成功)
  pending → sending → failed   (発注失敗)
  pending → skipped            (期限切れから日数がたちすぎた)
  (登録時から) skipped         (自動再発注できない注文)
自動で発注されるのは pending の記録だけである。
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import date, datetime

from .calendar_jp import JST

# 記録の状態(status 列の値)
PENDING = "pending"     # 再発注待ち
SENDING = "sending"     # 送信開始済み(結果未確定。自動では再送しない)
SENT = "sent"           # 再発注済み
FAILED = "failed"       # 発注失敗(自動では再送しない)
SKIPPED = "skipped"     # 対象外

# テーブル定義。各列の意味:
#   orig_order_id  期限切れになった元注文の ID(主キー。同じ注文は 1 件しか登録できない)
#   product        商品区分(1=現物、2=信用)
#   symbol         銘柄コード
#   expire_day     元注文の有効期限日(yyyy-mm-dd)
#   generation     この注文を再発注すると通算で何回目になるか(初回=1)
#   payload        発注内容(JSON 文字列)。対象外の記録は NULL
#   status         状態(上の 5 種類)
#   reason         対象外・失敗の理由
#   new_order_id   再発注で受け付けられた新しい注文の ID
#   detected_at    検出した日時(日本時間)
#   processed_at   状態を更新した日時(日本時間)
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
    """出力: 日本時間の現在日時(秒まで、ISO 8601 形式の文字列)。"""
    return datetime.now(JST).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str):
        """入力: path = SQLite ファイルのパス。":memory:" はメモリ上(テスト用)。

        ファイルとテーブルが無ければ作成する。
        """
        # 分岐: ファイルに保存する場合 → 保存先のフォルダーが無ければ作る
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._db = sqlite3.connect(path)       # データベース接続
        self._db.row_factory = sqlite3.Row     # 行を列名で参照できるようにする
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        """データベース接続を閉じる。"""
        self._db.close()

    def has(self, orig_order_id: str) -> bool:
        """入力: 元注文 ID。出力: その注文が(状態を問わず)記録済みなら True。"""
        cur = self._db.execute(
            "SELECT 1 FROM reorders WHERE orig_order_id = ?", (orig_order_id,))
        return cur.fetchone() is not None

    def generation_for(self, order_id: str) -> int:
        """この注文が期限切れになった場合の再発注回数を求める。

        入力: order_id = 期限切れになった注文の ID
        出力: 再発注回数。この注文自体が過去の再発注で作られたものなら、その回数 + 1。
              そうでなければ 1(初回)
        """
        cur = self._db.execute(
            "SELECT generation FROM reorders WHERE new_order_id = ?", (order_id,))
        row = cur.fetchone()   # この注文を作った再発注の記録。無ければ None
        # 分岐: 記録あり(再発注で作られた注文) → 回数 + 1 / 記録なし → 1
        return (row["generation"] + 1) if row else 1

    def add(self, orig_order_id: str, product: int, symbol: str, expire_day: date,
            generation: int, payload: dict | None, status: str, reason: str = "") -> bool:
        """記録を 1 件追加する。

        入力: orig_order_id = 元注文 ID      product    = 商品区分
              symbol        = 銘柄コード     expire_day = 元注文の有効期限日
              generation    = 再発注回数     payload    = 発注内容(対象外なら None)
              status        = 状態           reason     = 理由
        出力: 追加できたら True。同じ元注文 ID が既にあれば何も変更せず False
        """
        # INSERT OR IGNORE: 主キーが重複する場合はエラーにせず、何もしない
        cur = self._db.execute(
            "INSERT OR IGNORE INTO reorders (orig_order_id, product, symbol, expire_day,"
            " generation, payload, status, reason, detected_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (orig_order_id, product, symbol, expire_day.isoformat(), generation,
             json.dumps(payload, ensure_ascii=False) if payload is not None else None,
             status, reason, _now()))
        self._db.commit()
        # rowcount: 実際に追加された行数。1 なら追加、0 なら重複で無視された
        return cur.rowcount == 1

    def pending(self) -> list[dict]:
        """出力: 状態が pending の記録のリスト。有効期限日の古い順、同日は元注文 ID 順。"""
        cur = self._db.execute(
            "SELECT * FROM reorders WHERE status = ? ORDER BY expire_day, orig_order_id",
            (PENDING,))
        return [self._row(r) for r in cur.fetchall()]

    def all(self) -> list[dict]:
        """出力: 全記録のリスト。検出日時の古い順。"""
        cur = self._db.execute("SELECT * FROM reorders ORDER BY detected_at, orig_order_id")
        return [self._row(r) for r in cur.fetchall()]

    def get(self, orig_order_id: str) -> dict | None:
        """入力: 元注文 ID。出力: その記録。無ければ None。"""
        cur = self._db.execute(
            "SELECT * FROM reorders WHERE orig_order_id = ?", (orig_order_id,))
        row = cur.fetchone()
        return self._row(row) if row else None

    def mark(self, orig_order_id: str, status: str, reason: str = "",
             new_order_id: str | None = None) -> None:
        """記録の状態を更新し、処理日時を現在時刻にする。

        入力: orig_order_id = 元注文 ID      status = 新しい状態
              reason        = 理由           new_order_id = 新しい注文 ID(発注成功時のみ)
        出力: なし(データベースを更新する)
        """
        self._db.execute(
            "UPDATE reorders SET status = ?, reason = ?, new_order_id = ?, processed_at = ?"
            " WHERE orig_order_id = ?",
            (status, reason, new_order_id, _now(), orig_order_id))
        self._db.commit()

    @staticmethod
    def _row(row: sqlite3.Row) -> dict:
        """入力: データベースの 1 行。出力: 辞書。

        payload は JSON 文字列から辞書へ(NULL は None)、expire_day は文字列から日付へ変換する。
        """
        d = dict(row)
        d["payload"] = json.loads(d["payload"]) if d["payload"] else None
        d["expire_day"] = date.fromisoformat(d["expire_day"])
        return d
