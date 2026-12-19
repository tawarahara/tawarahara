"""設定の読み込みと検証。秘密情報は環境変数または .env からのみ受け取る。

入力: 環境変数、および .env ファイル(KEY=VALUE 形式)
出力: Config(検証済みの設定値。作成後は変更できない)
異常: 値が不正な場合は ConfigError を送出する(cli.py が終了コード 2 に変換する)
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Mapping

# 接続先の名前 → kabuステーションAPI のポート番号(prod=本番、test=検証用)
ENV_PORTS = {"prod": 18080, "test": 18081}
# 現物買いで指定できる資産区分(AA=信用代用、02=保護)
VALID_FUND_TYPES = {"AA", "02"}


class ConfigError(ValueError):
    """設定値が不正。"""


@dataclass(frozen=True)
class Config:
    """プログラム全体の設定値。frozen=True のため作成後は書き換えられない。"""

    # APIパスワード(kabuステーションで設定した値)。必須。repr には出さない
    api_password: str = field(repr=False)
    # 接続先。"test"=検証用 / "prod"=本番
    env: str = "test"
    # kabuステーションが動いているホスト名
    host: str = "localhost"
    # ポート番号。None のときは env から ENV_PORTS で決める
    port: int | None = None
    # 注文パスワード。空文字なら sendorder に Password を付けない。repr には出さない
    order_password: str = field(default="", repr=False)
    # 再発注の記録を保存する SQLite ファイルのパス
    db_path: str = "data/reorder.sqlite3"
    # 期限切れとみなす Details.RecType の集合(3=期限切れ、7=失効)
    expire_rec_types: frozenset[int] = frozenset({3})
    # True のとき成行注文(Price=0)も再発注の対象にする
    allow_market: bool = False
    # 現物買いを再発注するときの資産区分(FundType)
    cash_buy_fund_type: str = "AA"
    # 信用返済を再発注するときの決済順序(ClosePositionOrder)
    close_position_order: int = 0
    # 再発注する注文の有効期限(ExpireDay)。0=当日、または yyyyMMdd
    new_expire_day: int = 0
    # 1 回の実行で送信する注文件数の上限
    max_orders_per_run: int = 20
    # 期限切れからこの日数を超えた記録は再発注しない
    max_age_days: int = 7
    # 同じ注文を繰り返し再発注する回数の上限
    max_generations: int = 5
    # 取引所休業日ファイルのパス。空文字なら使わない
    holidays_file: str = ""
    # API 通信のタイムアウト(秒)
    timeout: float = 10.0

    def __post_init__(self) -> None:
        """作成直後に全項目を検証する。1 つでも不正なら ConfigError で終了する。"""
        # 分岐: APIパスワードが空 → 認証できないためエラー
        if not self.api_password:
            raise ConfigError("KABU_API_PASSWORD が未設定です")
        # 分岐: 接続先が test / prod 以外 → ポートを決められないためエラー
        if self.env not in ENV_PORTS:
            raise ConfigError("KABU_ENV は test か prod を指定してください")
        # 分岐: 資産区分が AA / 02 以外 → エラー
        if self.cash_buy_fund_type not in VALID_FUND_TYPES:
            raise ConfigError("KABU_CASH_BUY_FUND_TYPE は AA か 02 を指定してください")
        # 分岐: 期限切れ種別が 1 つも無い → 何も検出できないためエラー
        if not self.expire_rec_types:
            raise ConfigError("KABU_EXPIRE_REC_TYPES が空です")
        # 分岐: 有効期限が 0 でも yyyyMMdd(8 桁)でもない → エラー
        if self.new_expire_day != 0 and not 20000101 <= self.new_expire_day <= 20991231:
            raise ConfigError("KABU_NEW_EXPIRE_DAY は 0 か yyyyMMdd を指定してください")
        # 分岐: 各上限値が 1 未満 → エラー
        for name in ("max_orders_per_run", "max_age_days", "max_generations"):
            if getattr(self, name) < 1:
                raise ConfigError(f"{name} は 1 以上を指定してください")

    @property
    def base_url(self) -> str:
        """出力: API の基点 URL(例 http://localhost:18081/kabusapi)。"""
        # 分岐: port の指定あり → その値 / 指定なし → env に対応する既定ポート
        port = self.port if self.port is not None else ENV_PORTS[self.env]
        return f"http://{self.host}:{port}/kabusapi"


def load_env_file(path: str) -> dict[str, str]:
    """KEY=VALUE 形式のファイルを読む。

    入力: path = ファイルのパス(空文字可)
    出力: {項目名: 値} の辞書。path が空、またはファイルが無い場合は空の辞書
    """
    values: dict[str, str] = {}   # 読み取った 項目名 → 値
    # 分岐: パス未指定、またはファイルが存在しない → 空のまま返す
    if not path or not os.path.exists(path):
        return values
    with open(path, encoding="utf-8") as f:
        # 繰り返し: ファイルの全行。終了条件 = 最終行まで読み終える
        for raw in f:
            line = raw.strip()   # 前後の空白と改行を除いた 1 行
            # 分岐: 空行、# で始まるコメント行、= を含まない行 → 読み飛ばす
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")   # 最初の = で項目名と値に分ける
            value = value.strip()
            # 分岐: 値が同じ種類の引用符で囲まれている → 引用符を外す
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            # 分岐: 引用符なし → 「 #」以降を行末コメントとして捨てる
            else:
                value = value.split(" #", 1)[0].strip()
            values[key.strip()] = value
    return values


def _int(env: Mapping[str, str], key: str, default: int) -> int:
    """入力: env の key の値。出力: 整数。未設定は default、整数でなければ ConfigError。"""
    raw = env.get(key, "")   # 変換前の文字列
    # 分岐: 未設定(空文字) → 既定値
    if raw == "":
        return default
    try:
        return int(raw)
    # 分岐: 整数に変換できない → エラー
    except ValueError as e:
        raise ConfigError(f"{key} は整数で指定してください: {raw!r}") from e


def _bool(env: Mapping[str, str], key: str, default: bool) -> bool:
    """入力: env の key の値。出力: 真偽値。未設定は default、解釈できなければ ConfigError。"""
    raw = env.get(key, "").strip().lower()   # 小文字にそろえた文字列
    # 分岐: 未設定 → 既定値
    if raw == "":
        return default
    # 分岐: 真を表す表記
    if raw in {"1", "true", "yes", "on"}:
        return True
    # 分岐: 偽を表す表記
    if raw in {"0", "false", "no", "off"}:
        return False
    # 上のどれにも当たらない → エラー
    raise ConfigError(f"{key} は 0 か 1 で指定してください: {raw!r}")


def from_env(env: Mapping[str, str] | None = None, env_file: str = ".env") -> Config:
    """環境変数と .env から Config を作る。同じ項目は環境変数を優先する。

    入力: env      = 環境変数の代わりに使う辞書(None なら実際の環境変数。テスト用)
          env_file = .env ファイルのパス(空文字なら読まない)
    出力: Config
    例外: ConfigError(値が不正)
    """
    # merged: .env の値に環境変数を上書きした、最終的な 項目名 → 値
    merged: dict[str, str] = dict(load_env_file(env_file))
    merged.update(os.environ if env is None else env)

    # rec_raw: 期限切れ種別のカンマ区切り文字列。未設定・空は "3"
    rec_raw = merged.get("KABU_EXPIRE_REC_TYPES", "") or "3"
    try:
        # rec_types: 整数の集合に変換したもの(空要素は無視)
        rec_types = frozenset(int(x) for x in rec_raw.split(",") if x.strip())
    # 分岐: 整数でない要素がある → エラー
    except ValueError as e:
        raise ConfigError(f"KABU_EXPIRE_REC_TYPES が不正です: {rec_raw!r}") from e

    port_raw = merged.get("KABU_PORT", "")   # ポート番号の文字列。空なら未指定
    # 各項目の「or 既定値」は、未設定と空文字の両方を既定値にするための書き方
    return Config(
        api_password=merged.get("KABU_API_PASSWORD", ""),
        env=merged.get("KABU_ENV", "") or "test",
        host=merged.get("KABU_HOST", "") or "localhost",
        # 分岐: KABU_PORT の指定あり → 整数に変換 / なし → None(env から決定)
        port=_int(merged, "KABU_PORT", 0) if port_raw else None,
        order_password=merged.get("KABU_ORDER_PASSWORD", ""),
        db_path=merged.get("KABU_DB_PATH", "") or "data/reorder.sqlite3",
        expire_rec_types=rec_types,
        allow_market=_bool(merged, "KABU_ALLOW_MARKET", False),
        cash_buy_fund_type=merged.get("KABU_CASH_BUY_FUND_TYPE", "") or "AA",
        close_position_order=_int(merged, "KABU_CLOSE_POSITION_ORDER", 0),
        new_expire_day=_int(merged, "KABU_NEW_EXPIRE_DAY", 0),
        max_orders_per_run=_int(merged, "KABU_MAX_ORDERS_PER_RUN", 20),
        max_age_days=_int(merged, "KABU_MAX_AGE_DAYS", 7),
        max_generations=_int(merged, "KABU_MAX_GENERATIONS", 5),
        holidays_file=merged.get("KABU_HOLIDAYS_FILE", ""),
    )
