"""kabuステーションAPI(REST)の最小クライアント。標準ライブラリのみで動作する。"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable


class KabuApiError(Exception):
    """API がエラーを返した、または通信に失敗した。status=0 は通信失敗。"""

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
        self.base_url = base_url.rstrip("/")
        self._api_password = api_password
        self._timeout = timeout
        self._min_interval = min_interval
        self._sleep = sleep
        self._clock = clock
        self._last_request: float | None = None
        self._token: str | None = None
        # kabuステーションは localhost で待ち受けるため、プロキシ設定を無視する
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    # --- 公開メソッド -------------------------------------------------
    def authenticate(self) -> str:
        """POST /token でトークンを取得する。"""
        res = self._request(
            "POST", "/token", body={"APIPassword": self._api_password}, auth=False
        )
        token = res.get("Token") if isinstance(res, dict) else None
        if not token:
            raise KabuApiError(200, None, "トークンを取得できませんでした")
        self._token = token
        return token

    def get_orders(self, product: int = 0, details: bool = True, **filters: Any) -> list[dict]:
        """GET /orders。product: 0=すべて 1=現物 2=信用。"""
        params = {"product": product, "details": "true" if details else "false"}
        params.update({k: v for k, v in filters.items() if v is not None})
        res = self._request("GET", "/orders", params=params)
        if not isinstance(res, list):
            raise KabuApiError(200, None, "注文一覧の形式が不正です")
        return res

    def send_order(self, payload: dict) -> str:
        """POST /sendorder。受付された注文番号(OrderId)を返す。"""
        res = self._request("POST", "/sendorder", body=payload)
        if not isinstance(res, dict) or res.get("Result") != 0 or not res.get("OrderId"):
            raise KabuApiError(200, res.get("Result") if isinstance(res, dict) else None,
                               f"発注結果が不正です: {res!r}")
        return str(res["OrderId"])

    # --- 内部 ---------------------------------------------------------
    def _throttle(self) -> None:
        now = self._clock()
        if self._last_request is not None:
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
        if auth and self._token is None:
            self.authenticate()
        url = self.base_url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["X-API-KEY"] = self._token or ""
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)

        self._throttle()
        try:
            with self._opener.open(req, timeout=self._timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
            # トークン失効(kabuステーション再起動など)は1回だけ再認証して再試行。
            # 401 は要求が処理される前に返るため、再試行しても二重発注にならない。
            if status == 401 and auth and _retry:
                self._token = None
                return self._request(method, path, params, body, auth, _retry=False)
            code, message = None, raw.decode("utf-8", "replace")[:300]
            try:
                err = json.loads(raw)
                code, message = err.get("Code"), err.get("Message", message)
            except (ValueError, AttributeError):
                pass
            raise KabuApiError(status, code, message) from None
        except (urllib.error.URLError, OSError) as e:
            raise KabuApiError(0, None, f"通信に失敗しました: {e}") from None
        try:
            return json.loads(raw)
        except ValueError:
            raise KabuApiError(200, None, "応答が JSON ではありません") from None
