"""期限切れ注文の判定と、再発注リクエストの組み立て(副作用なし)。

GET /orders の応答には FundType・FrontOrderType・逆指値条件・返済建玉指定が
含まれないため、復元できる範囲(ザラバの指値/成行)だけを対象にし、
それ以外は NotReorderable で理由を返す。
"""

from __future__ import annotations

from datetime import date
from typing import Any

from .calendar_jp import parse_yyyymmdd
from .config import Config

# GET /orders の値
STATE_FINISHED = 5          # 終了(発注エラー・取消済・全約定・失効・期限切れ)
REC_ORDERED = 4             # Details.RecType: 発注
REC_EXPIRED = 3             # Details.RecType: 期限切れ
DETAIL_STATE_ERROR = 3      # Details.State: エラー
ORD_TYPE_ZARABA = 1         # OrdType: ザラバ

# POST /sendorder の値
STOCK_EXCHANGES = {1, 3, 5, 6, 9, 27}   # 東証, 名証, 福証, 札証, SOR, 東証+
FRONT_MARKET = 10           # 成行
FRONT_LIMIT = 20            # 指値

PRODUCT_CASH = 1
PRODUCT_MARGIN = 2


class NotReorderable(Exception):
    """自動再発注の対象外。str() が理由。"""


def _num(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _compact(value: float) -> int | float:
    return int(value) if float(value).is_integer() else value


def remaining_qty(order: dict) -> float:
    return _num(order.get("OrderQty")) - _num(order.get("CumQty"))


def _details(order: dict) -> list[dict]:
    return [d for d in (order.get("Details") or []) if isinstance(d, dict)]


def is_expired(order: dict, rec_types: frozenset[int] = frozenset({REC_EXPIRED})) -> bool:
    """終了済みで、明細に期限切れがあり、未約定数量が残っている注文か。"""
    state = order.get("State", order.get("OrderState"))
    if state != STATE_FINISHED:
        return False
    if not any(d.get("RecType") in rec_types for d in _details(order)):
        return False
    return remaining_qty(order) > 0


def was_sent_to_exchange(order: dict) -> bool:
    """取引所へ発注済みか。発動前の逆指値など待機のまま終わった注文を除外する。"""
    return any(
        d.get("RecType") == REC_ORDERED and d.get("State") != DETAIL_STATE_ERROR
        for d in _details(order)
    )


def expire_date(order: dict, rec_types: frozenset[int], fallback: date) -> date:
    """元注文の有効期限日。ExpireDay が無ければ期限切れ明細の日時を使う。"""
    try:
        return parse_yyyymmdd(int(order.get("ExpireDay") or 0))
    except (TypeError, ValueError):
        pass
    for d in _details(order):
        if d.get("RecType") in rec_types and d.get("TransactTime"):
            try:
                return date.fromisoformat(str(d["TransactTime"])[:10])
            except ValueError:
                continue
    return fallback


def build_payload(order: dict, product: int, cfg: Config) -> dict:
    """期限切れ注文から POST /sendorder のボディを作る。Password は含めない。"""
    symbol = str(order.get("Symbol") or "")
    if not symbol:
        raise NotReorderable("銘柄コードがありません")

    exchange = order.get("Exchange")
    if exchange not in STOCK_EXCHANGES:
        raise NotReorderable(f"対象外の市場です(Exchange={exchange})")

    side = str(order.get("Side") or "")
    if side not in {"1", "2"}:
        raise NotReorderable(f"売買区分が不明です(Side={side!r})")

    qty = remaining_qty(order)
    if qty <= 0:
        raise NotReorderable("未約定数量がありません")

    if not was_sent_to_exchange(order):
        raise NotReorderable("取引所へ未発注の注文です(逆指値の発動前などの可能性)")

    if order.get("OrdType") != ORD_TYPE_ZARABA:
        raise NotReorderable(f"執行条件がザラバ以外です(OrdType={order.get('OrdType')})")

    price = _num(order.get("Price"))
    if price < 0:
        raise NotReorderable(f"価格が不正です(Price={price})")
    if price == 0:
        if not cfg.allow_market:
            raise NotReorderable("成行注文は設定で再発注対象外です(KABU_ALLOW_MARKET=0)")
        front_order_type = FRONT_MARKET
    else:
        front_order_type = FRONT_LIMIT

    account_type = order.get("AccountType")
    if account_type not in {2, 4, 12}:
        raise NotReorderable(f"口座種別が不明です(AccountType={account_type})")

    payload: dict[str, Any] = {
        "Symbol": symbol,
        "Exchange": exchange,
        "SecurityType": 1,
        "Side": side,
        "AccountType": account_type,
        "Qty": _compact(qty),
        "FrontOrderType": front_order_type,
        "Price": _compact(price),
        "ExpireDay": cfg.new_expire_day,
    }

    if product == PRODUCT_CASH:
        payload["CashMargin"] = 1
        if side == "2":   # 現物買
            payload["DelivType"] = order.get("DelivType") or 2
            payload["FundType"] = cfg.cash_buy_fund_type
        else:             # 現物売
            payload["DelivType"] = 0
            payload["FundType"] = "  "
    elif product == PRODUCT_MARGIN:
        cash_margin = order.get("CashMargin")
        if cash_margin not in {2, 3}:
            raise NotReorderable(f"信用の新規/返済が不明です(CashMargin={cash_margin})")
        trade_type = order.get("MarginTradeType")
        if trade_type not in {1, 2, 3}:
            raise NotReorderable(f"信用取引区分が不明です(MarginTradeType={trade_type})")
        payload["CashMargin"] = cash_margin
        payload["MarginTradeType"] = trade_type
        payload["FundType"] = "11"
        if cash_margin == 2:   # 新規
            payload["DelivType"] = 0
        else:                  # 返済
            payload["DelivType"] = order.get("DelivType") or 2
            payload["ClosePositionOrder"] = cfg.close_position_order
    else:
        raise NotReorderable(f"対象外の商品です(product={product})")

    return payload
