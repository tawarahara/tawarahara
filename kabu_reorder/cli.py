"""コマンドライン入口。

  scan     期限切れ注文を検出して記録する(大引け後に実行)
  reorder  記録済みの注文を再発注する(翌営業日の朝に実行)
  run      scan の後に reorder を行う
  list     記録を表示する

既定はドライラン。実際に発注するには --execute を付ける。
終了コード: 0=正常 / 1=発注失敗あり / 2=設定・認証・通信エラー
"""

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
    p = argparse.ArgumentParser(prog="kabu-reorder", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["scan", "reorder", "run", "list"])
    p.add_argument("--execute", action="store_true", help="実際に発注する(既定はドライラン)")
    p.add_argument("--today", help="基準日 yyyyMMdd(既定: 日本時間の今日)")
    p.add_argument("--env-file", default=".env", help="設定ファイル(既定: .env)")
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def _print_list(store: Store) -> None:
    rows = store.all()
    if not rows:
        print("記録はありません")
        return
    print("元注文ID\t銘柄\t期限\t回数\t状態\t新注文ID\t理由")
    for r in rows:
        print("\t".join(str(x) for x in (
            r["orig_order_id"], r["symbol"], r["expire_day"], r["generation"],
            r["status"], r["new_order_id"] or "-", r["reason"] or "-")))


def main(argv: list[str] | None = None, env: dict | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", force=True)
    try:
        cfg = from_env(env, args.env_file)
        today: date = parse_yyyymmdd(args.today) if args.today else today_jst()
        holidays = load_holidays(cfg.holidays_file)
    except (ConfigError, ValueError, OSError) as e:
        log.error("設定エラー: %s", e)
        return 2

    store = Store(cfg.db_path)
    try:
        if args.command == "list":
            _print_list(store)
            return 0

        if cfg.env == "prod" and args.execute:
            log.warning("本番環境(%s)へ実際に発注します", cfg.base_url)
        client = KabuClient(cfg.base_url, cfg.api_password, cfg.timeout)
        failed = 0
        try:
            client.authenticate()
            if args.command in ("scan", "run"):
                s = service.scan(client, store, cfg, today)
                log.info("検出結果: 登録=%d 対象外=%d 記録済み=%d", s.queued, s.skipped, s.known)
            if args.command in ("reorder", "run"):
                r = service.reorder(client, store, cfg, today, args.execute, holidays)
                failed = r.failed
                log.info("再発注結果%s: 発注=%d 予定=%d 失敗=%d 翌日待ち=%d 期限超過=%d 持ち越し=%d",
                         "" if args.execute else "(ドライラン)", r.sent, r.would_send,
                         r.failed, r.waiting, r.stale, r.deferred)
        except KabuApiError as e:
            log.error("APIエラー: %s", e)
            return 2
        return 1 if failed else 0
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())
