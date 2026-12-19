"""コマンドライン入口。

  scan     期限切れ注文を検出して記録する(大引け後に実行)
  reorder  記録済みの注文を再発注する(翌営業日の朝に実行)
  run      scan の後に reorder を行う
  list     記録を表示する

既定はドライラン。実際に発注するには --execute を付ける。
終了コード: 0=正常 / 1=発注失敗あり / 2=設定・認証・通信エラー
"""

# 入力: コマンドライン引数、環境変数、.env ファイル
# 出力: ログ(標準エラー出力)、list の一覧(標準出力)、終了コード

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date

from . import service
from .calendar_jp import load_holidays, parse_yyyymmdd, today_jst
from .client import KabuApiError, KabuClient
from .config import ConfigError, from_env
from .store import Store

log = logging.getLogger("kabu_reorder")


def _parser() -> argparse.ArgumentParser:
    """出力: コマンドライン引数の定義。"""
    p = argparse.ArgumentParser(prog="kabu-reorder", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    # command: 実行する処理(必須)
    p.add_argument("command", choices=["scan", "reorder", "run", "list"])
    # --execute: 付けたときだけ実際に発注する
    p.add_argument("--execute", action="store_true", help="実際に発注する(既定はドライラン)")
    # --today: 基準日を固定する。動作確認用
    p.add_argument("--today", help="基準日 yyyyMMdd(既定: 日本時間の今日)")
    # --env-file: 設定ファイルの場所。空文字を渡すと読まない
    p.add_argument("--env-file", default=".env", help="設定ファイル(既定: .env)")
    # -v: 詳細なログを出す
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def _print_list(store: Store) -> None:
    """入力: 記録。出力: 全記録をタブ区切りで標準出力に表示する。"""
    rows = store.all()   # 全記録(検出日時の古い順)
    # 分岐: 記録が 1 件も無い → その旨を表示して終了
    if not rows:
        print("記録はありません")
        return
    print("元注文ID\t銘柄\t期限\t回数\t状態\t新注文ID\t理由")
    # 繰り返し: 記録 1 件ずつ。値が無い列は "-" を表示する
    for r in rows:
        print("\t".join(str(x) for x in (
            r["orig_order_id"], r["symbol"], r["expire_day"], r["generation"],
            r["status"], r["new_order_id"] or "-", r["reason"] or "-")))


def main(argv: list[str] | None = None, env: dict | None = None) -> int:
    """コマンドを 1 回実行する。

    入力: argv = コマンドライン引数(None なら実際の引数)
          env  = 環境変数の代わりに使う辞書(None なら実際の環境変数。テスト用)
    出力: 終了コード
          0 = 正常(発注 0 件、ドライラン、休業日を含む)
          1 = 発注に失敗した記録が 1 件以上ある
          2 = 設定の誤り、認証の失敗、API との通信エラー
    """
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", force=True)
    try:
        cfg = from_env(env, args.env_file)   # 設定
        # today: 基準日。--today の指定があればその日、無ければ日本時間の今日
        today: date = parse_yyyymmdd(args.today) if args.today else today_jst()
        holidays = load_holidays(cfg.holidays_file)   # 休業日の集合
    # 分岐: 設定値・日付の形式・休業日ファイルのどれかが不正 → 終了コード 2
    except (ConfigError, ValueError, OSError) as e:
        log.error("設定エラー: %s", e)
        return 2

    store = Store(cfg.db_path)   # 記録(SQLite)
    try:
        # 分岐: list → 記録を表示するだけ。API には接続しない。終了コード 0
        if args.command == "list":
            _print_list(store)
            return 0

        # 分岐: 本番環境で実際に発注する → 警告をログに出す
        if cfg.env == "prod" and args.execute:
            log.warning("本番環境(%s)へ実際に発注します", cfg.base_url)
        client = KabuClient(cfg.base_url, cfg.api_password, cfg.timeout)
        failed = 0   # 発注に失敗した件数。終了コードの判定に使う
        try:
            client.authenticate()
            # 分岐: scan または run → 期限切れ注文を検出して記録する
            if args.command in ("scan", "run"):
                s = service.scan(client, store, cfg, today)
                log.info("検出結果: 登録=%d 対象外=%d 記録済み=%d", s.queued, s.skipped, s.known)
            # 分岐: reorder または run → 記録済みの注文を再発注する
            if args.command in ("reorder", "run"):
                r = service.reorder(client, store, cfg, today, args.execute, holidays)
                failed = r.failed
                log.info("再発注結果%s: 発注=%d 予定=%d 失敗=%d 翌日待ち=%d 期限超過=%d 持ち越し=%d",
                         "" if args.execute else "(ドライラン)", r.sent, r.would_send,
                         r.failed, r.waiting, r.stale, r.deferred)
        # 分岐: 認証または注文一覧の取得で API エラー → 終了コード 2。
        # 個々の発注の失敗は service.reorder の中で記録され、ここには来ない
        except KabuApiError as e:
            log.error("APIエラー: %s", e)
            return 2
        # 分岐: 発注失敗が 1 件以上 → 終了コード 1 / 無し → 0
        return 1 if failed else 0
    # どの経路で終了しても、最後に必ず記録を閉じる
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())
