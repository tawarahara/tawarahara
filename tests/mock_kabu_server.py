"""kabuステーションAPIの模擬サーバー(テストおよび手元での動作確認用)。

単体起動:  python -m tests.mock_kabu_server --port 18081
  APIパスワードは "test"。期限切れの見本注文を1件返す。
"""

from __future__ import annotations

import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


def make_order(order_id="20260105A01N00000001", symbol="9433", side="2", price=4000.0,
               qty=100.0, cum_qty=0.0, expire_day=20260105, rec_types=(1, 4, 3),
               state=5, ord_type=1, exchange=1, account_type=4, cash_margin=None,
               margin_trade_type=None, deliv_type=2):
    """GET /orders の1件分を作る。rec_types は Details.RecType の並び。"""
    day = str(expire_day)
    order = {
        "ID": order_id, "State": state, "OrderState": state, "OrdType": ord_type,
        "RecvTime": f"{day[:4]}-{day[4:6]}-{day[6:]}T09:00:00+09:00",
        "Symbol": symbol, "SymbolName": "見本銘柄", "Exchange": exchange,
        "ExchangeName": "東証プ", "Price": price, "OrderQty": qty, "CumQty": cum_qty,
        "Side": side, "AccountType": account_type, "DelivType": deliv_type,
        "ExpireDay": expire_day,
        "Details": [
            {"SeqNum": i + 1, "ID": f"{order_id}-{i + 1}", "RecType": rt, "State": 2,
             "TransactTime": f"{day[:4]}-{day[4:6]}-{day[6:]}T15:30:00+09:00",
             "OrdType": ord_type, "Price": price, "Qty": qty}
            for i, rt in enumerate(rec_types)
        ],
    }
    if cash_margin is not None:
        order["CashMargin"] = cash_margin
    if margin_trade_type is not None:
        order["MarginTradeType"] = margin_trade_type
    return order


class MockKabu:
    """状態を持つ模擬サーバー。属性を書き換えて応答を制御する。"""

    def __init__(self, api_password="test", port=0):
        self.api_password = api_password
        self.orders = {1: [], 2: []}      # product -> 注文一覧
        self.sent = []                    # 受け付けた sendorder のボディ
        self.requests = []                # (method, path, query, headers)
        self.token_count = 0
        self.valid_token = None
        self.sendorder_error = None       # (status, code, message) を設定すると失敗させる
        self.expire_token_once = False    # 次の認証付き要求を1回だけ 401 にする
        mock = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _reply(self, status, body):
                raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _handle(self, method):
                url = urlparse(self.path)
                query = {k: v[0] for k, v in parse_qs(url.query).items()}
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else None
                mock.requests.append((method, url.path, query,
                                      {k.lower(): v for k, v in self.headers.items()}))

                if (method, url.path) == ("POST", "/kabusapi/token"):
                    if not body or body.get("APIPassword") != mock.api_password:
                        return self._reply(401, {"Code": 4001007, "Message": "ログイン認証エラー"})
                    mock.token_count += 1
                    mock.valid_token = f"token-{mock.token_count}"
                    return self._reply(200, {"ResultCode": 0, "Token": mock.valid_token})

                if mock.expire_token_once:
                    mock.expire_token_once = False
                    mock.valid_token = None
                if self.headers.get("X-API-KEY") != mock.valid_token or not mock.valid_token:
                    return self._reply(401, {"Code": 4001009, "Message": "APIキー不一致"})

                if (method, url.path) == ("GET", "/kabusapi/orders"):
                    product = int(query.get("product", 0))
                    if product == 0:
                        return self._reply(200, mock.orders[1] + mock.orders[2])
                    return self._reply(200, mock.orders.get(product, []))

                if (method, url.path) == ("POST", "/kabusapi/sendorder"):
                    if mock.sendorder_error:
                        status, code, message = mock.sendorder_error
                        return self._reply(status, {"Code": code, "Message": message})
                    mock.sent.append(body)
                    return self._reply(200, {"Result": 0,
                                             "OrderId": f"NEW{len(mock.sent):017d}"})

                return self._reply(404, {"Code": 4001001, "Message": "not found"})

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

        self._server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.port = self._server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}/kabusapi"
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        kwargs={"poll_interval": 0.02}, daemon=True)

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._server.shutdown()
        self._server.server_close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", type=int, default=18081)
    p.add_argument("--expire-day", type=int, default=20260105)
    args = p.parse_args()
    mock = MockKabu(port=args.port)
    mock.orders[1].append(make_order(expire_day=args.expire_day))
    print(f"模擬サーバー起動: {mock.base_url} (APIパスワード: test) Ctrl+C で終了")
    try:
        mock._server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
