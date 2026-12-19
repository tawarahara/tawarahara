"""検出(scan)と再発注(reorder)の処理本体。

scan   : 入力 = API の注文一覧      出力 = 記録(pending または skipped)の追加
reorder: 入力 = pending の記録      出力 = API への発注と、記録の状態更新

どちらも処理件数を集計した結果(ScanResult / ReorderResult)を返す。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date

from . import store as st
from .calendar_jp import is_business_day
from .client import KabuApiError, KabuClient
from .config import Config
from .reorder import (PRODUCT_CASH, PRODUCT_MARGIN, NotReorderable, build_payload,
                      expire_date, is_expired)

log = logging.getLogger("kabu_reorder")


@dataclass
class ScanResult:
    """scan の集計結果。"""

    queued: int = 0      # 再発注待ちに登録
    skipped: int = 0     # 対象外として記録
    known: int = 0       # 記録済みのため無視


@dataclass
class ReorderResult:
    """reorder の集計結果。"""

    business_day: bool = True   # 基準日が取引所営業日だったか。False なら何も処理していない
    sent: int = 0        # 再発注済み
    would_send: int = 0  # ドライランで送信対象だった件数
    failed: int = 0      # 発注失敗
    waiting: int = 0     # 翌日未到来のため待機
    stale: int = 0       # 古すぎるため対象外
    deferred: int = 0    # 上限超過で次回へ持ち越し
    new_order_ids: list[str] = field(default_factory=list)   # 発注成功で得た新しい注文 ID


def scan(client: KabuClient, store: st.Store, cfg: Config, today: date) -> ScanResult:
    """期限切れ注文を検出して記録する。発注は行わない。

    入力: client = API クライアント(認証済み)   store = 記録
          cfg    = 設定                          today = 基準日
    出力: ScanResult(登録・対象外・記録済みの件数)
    例外: KabuApiError(注文一覧を取得できない)
    終了条件: 現物・信用の全注文を調べ終える
    """
    result = ScanResult()
    # 繰り返し: 商品区分ごと(現物 → 信用)。
    # 現物と信用を別々に問い合わせるのは、注文がどちらの商品かを確実に区別するため
    for product in (PRODUCT_CASH, PRODUCT_MARGIN):
        # 繰り返し: その商品の注文 1 件ずつ。終了条件 = 全件を調べ終える
        for order in client.get_orders(product=product, details=True):
            # 分岐: 期限切れでない(有効中・取消・全約定など) → 次の注文へ
            if not is_expired(order, cfg.expire_rec_types):
                continue
            order_id = str(order.get("ID") or "")   # 元注文の ID
            # 分岐: ID が無い → 記録の主キーにできないため次の注文へ
            if not order_id:
                continue
            # 分岐: 記録済み → 二重登録しないで次の注文へ
            if store.has(order_id):
                result.known += 1
                continue
            symbol = str(order.get("Symbol") or "")                 # 銘柄コード
            exp = expire_date(order, cfg.expire_rec_types, today)   # 元注文の有効期限日
            generation = store.generation_for(order_id)             # 再発注回数(初回=1)
            try:
                # 分岐: 再発注回数が上限を超える → 対象外。
                # 約定しない注文を際限なく出し直し続けることを防ぐ
                if generation > cfg.max_generations:
                    raise NotReorderable(
                        f"再発注回数の上限({cfg.max_generations}回)に達しました")
                payload = build_payload(order, product, cfg)   # 発注内容
            # 分岐: 自動再発注できない注文 → 理由を付けて skipped で記録し、次の注文へ
            except NotReorderable as e:
                store.add(order_id, product, symbol, exp, generation, None,
                          st.SKIPPED, str(e))
                result.skipped += 1
                log.warning("対象外 注文=%s 銘柄=%s 理由=%s", order_id, symbol, e)
                continue
            # ここまで来た注文は再発注できる → pending で記録する
            store.add(order_id, product, symbol, exp, generation, payload, st.PENDING)
            result.queued += 1
            log.info("検出 注文=%s 銘柄=%s 期限=%s 数量=%s 価格=%s",
                     order_id, symbol, exp, payload["Qty"], payload["Price"])
    return result


def reorder(client: KabuClient, store: st.Store, cfg: Config, today: date,
            execute: bool, holidays: frozenset[date] = frozenset()) -> ReorderResult:
    """有効期限の翌日以降になった記録を再発注する。

    入力: client   = API クライアント(認証済み)   store = 記録
          cfg      = 設定                          today = 基準日
          execute  = True なら実際に発注する。False はドライラン(送信も記録の更新もしない)
          holidays = 休業日の集合
    出力: ReorderResult(発注・失敗・待機などの件数と、新しい注文 ID)
    終了条件: 基準日が休業日なら即終了。営業日なら pending の全記録を調べ終える
    """
    result = ReorderResult()
    # 分岐: 基準日が取引所休業日 → 何も発注せずに終了
    if not is_business_day(today, holidays):
        result.business_day = False
        log.info("%s は取引所休業日のため再発注しません", today)
        return result

    # 繰り返し: pending の記録 1 件ずつ(有効期限日の古い順)。終了条件 = 全件を調べ終える
    for rec in store.pending():
        oid = rec["orig_order_id"]                 # 元注文の ID
        age = (today - rec["expire_day"]).days     # 有効期限日からの経過日数
        # 分岐: 経過日数が 0 以下(有効期限の当日以前) → まだ翌日でないため待機
        if age <= 0:
            result.waiting += 1
            continue
        # 分岐: 経過日数が上限を超えた → 古すぎるため対象外
        if age > cfg.max_age_days:
            # 分岐: 実行時のみ記録を skipped に更新(ドライランでは記録を変えない)
            if execute:
                store.mark(oid, st.SKIPPED, f"期限切れから{age}日経過のため対象外")
            result.stale += 1
            log.warning("対象外 注文=%s 期限切れから%d日経過", oid, age)
            continue
        # 分岐: この実行で扱った件数(成功 + ドライラン分 + 失敗)が上限に達した
        # → pending のまま次回の実行へ持ち越す
        if result.sent + result.would_send + result.failed >= cfg.max_orders_per_run:
            result.deferred += 1
            continue

        # payload: 送信する発注内容。記録を書き換えないよう複製して使う
        payload = dict(rec["payload"])
        # 分岐: ドライラン → 発注内容をログに出すだけで次の記録へ
        if not execute:
            result.would_send += 1
            log.info("[ドライラン] 再発注予定 元注文=%s %s", oid, payload)
            continue

        # 分岐: 注文パスワードの設定あり → 送信するボディにだけ付ける(記録には残さない)
        if cfg.order_password:
            payload["Password"] = cfg.order_password
        # 送信前に状態を確定させる。異常終了しても自動再送されない。
        store.mark(oid, st.SENDING, "送信開始")
        try:
            new_id = client.send_order(payload)   # 受け付けられた新しい注文の ID
        # 分岐: 発注が失敗 → failed で記録し、次の記録へ(自動では再送しない)
        except KabuApiError as e:
            reason = str(e)   # 記録に残す失敗理由
            # 分岐: 通信失敗(status=0) → 要求が届いて受け付けられた可能性が残るため、
            # 利用者に注文照会での確認を促す文を足す
            if e.status == 0:
                reason += "(発注が受け付けられた可能性あり。注文照会で確認してください)"
            store.mark(oid, st.FAILED, reason)
            result.failed += 1
            log.error("発注失敗 元注文=%s 理由=%s", oid, reason)
            continue
        # 発注成功 → sent と新しい注文 ID を記録する
        store.mark(oid, st.SENT, "", new_id)
        result.sent += 1
        result.new_order_ids.append(new_id)
        log.info("再発注 元注文=%s 新注文=%s 銘柄=%s", oid, new_id, rec["symbol"])
    return result
