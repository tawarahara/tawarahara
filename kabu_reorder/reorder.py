"""期限切れ注文の判定と、再発注リクエストの組み立て(副作用なし)。

入力: GET /orders が返す注文 1 件(辞書)、商品区分、設定
出力: 期限切れかどうかの真偽、および POST /sendorder に送るボディ(辞書)
異常: 自動再発注できない注文は NotReorderable を送出する(理由が str() で得られる)

GET /orders の応答には FundType・FrontOrderType・逆指値条件・返済建玉指定が
含まれないため、復元できる範囲(ザラバの指値/成行)だけを対象にし、
それ以外は NotReorderable で理由を返す。

このファイルは通信もファイル書き込みも行わない。同じ入力には常に同じ結果を返す。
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

# 商品区分(GET /orders の product。どちらの問い合わせで得た注文かを表す)
PRODUCT_CASH = 1            # 現物
PRODUCT_MARGIN = 2          # 信用


class NotReorderable(Exception):
    """自動再発注の対象外。str() が理由。"""


def _num(value: Any) -> float:
    """入力: 数値・文字列・None など。出力: 小数。None や変換できない値は 0.0。"""
    try:
        return float(value or 0)
    # 分岐: 数値に変換できない → 0.0 として扱う
    except (TypeError, ValueError):
        return 0.0


def _compact(value: float) -> int | float:
    """入力: 小数。出力: 小数部が 0 なら整数(100.0 → 100)、あればそのまま(1234.5)。"""
    return int(value) if float(value).is_integer() else value


def remaining_qty(order: dict) -> float:
    """入力: 注文。出力: 未約定の残数量 = 注文数量(OrderQty) − 約定数量(CumQty)。"""
    return _num(order.get("OrderQty")) - _num(order.get("CumQty"))


def _details(order: dict) -> list[dict]:
    """入力: 注文。出力: 明細(Details)のうち辞書のものだけ。無ければ空リスト。"""
    return [d for d in (order.get("Details") or []) if isinstance(d, dict)]


def is_expired(order: dict, rec_types: frozenset[int] = frozenset({REC_EXPIRED})) -> bool:
    """期限切れで、再発注の候補になる注文かを判定する。

    入力: order     = 注文
          rec_types = 期限切れとみなす Details.RecType の集合
    出力: 次の 3 条件をすべて満たせば True
          1. 状態が「終了」  2. 明細に期限切れがある  3. 未約定数量が残っている
    """
    # state: 注文の状態。State が無い応答に備えて OrderState も見る
    state = order.get("State", order.get("OrderState"))
    # 分岐: 終了していない(まだ有効な注文など) → 対象外
    if state != STATE_FINISHED:
        return False
    # 分岐: 明細に期限切れが 1 件も無い(取消・全約定などで終了) → 対象外
    if not any(d.get("RecType") in rec_types for d in _details(order)):
        return False
    # 残数量が 1 以上あれば True。全数量が約定済みなら False
    return remaining_qty(order) > 0


def was_sent_to_exchange(order: dict) -> bool:
    """取引所へ発注済みかを判定する。

    入力: 注文。出力: 明細に「発注」があり、それがエラーでなければ True。
    発動前の逆指値など、待機のまま終わった注文を除外するために使う。
    """
    return any(
        d.get("RecType") == REC_ORDERED and d.get("State") != DETAIL_STATE_ERROR
        for d in _details(order)
    )


def expire_date(order: dict, rec_types: frozenset[int], fallback: date) -> date:
    """元注文の有効期限日を求める。

    入力: order     = 注文
          rec_types = 期限切れとみなす Details.RecType の集合
          fallback  = どこからも日付が取れないときに使う日付(実行時の基準日)
    出力: 有効期限日。次の順で最初に取れたものを返す
          1. 注文の ExpireDay  2. 期限切れ明細の日時(TransactTime)  3. fallback
    """
    try:
        return parse_yyyymmdd(int(order.get("ExpireDay") or 0))
    # 分岐: ExpireDay が無い、または日付として読めない → 明細から探す
    except (TypeError, ValueError):
        pass
    # 繰り返し: 明細を先頭から調べる。終了条件 = 日付が取れた時点、または全件調べ終える
    for d in _details(order):
        # 分岐: 期限切れの明細で、日時が入っている → その日付部分(先頭 10 文字)を使う
        if d.get("RecType") in rec_types and d.get("TransactTime"):
            try:
                return date.fromisoformat(str(d["TransactTime"])[:10])
            # 分岐: 日時の形式が想定と違う → 次の明細を調べる
            except ValueError:
                continue
    return fallback


def build_payload(order: dict, product: int, cfg: Config) -> dict:
    """期限切れ注文から POST /sendorder のボディを作る。

    入力: order   = 期限切れの注文
          product = 商品区分(PRODUCT_CASH=現物、PRODUCT_MARGIN=信用)
          cfg     = 設定
    出力: 発注内容の辞書。Password(注文パスワード)は含めない。
          記録に残す値のため、パスワードは送信の直前に service.py で付ける
    例外: NotReorderable(下の各分岐のどれかに当たった場合。メッセージが理由)
    """
    # symbol: 銘柄コード
    symbol = str(order.get("Symbol") or "")
    # 分岐: 銘柄コードが無い → 対象外
    if not symbol:
        raise NotReorderable("銘柄コードがありません")

    # exchange: 市場コード
    exchange = order.get("Exchange")
    # 分岐: 株式の市場でない(先物・オプションなど) → 対象外
    if exchange not in STOCK_EXCHANGES:
        raise NotReorderable(f"対象外の市場です(Exchange={exchange})")

    # side: 売買区分("1"=売、"2"=買)
    side = str(order.get("Side") or "")
    # 分岐: 売でも買でもない → 対象外
    if side not in {"1", "2"}:
        raise NotReorderable(f"売買区分が不明です(Side={side!r})")

    # qty: 再発注する数量 = 未約定の残数量
    qty = remaining_qty(order)
    # 分岐: 残数量が無い → 対象外
    if qty <= 0:
        raise NotReorderable("未約定数量がありません")

    # 分岐: 取引所へ発注された記録が無い → 対象外。
    # 発動前の逆指値を通常の指値として発注してしまう事故を防ぐ
    if not was_sent_to_exchange(order):
        raise NotReorderable("取引所へ未発注の注文です(逆指値の発動前などの可能性)")

    # 分岐: 執行条件がザラバ以外(寄付・引け・不成・IOC など) → 対象外。
    # 応答から前場・後場の別などを復元できないため
    if order.get("OrdType") != ORD_TYPE_ZARABA:
        raise NotReorderable(f"執行条件がザラバ以外です(OrdType={order.get('OrdType')})")

    # price: 注文価格。0 は成行を表す
    price = _num(order.get("Price"))
    # 分岐: 価格が負 → 対象外
    if price < 0:
        raise NotReorderable(f"価格が不正です(Price={price})")
    # 分岐: 価格が 0(成行)
    if price == 0:
        # 分岐: 成行の再発注が設定で許可されていない → 対象外
        if not cfg.allow_market:
            raise NotReorderable("成行注文は設定で再発注対象外です(KABU_ALLOW_MARKET=0)")
        front_order_type = FRONT_MARKET   # 執行条件 = 成行
    # 分岐: 価格が正(指値)
    else:
        front_order_type = FRONT_LIMIT    # 執行条件 = 指値

    # account_type: 口座種別(2=一般、4=特定、12=法人)
    account_type = order.get("AccountType")
    # 分岐: 上の 3 種類以外 → 対象外
    if account_type not in {2, 4, 12}:
        raise NotReorderable(f"口座種別が不明です(AccountType={account_type})")

    # payload: 現物・信用に共通する発注内容。元注文の値をそのまま引き継ぐ
    payload: dict[str, Any] = {
        "Symbol": symbol,                     # 銘柄コード
        "Exchange": exchange,                 # 市場コード
        "SecurityType": 1,                    # 商品種別(1=株式)
        "Side": side,                         # 売買区分
        "AccountType": account_type,          # 口座種別
        "Qty": _compact(qty),                 # 数量(残数量)
        "FrontOrderType": front_order_type,   # 執行条件
        "Price": _compact(price),             # 価格(成行は 0)
        "ExpireDay": cfg.new_expire_day,      # 有効期限(0=当日)
    }

    # 分岐: 現物
    if product == PRODUCT_CASH:
        payload["CashMargin"] = 1   # 信用区分(1=現物)
        # 分岐: 現物買 → 受渡区分は元注文の値(無ければ 2=お預り金)、資産区分は設定値
        if side == "2":
            payload["DelivType"] = order.get("DelivType") or 2
            payload["FundType"] = cfg.cash_buy_fund_type
        # 分岐: 現物売 → 受渡区分 0(指定なし)、資産区分は空白 2 文字
        else:
            payload["DelivType"] = 0
            payload["FundType"] = "  "
    # 分岐: 信用
    elif product == PRODUCT_MARGIN:
        # cash_margin: 信用区分(2=新規、3=返済)
        cash_margin = order.get("CashMargin")
        # 分岐: 新規でも返済でもない → 対象外
        if cash_margin not in {2, 3}:
            raise NotReorderable(f"信用の新規/返済が不明です(CashMargin={cash_margin})")
        # trade_type: 信用取引区分(1=制度信用、2=一般信用長期、3=一般信用デイトレ)
        trade_type = order.get("MarginTradeType")
        # 分岐: 上の 3 種類以外 → 対象外
        if trade_type not in {1, 2, 3}:
            raise NotReorderable(f"信用取引区分が不明です(MarginTradeType={trade_type})")
        payload["CashMargin"] = cash_margin
        payload["MarginTradeType"] = trade_type
        payload["FundType"] = "11"   # 資産区分(11=信用取引)
        # 分岐: 信用新規 → 受渡区分 0(指定なし)
        if cash_margin == 2:
            payload["DelivType"] = 0
        # 分岐: 信用返済 → 受渡区分は元注文の値(無ければ 2)、決済順序は設定値。
        # 返済する建玉の個別指定は応答から復元できないため、決済順序で代替する
        else:
            payload["DelivType"] = order.get("DelivType") or 2
            payload["ClosePositionOrder"] = cfg.close_position_order
    # 分岐: 現物でも信用でもない → 対象外
    else:
        raise NotReorderable(f"対象外の商品です(product={product})")

    return payload
