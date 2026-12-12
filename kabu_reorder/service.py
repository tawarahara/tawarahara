"""検出(scan)と再発注(reorder)の処理本体。"""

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
    queued: int = 0      # 再発注待ちに登録
    skipped: int = 0     # 対象外として記録
    known: int = 0       # 記録済みのため無視


@dataclass
class ReorderResult:
    business_day: bool = True
    sent: int = 0        # 再発注済み
    would_send: int = 0  # ドライランで送信対象だった件数
    failed: int = 0      # 発注失敗
    waiting: int = 0     # 翌日未到来のため待機
    stale: int = 0       # 古すぎるため対象外
    deferred: int = 0    # 上限超過で次回へ持ち越し
    new_order_ids: list[str] = field(default_factory=list)


def scan(client: KabuClient, store: st.Store, cfg: Config, today: date) -> ScanResult:
    """期限切れ注文を検出して記録する。"""
    result = ScanResult()
    for product in (PRODUCT_CASH, PRODUCT_MARGIN):
        for order in client.get_orders(product=product, details=True):
            if not is_expired(order, cfg.expire_rec_types):
                continue
            order_id = str(order.get("ID") or "")
            if not order_id:
                continue
            if store.has(order_id):
                result.known += 1
                continue
            symbol = str(order.get("Symbol") or "")
            exp = expire_date(order, cfg.expire_rec_types, today)
            generation = store.generation_for(order_id)
            try:
                if generation > cfg.max_generations:
                    raise NotReorderable(
                        f"再発注回数の上限({cfg.max_generations}回)に達しました")
                payload = build_payload(order, product, cfg)
            except NotReorderable as e:
                store.add(order_id, product, symbol, exp, generation, None,
                          st.SKIPPED, str(e))
                result.skipped += 1
                log.warning("対象外 注文=%s 銘柄=%s 理由=%s", order_id, symbol, e)
                continue
            store.add(order_id, product, symbol, exp, generation, payload, st.PENDING)
            result.queued += 1
            log.info("検出 注文=%s 銘柄=%s 期限=%s 数量=%s 価格=%s",
                     order_id, symbol, exp, payload["Qty"], payload["Price"])
    return result


def reorder(client: KabuClient, store: st.Store, cfg: Config, today: date,
            execute: bool, holidays: frozenset[date] = frozenset()) -> ReorderResult:
    """有効期限の翌日以降になった記録を再発注する。execute=False は送信しない。"""
    result = ReorderResult()
    if not is_business_day(today, holidays):
        result.business_day = False
        log.info("%s は取引所休業日のため再発注しません", today)
        return result

    for rec in store.pending():
        oid = rec["orig_order_id"]
        age = (today - rec["expire_day"]).days
        if age <= 0:
            result.waiting += 1
            continue
        if age > cfg.max_age_days:
            if execute:
                store.mark(oid, st.SKIPPED, f"期限切れから{age}日経過のため対象外")
            result.stale += 1
            log.warning("対象外 注文=%s 期限切れから%d日経過", oid, age)
            continue
        if result.sent + result.would_send + result.failed >= cfg.max_orders_per_run:
            result.deferred += 1
            continue

        payload = dict(rec["payload"])
        if not execute:
            result.would_send += 1
            log.info("[ドライラン] 再発注予定 元注文=%s %s", oid, payload)
            continue

        if cfg.order_password:
            payload["Password"] = cfg.order_password
        # 送信前に状態を確定させる。異常終了しても自動再送されない。
        store.mark(oid, st.SENDING, "送信開始")
        try:
            new_id = client.send_order(payload)
        except KabuApiError as e:
            reason = str(e)
            if e.status == 0:
                reason += "(発注が受け付けられた可能性あり。注文照会で確認してください)"
            store.mark(oid, st.FAILED, reason)
            result.failed += 1
            log.error("発注失敗 元注文=%s 理由=%s", oid, reason)
            continue
        store.mark(oid, st.SENT, "", new_id)
        result.sent += 1
        result.new_order_ids.append(new_id)
        log.info("再発注 元注文=%s 新注文=%s 銘柄=%s", oid, new_id, rec["symbol"])
    return result
