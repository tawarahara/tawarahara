"""T-SVC: 検出と再発注の処理(模擬サーバー使用)"""
from dataclasses import replace
from datetime import date

from kabu_reorder import service
from kabu_reorder import store as st

from .mock_kabu_server import make_order

D5, D6 = date(2026, 1, 5), date(2026, 1, 6)   # 月曜, 火曜


def test_svc_01_scan_queues_expired_and_skips_others(mock, client, store, cfg):
    mock.orders[1] += [
        make_order("EXP1"),
        make_order("CANCELLED", rec_types=(1, 4, 6)),
        make_order("STOP", ord_type=2),
    ]
    mock.orders[2].append(make_order("MARGIN1", cash_margin=2, margin_trade_type=1))
    r = service.scan(client, store, cfg, D5)
    assert (r.queued, r.skipped, r.known) == (2, 1, 0)
    assert store.get("EXP1")["status"] == st.PENDING
    assert store.get("MARGIN1")["payload"]["CashMargin"] == 2
    assert store.get("STOP")["status"] == st.SKIPPED
    assert store.get("CANCELLED") is None


def test_svc_02_scan_is_idempotent(mock, client, store, cfg):
    mock.orders[1].append(make_order("EXP1"))
    service.scan(client, store, cfg, D5)
    r = service.scan(client, store, cfg, D5)
    assert (r.queued, r.known) == (0, 1)
    assert len(store.all()) == 1


def test_svc_03_waits_until_next_day(mock, client, store, cfg):
    mock.orders[1].append(make_order("EXP1", expire_day=20260105))
    service.scan(client, store, cfg, D5)
    r = service.reorder(client, store, cfg, D5, execute=True)
    assert (r.sent, r.waiting) == (0, 1)
    assert mock.sent == []


def test_svc_04_dry_run_sends_nothing(mock, client, store, cfg):
    mock.orders[1].append(make_order("EXP1"))
    service.scan(client, store, cfg, D5)
    r = service.reorder(client, store, cfg, D6, execute=False)
    assert (r.sent, r.would_send) == (0, 1)
    assert mock.sent == []
    assert store.get("EXP1")["status"] == st.PENDING


def test_svc_05_execute_sends_once(mock, client, store, cfg):
    mock.orders[1].append(make_order("EXP1", qty=300.0, cum_qty=100.0))
    service.scan(client, store, cfg, D5)
    r = service.reorder(client, store, cfg, D6, execute=True)
    assert r.sent == 1 and r.new_order_ids == ["NEW00000000000000001"]
    assert mock.sent[0]["Qty"] == 200 and mock.sent[0]["Price"] == 4000
    rec = store.get("EXP1")
    assert (rec["status"], rec["new_order_id"]) == (st.SENT, "NEW00000000000000001")
    # 再実行しても二重発注しない
    service.scan(client, store, cfg, D6)
    r2 = service.reorder(client, store, cfg, D6, execute=True)
    assert r2.sent == 0 and len(mock.sent) == 1


def test_svc_06_api_failure_is_recorded_and_not_retried(mock, client, store, cfg):
    mock.orders[1].append(make_order("EXP1"))
    service.scan(client, store, cfg, D5)
    mock.sendorder_error = (400, 4002001, "パラメータ不正")
    r = service.reorder(client, store, cfg, D6, execute=True)
    assert r.failed == 1
    rec = store.get("EXP1")
    assert rec["status"] == st.FAILED and "4002001" in rec["reason"]
    mock.sendorder_error = None
    assert service.reorder(client, store, cfg, D6, execute=True).sent == 0


def test_svc_07_holiday_does_not_send(mock, client, store, cfg):
    mock.orders[1].append(make_order("EXP1"))
    service.scan(client, store, cfg, D5)
    sat = date(2026, 1, 10)
    assert service.reorder(client, store, cfg, sat, execute=True).business_day is False
    r = service.reorder(client, store, cfg, D6, execute=True, holidays=frozenset({D6}))
    assert r.business_day is False
    assert mock.sent == []


def test_svc_08_stale_order_is_skipped(mock, client, store, cfg):
    mock.orders[1].append(make_order("OLD", expire_day=20260105))
    service.scan(client, store, cfg, D5)
    r = service.reorder(client, store, cfg, date(2026, 1, 20), execute=True)
    assert (r.stale, r.sent) == (1, 0)
    assert store.get("OLD")["status"] == st.SKIPPED


def test_svc_09_max_orders_per_run(mock, client, store, cfg):
    cfg = replace(cfg, max_orders_per_run=2)
    mock.orders[1] += [make_order(f"EXP{i}") for i in range(3)]
    service.scan(client, store, cfg, D5)
    r = service.reorder(client, store, cfg, D6, execute=True)
    assert (r.sent, r.deferred) == (2, 1)
    assert len(store.pending()) == 1


def test_svc_10_generation_limit(mock, client, store, cfg):
    cfg = replace(cfg, max_generations=1)
    mock.orders[1].append(make_order("EXP1", expire_day=20260105))
    service.scan(client, store, cfg, D5)
    new_id = service.reorder(client, store, cfg, D6, execute=True).new_order_ids[0]
    # 再発注した注文がまた期限切れになった
    mock.orders[1] = [make_order(new_id, expire_day=20260106)]
    r = service.scan(client, store, cfg, D6)
    assert (r.queued, r.skipped) == (0, 1)
    assert "上限" in store.get(new_id)["reason"]


def test_svc_11_order_password_sent_but_not_stored(mock, client, store, cfg):
    cfg = replace(cfg, order_password="secret")
    mock.orders[1].append(make_order("EXP1"))
    service.scan(client, store, cfg, D5)
    service.reorder(client, store, cfg, D6, execute=True)
    assert mock.sent[0]["Password"] == "secret"
    assert "Password" not in store.get("EXP1")["payload"]


def test_svc_12_connection_loss_marks_failed_with_warning(mock, client, store, cfg):
    mock.orders[1].append(make_order("EXP1"))
    service.scan(client, store, cfg, D5)
    client.base_url = "http://127.0.0.1:9/kabusapi"   # 接続できない宛先
    r = service.reorder(client, store, cfg, D6, execute=True)
    assert r.failed == 1
    rec = store.get("EXP1")
    assert rec["status"] == st.FAILED and "注文照会" in rec["reason"]
