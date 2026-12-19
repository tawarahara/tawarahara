"""kabuステーションAPI(REST)の最小クライアント。標準ライブラリのみで動作する。

入力: 基点 URL、APIパスワード、各メソッドの引数
出力: API の応答(JSON を Python の辞書・リストに変換したもの)
異常: API のエラー応答と通信失敗は、どちらも KabuApiError として送出する

使用する API:
  POST /token      APIパスワードを送り、トークンを受け取る
  GET  /orders     注文一覧を取得する
  POST /sendorder  注文を発注する
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable


class KabuApiError(Exception):
    """API がエラーを返した、または通信に失敗した。

    status  = HTTP ステータスコード。0 は通信そのものの失敗(接続不可・タイムアウト)
    code    = API のエラーコード(応答の Code)。取得できなければ None
    message = エラーの説明(応答の Message、または通信エラーの内容)
    """

    def __init__(self, status: int, code: Any, message: str):
        super().__init__(f"HTTP {status} Code={code} {message}")
        self.status = status
        self.code = code
        self.message = message


class KabuClient:
    def __init__(
        self,
        base_url: str,
        api_password: str,
        timeout: float = 10.0,
        min_interval: float = 0.25,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        """入力: base_url     = API の基点 URL(例 http://localhost:18081/kabusapi)
              api_password = APIパスワード
              timeout      = 1 回の通信の待ち時間の上限(秒)
              min_interval = 要求と要求の間にあける最短時間(秒)。流量制限への対策
              sleep, clock = 待機と時刻取得の関数。テストで差し替えるための引数
        """
        self.base_url = base_url.rstrip("/")   # 末尾の / を除いた基点 URL
        self._api_password = api_password
        self._timeout = timeout
        self._min_interval = min_interval
        self._sleep = sleep
        self._clock = clock
        # 直前の要求を送った時刻(clock の値)。まだ送っていなければ None
        self._last_request: float | None = None
        # 取得済みのトークン。未認証または失効時は None
        self._token: str | None = None
        # kabuステーションは localhost で待ち受けるため、プロキシ設定を無視する
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    # --- 公開メソッド -------------------------------------------------
    def authenticate(self) -> str:
        """POST /token でトークンを取得して保持する。

        入力: なし(作成時の APIパスワードを使う)
        出力: トークン文字列
        例外: KabuApiError(パスワード誤り、通信失敗、応答にトークンが無い)
        """
        res = self._request(
            "POST", "/token", body={"APIPassword": self._api_password}, auth=False
        )
        # token: 応答の Token。応答が辞書でなければ None
        token = res.get("Token") if isinstance(res, dict) else None
        # 分岐: トークンが取れない → エラー
        if not token:
            raise KabuApiError(200, None, "トークンを取得できませんでした")
        self._token = token
        return token

    def get_orders(self, product: int = 0, details: bool = True, **filters: Any) -> list[dict]:
        """GET /orders で注文一覧を取得する。

        入力: product = 商品区分(0=すべて、1=現物、2=信用)
              details = True なら注文ごとの明細(Details)も取得する
              filters = 追加の絞り込み条件(symbol、state など)。値が None のものは送らない
        出力: 注文(辞書)のリスト。該当なしは空リスト
        例外: KabuApiError(API エラー、通信失敗、応答がリストでない)
        """
        # params: URL の問い合わせ文字列にする 項目名 → 値
        params = {"product": product, "details": "true" if details else "false"}
        params.update({k: v for k, v in filters.items() if v is not None})
        res = self._request("GET", "/orders", params=params)
        # 分岐: 応答がリストでない → 想定外の形式としてエラー
        if not isinstance(res, list):
            raise KabuApiError(200, None, "注文一覧の形式が不正です")
        return res

    def send_order(self, payload: dict) -> str:
        """POST /sendorder で発注する。

        入力: payload = 発注内容(reorder.build_payload の戻り値に Password を足したもの)
        出力: 受付された注文番号(応答の OrderId)
        例外: KabuApiError(API エラー、通信失敗、応答の Result が 0 でない)
        """
        res = self._request("POST", "/sendorder", body=payload)
        # 分岐: 応答が辞書でない、Result が 0(正常)でない、OrderId が無い → エラー
        if not isinstance(res, dict) or res.get("Result") != 0 or not res.get("OrderId"):
            raise KabuApiError(200, res.get("Result") if isinstance(res, dict) else None,
                               f"発注結果が不正です: {res!r}")
        return str(res["OrderId"])

    # --- 内部 ---------------------------------------------------------
    def _throttle(self) -> None:
        """直前の要求から min_interval 秒たっていなければ、不足分だけ待つ。"""
        now = self._clock()   # 現在時刻(clock の値)
        # 分岐: 2 回目以降の要求 → 経過時間を確認する(初回は待たない)
        if self._last_request is not None:
            # wait: あと何秒待つ必要があるか。0 以下なら待たない
            wait = self._min_interval - (now - self._last_request)
            if wait > 0:
                self._sleep(wait)
                now = self._clock()
        self._last_request = now

    def _request(
        self,
        method: str,
        path: str,
        params: dict | None = None,
        body: dict | None = None,
        auth: bool = True,
        _retry: bool = True,
    ) -> Any:
        """API に 1 回要求を送り、応答の JSON を返す。

        入力: method = "GET" または "POST"
              path   = 基点 URL からの相対パス(例 "/orders")
              params = URL の問い合わせ文字列(無ければ None)
              body   = 送信する JSON(無ければ None)
              auth   = True ならトークンをヘッダーに付ける。/token だけ False
              _retry = True なら 401 のとき 1 回だけ再認証して再試行する
        出力: 応答の JSON を変換した値(辞書またはリスト)
        例外: KabuApiError
        終了条件: 正常応答を返す、または例外を送出する。再試行は最大 1 回
        """
        # 分岐: 認証が必要で、まだトークンが無い → 先に認証する
        if auth and self._token is None:
            self.authenticate()
        url = self.base_url + path
        # 分岐: 問い合わせ文字列あり → URL の末尾に付ける
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"Content-Type": "application/json"}
        # 分岐: 認証が必要 → トークンを X-API-KEY ヘッダーに入れる
        if auth:
            headers["X-API-KEY"] = self._token or ""
        # data: 送信するバイト列。body が無ければ None(本文なし)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)

        self._throttle()
        try:
            with self._opener.open(req, timeout=self._timeout) as resp:
                raw = resp.read()   # 応答の本文(バイト列)
        # 分岐: HTTP ステータスが 4xx / 5xx
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
            # 分岐: 401(認証エラー)で、認証付きの初回要求 → 再認証して 1 回だけ再試行。
            # kabuステーションの再起動などでトークンが失効した場合を想定している。
            # 401 は要求が処理される前に返るため、再試行しても二重発注にならない。
            if status == 401 and auth and _retry:
                self._token = None
                return self._request(method, path, params, body, auth, _retry=False)
            # code, message: 例外に入れる値。まず本文の先頭 300 文字を message にする
            code, message = None, raw.decode("utf-8", "replace")[:300]
            try:
                err = json.loads(raw)
                code, message = err.get("Code"), err.get("Message", message)
            # 分岐: 本文が JSON の辞書でない → 上で入れた値のまま使う
            except (ValueError, AttributeError):
                pass
            raise KabuApiError(status, code, message) from None
        # 分岐: 接続できない、タイムアウトなど通信そのものの失敗 → status=0
        except (urllib.error.URLError, OSError) as e:
            raise KabuApiError(0, None, f"通信に失敗しました: {e}") from None
        try:
            return json.loads(raw)
        # 分岐: 正常応答だが JSON として読めない → エラー
        except ValueError:
            raise KabuApiError(200, None, "応答が JSON ではありません") from None
