"""T-DET: 期限切れ判定 / T-PAY: 再発注リクエストの組み立て"""
from dataclasses import replace
from datetime import date

import pytest

from kabu_reorder.reorder import (NotReorderable, build_payload, expire_date, is_expired,
                                  remaining_qty)

from .mock_kabu_server import make_order

# ---- T-DET ------------------------------------------------------------


def test_det_01_expired_order_is_detected():
    assert is_expired(make_order()) is True


@pytest.mark.parametrize("kwargs", [
    {"rec_types": (1, 4, 6)},              # 取消
    {"rec_types": (1, 4, 8), "cum_qty": 100.0},  # 全約定
    {"rec_types": (1, 4)},                 # 期限切れ明細なし
    {"state": 3},                          # 処理済(まだ有効)
    {"cum_qty": 100.0},                    # 残数量なし
])
def test_det_02_non_expired_orders_are_ignored(kwargs):
    assert is_expired(make_order(**kwargs)) is False


def test_det_03_lapsed_only_when_configured():
    order = make_order(rec_types=(1, 4, 7))   # 失効
    assert is_expired(order) is False
    assert is_expired(order, frozenset({3, 7})) is True


def test_det_04_partial_fill_remaining_qty():
    order = make_order(qty=300.0, cum_qty=100.0)
    assert is_expired(order) is True
    assert remaining_qty(order) == 200.0


def test_det_05_expire_date_and_fallbacks():
    rec = frozenset({3})
    assert expire_date(make_order(expire_day=20260105), rec, date(2026, 2, 1)) == date(2026, 1, 5)
    order = make_order(expire_day=20260105)
    del order["ExpireDay"]
    assert expire_date(order, rec, date(2026, 2, 1)) == date(2026, 1, 5)   # 明細の日時
    order["Details"] = []
    assert expire_date(order, rec, date(2026, 2, 1)) == date(2026, 2, 1)   # 基準日

# ---- T-PAY ------------------------------------------------------------


def test_pay_01_cash_buy_limit(cfg):
    assert build_payload(make_order(), 1, cfg) == {
        "Symbol": "9433", "Exchange": 1, "SecurityType": 1, "Side": "2",
        "CashMargin": 1, "DelivType": 2, "FundType": "AA", "AccountType": 4,
        "Qty": 100, "FrontOrderType": 20, "Price": 4000, "ExpireDay": 0,
    }


def test_pay_02_cash_sell(cfg):
    p = build_payload(make_order(side="1", deliv_type=0), 1, cfg)
    assert (p["Side"], p["CashMargin"], p["DelivType"], p["FundType"]) == ("1", 1, 0, "  ")


def test_pay_03_margin_new(cfg):
    p = build_payload(make_order(cash_margin=2, margin_trade_type=1, deliv_type=0), 2, cfg)
    assert (p["CashMargin"], p["MarginTradeType"], p["DelivType"], p["FundType"]) == (2, 1, 0, "11")
    assert "ClosePositionOrder" not in p


def test_pay_04_margin_close(cfg):
    cfg = replace(cfg, close_position_order=1)
    p = build_payload(make_order(side="1", cash_margin=3, margin_trade_type=1), 2, cfg)
    assert (p["CashMargin"], p["DelivType"], p["ClosePositionOrder"]) == (3, 2, 1)


def test_pay_05_partial_fill_uses_remaining_and_keeps_decimal_price(cfg):
    p = build_payload(make_order(qty=300.0, cum_qty=100.0, price=1234.5), 1, cfg)
    assert p["Qty"] == 200
    assert p["Price"] == 1234.5


def test_pay_06_market_order_requires_opt_in(cfg):
    order = make_order(price=0.0)
    with pytest.raises(NotReorderable, match="成行"):
        build_payload(order, 1, cfg)
    p = build_payload(order, 1, replace(cfg, allow_market=True))
    assert (p["FrontOrderType"], p["Price"]) == (10, 0)


@pytest.mark.parametrize("kwargs,product,reason", [
    ({"ord_type": 2}, 1, "ザラバ以外"),
    ({"rec_types": (1, 3)}, 1, "未発注"),            # 発動前の逆指値など
    ({"exchange": 23}, 1, "市場"),                   # 先物・OP
    ({"side": "9"}, 1, "売買区分"),
    ({"account_type": 99}, 1, "口座種別"),
    ({"cum_qty": 100.0}, 1, "未約定数量"),
    ({}, 2, "新規/返済"),                            # 信用なのに CashMargin なし
    ({"cash_margin": 2}, 2, "信用取引区分"),
    ({}, 3, "商品"),
])
def test_pay_07_not_reorderable_cases(cfg, kwargs, product, reason):
    with pytest.raises(NotReorderable, match=reason):
        build_payload(make_order(**kwargs), product, cfg)


def test_pay_08_new_expire_day_and_fund_type_from_config(cfg):
    cfg = replace(cfg, new_expire_day=20260110, cash_buy_fund_type="02")
    p = build_payload(make_order(), 1, cfg)
    assert (p["ExpireDay"], p["FundType"]) == (20260110, "02")


def test_pay_09_payload_never_contains_password(cfg):
    cfg = replace(cfg, order_password="secret")
    assert "Password" not in build_payload(make_order(), 1, cfg)
