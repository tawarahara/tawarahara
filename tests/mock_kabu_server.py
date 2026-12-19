"""kabuステーションAPIの模擬サーバー(テストおよび手元での動作確認用)。

単体起動:  python -m tests.mock_kabu_server --port 18081
  APIパスワードは "test"。期限切れの見本注文を1件返す。

入力: HTTP 要求(POST /kabusapi/token、GET /kabusapi/orders、POST /kabusapi/sendorder)
出力: 実物と同じ形の JSON 応答。受け取った要求の内容は MockKabu の属性に記録する
実際の取引所や証券口座には一切接続しない。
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
    """GET /orders の1件分を作る。

    入力(既定値は「期限切れになった現物買いの指値注文」を表す):
      order_id   = 注文 ID            symbol  = 銘柄コード
      side       = 売買区分("1"=売、"2"=買)
      price      = 価格(0 は成行)     qty     = 注文数量      cum_qty = 約定数量
      expire_day = 有効期限(yyyyMMdd)
      rec_types  = 明細(Details)の RecType を古い順に並べたもの
                   (1=受付、3=期限切れ、4=発注、6=取消、7=失効、8=約定)
      state      = 注文の状態(5=終了)   ord_type = 執行条件(1=ザラバ)
      exchange   = 市場コード(1=東証)   account_type = 口座種別(4=特定)
      cash_margin       = 信用区分(2=新規、3=返済)。None なら項目自体を付けない
      margin_trade_type = 信用取引区分。None なら項目自体を付けない
      deliv_type = 受渡区分
    出力: 注文 1 件を表す辞書
    """
    day = str(expire_day)   # 日時の文字列を作るための yyyyMMdd
    order = {
        "ID": order_id, "State": state, "OrderState": state, "OrdType": ord_type,
        "RecvTime": f"{day[:4]}-{day[4:6]}-{day[6:]}T09:00:00+09:00",
        "Symbol": symbol, "SymbolName": "見本銘柄", "Exchange": exchange,
        "ExchangeName": "東証プ", "Price": price, "OrderQty": qty, "CumQty": cum_qty,
        "Side": side, "AccountType": account_type, "DelivType": deliv_type,
        "ExpireDay": expire_day,
        # 明細: rec_types の要素 1 つにつき 1 件。State=2 は処理済
        "Details": [
            {"SeqNum": i + 1, "ID": f"{order_id}-{i + 1}", "RecType": rt, "State": 2,
             "TransactTime": f"{day[:4]}-{day[4:6]}-{day[6:]}T15:30:00+09:00",
             "OrdType": ord_type, "Price": price, "Qty": qty}
            for i, rt in enumerate(rec_types)
        ],
    }
    # 分岐: 信用の項目は指定されたときだけ付ける(現物の注文には無い)
    if cash_margin is not None:
        order["CashMargin"] = cash_margin
    if margin_trade_type is not None:
        order["MarginTradeType"] = margin_trade_type
    return order


class MockKabu:
    """状態を持つ模擬サーバー。属性を書き換えて応答を制御する。"""

    def __init__(self, api_password="test", port=0):
        """入力: api_password = 正しいとみなす APIパスワード
              port         = 待ち受けるポート番号。0 なら空いている番号を自動で選ぶ
        """
        self.api_password = api_password
        self.orders = {1: [], 2: []}      # product -> 注文一覧
        self.sent = []                    # 受け付けた sendorder のボディ
        self.requests = []                # (method, path, query, headers)
        self.token_count = 0              # トークンを発行した回数
        self.valid_token = None           # 現在有効なトークン。None は有効なものなし
        self.sendorder_error = None       # (status, code, message) を設定すると失敗させる
        self.expire_token_once = False    # 次の認証付き要求を1回だけ 401 にする
        mock = self   # 下の Handler クラスの中から、この模擬サーバーを参照するための変数

        class Handler(BaseHTTPRequestHandler):
            """HTTP 要求 1 件を処理する。"""

            def log_message(self, *a):
                """アクセスログを出さない(テスト出力を汚さないため)。"""
                pass

            def _reply(self, status, body):
                """入力: status = HTTP ステータス、body = 応答にする辞書・リスト。JSON で返す。"""
                raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _handle(self, method):
                """入力: method = "GET" または "POST"。要求の宛先に応じて応答を返す。

                終了条件: どれか 1 つの分岐で応答を返した時点で終了する。
                """
                url = urlparse(self.path)
                query = {k: v[0] for k, v in parse_qs(url.query).items()}   # 問い合わせ文字列
                length = int(self.headers.get("Content-Length") or 0)       # 本文の長さ
                body = json.loads(self.rfile.read(length)) if length else None   # 本文の JSON
                # 受け取った要求を記録する。ヘッダー名は小文字にそろえる
                mock.requests.append((method, url.path, query,
                                      {k.lower(): v for k, v in self.headers.items()}))

                # 分岐: トークン発行
                if (method, url.path) == ("POST", "/kabusapi/token"):
                    # 分岐: パスワードが違う → 401
                    if not body or body.get("APIPassword") != mock.api_password:
                        return self._reply(401, {"Code": 4001007, "Message": "ログイン認証エラー"})
                    # 新しいトークンを発行する。以前のトークンは無効になる
                    mock.token_count += 1
                    mock.valid_token = f"token-{mock.token_count}"
                    return self._reply(200, {"ResultCode": 0, "Token": mock.valid_token})

                # 分岐: トークン失効の再現を指示されている → 1 回だけトークンを無効にする
                if mock.expire_token_once:
                    mock.expire_token_once = False
                    mock.valid_token = None
                # 分岐: トークンが一致しない、または有効なトークンが無い → 401
                if self.headers.get("X-API-KEY") != mock.valid_token or not mock.valid_token:
                    return self._reply(401, {"Code": 4001009, "Message": "APIキー不一致"})

                # 分岐: 注文一覧
                if (method, url.path) == ("GET", "/kabusapi/orders"):
                    product = int(query.get("product", 0))   # 商品区分。省略時は 0(すべて)
                    # 分岐: 0 → 現物と信用を合わせて返す / それ以外 → その商品だけ返す
                    if product == 0:
                        return self._reply(200, mock.orders[1] + mock.orders[2])
                    return self._reply(200, mock.orders.get(product, []))

                # 分岐: 発注
                if (method, url.path) == ("POST", "/kabusapi/sendorder"):
                    # 分岐: 失敗の再現を指示されている → 指定のエラーを返し、受け付けない
                    if mock.sendorder_error:
                        status, code, message = mock.sendorder_error
                        return self._reply(status, {"Code": code, "Message": message})
                    # 受け付けた内容を記録し、連番の注文 ID を返す
                    mock.sent.append(body)
                    return self._reply(200, {"Result": 0,
                                             "OrderId": f"NEW{len(mock.sent):017d}"})

                # どの宛先にも当たらない → 404
                return self._reply(404, {"Code": 4001001, "Message": "not found"})

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

        self._server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.port = self._server.server_address[1]                 # 実際に待ち受けているポート
        self.base_url = f"http://127.0.0.1:{self.port}/kabusapi"   # クライアントに渡す基点 URL
        # サーバーを動かすスレッド。daemon=True のためテスト終了時に自動で止まる
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        kwargs={"poll_interval": 0.02}, daemon=True)

    def start(self):
        """別スレッドで待ち受けを始める。出力: 自分自身。"""
        self._thread.start()
        return self

    def stop(self):
        """待ち受けを止め、ポートを解放する。"""
        self._server.shutdown()
        self._server.server_close()


def main():
    """単体起動用。Ctrl+C で終了するまで要求を受け付ける。"""
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", type=int, default=18081)             # 待ち受けるポート番号
    p.add_argument("--expire-day", type=int, default=20260105)    # 見本注文の有効期限
    args = p.parse_args()
    mock = MockKabu(port=args.port)
    mock.orders[1].append(make_order(expire_day=args.expire_day))   # 期限切れの見本注文 1 件
    print(f"模擬サーバー起動: {mock.base_url} (APIパスワード: test) Ctrl+C で終了")
    try:
        mock._server.serve_forever()
    # 終了条件: Ctrl+C が押される
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
