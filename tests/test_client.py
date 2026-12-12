"""T-API: APIクライアント(模擬サーバーとの実際のHTTP通信)"""
import pytest

from kabu_reorder.client import KabuApiError, KabuClient

from .mock_kabu_server import make_order


def test_api_01_token_and_header(mock, client):
    assert client.authenticate() == "token-1"
    client.get_orders(product=1)
    method, path, query, headers = mock.requests[-1]
    assert (method, path) == ("GET", "/kabusapi/orders")
    assert query == {"product": "1", "details": "true"}
    assert headers["x-api-key"] == "token-1"


def test_api_02_wrong_password(mock):
    c = KabuClient(mock.base_url, "wrong", min_interval=0)
    with pytest.raises(KabuApiError) as e:
        c.authenticate()
    assert e.value.status == 401
    assert e.value.code == 4001007


def test_api_03_get_orders_returns_list(mock, client):
    mock.orders[1].append(make_order())
    orders = client.get_orders(product=1)
    assert [o["ID"] for o in orders] == ["20260105A01N00000001"]
    assert client.get_orders(product=2) == []


def test_api_04_send_order_returns_order_id(mock, client):
    order_id = client.send_order({"Symbol": "9433", "Qty": 100})
    assert order_id == "NEW00000000000000001"
    assert mock.sent == [{"Symbol": "9433", "Qty": 100}]


def test_api_05_reauth_once_on_401(mock, client):
    client.authenticate()
    mock.expire_token_once = True
    assert client.get_orders(product=1) == []
    assert mock.token_count == 2


def test_api_06_api_error_has_code_and_message(mock, client):
    mock.sendorder_error = (400, 4002001, "パラメータ不正")
    with pytest.raises(KabuApiError) as e:
        client.send_order({"Symbol": "9433"})
    assert (e.value.status, e.value.code, e.value.message) == (400, 4002001, "パラメータ不正")
    assert mock.sent == []


def test_api_07_connection_failure_is_status_0(mock):
    mock.stop()
    c = KabuClient(mock.base_url, "test", timeout=1, min_interval=0)
    with pytest.raises(KabuApiError) as e:
        c.authenticate()
    assert e.value.status == 0
    mock.start = lambda: None  # 後始末で二重停止しないようにする
    mock.stop = lambda: None


def test_api_08_throttle_waits_between_requests(mock):
    now = [100.0]
    slept = []

    def sleep(sec):
        slept.append(sec)
        now[0] += sec

    c = KabuClient(mock.base_url, "test", min_interval=0.25, sleep=sleep, clock=lambda: now[0])
    c.authenticate()
    c.get_orders(product=1)
    c.get_orders(product=2)
    assert slept == [pytest.approx(0.25), pytest.approx(0.25)]
