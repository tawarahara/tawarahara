"""設定の読み込みと検証。秘密情報は環境変数または .env からのみ受け取る。"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Mapping

ENV_PORTS = {"prod": 18080, "test": 18081}
VALID_FUND_TYPES = {"AA", "02"}


class ConfigError(ValueError):
    """設定値が不正。"""


@dataclass(frozen=True)
class Config:
    api_password: str = field(repr=False)
    env: str = "test"
    host: str = "localhost"
    port: int | None = None
    order_password: str = field(default="", repr=False)
    db_path: str = "data/reorder.sqlite3"
    expire_rec_types: frozenset[int] = frozenset({3})
    allow_market: bool = False
    cash_buy_fund_type: str = "AA"
    close_position_order: int = 0
    new_expire_day: int = 0
    max_orders_per_run: int = 20
    max_age_days: int = 7
    max_generations: int = 5
    holidays_file: str = ""
    timeout: float = 10.0

    def __post_init__(self) -> None:
        if not self.api_password:
            raise ConfigError("KABU_API_PASSWORD が未設定です")
        if self.env not in ENV_PORTS:
            raise ConfigError("KABU_ENV は test か prod を指定してください")
        if self.cash_buy_fund_type not in VALID_FUND_TYPES:
            raise ConfigError("KABU_CASH_BUY_FUND_TYPE は AA か 02 を指定してください")
        if not self.expire_rec_types:
            raise ConfigError("KABU_EXPIRE_REC_TYPES が空です")
        if self.new_expire_day != 0 and not 20000101 <= self.new_expire_day <= 20991231:
            raise ConfigError("KABU_NEW_EXPIRE_DAY は 0 か yyyyMMdd を指定してください")
        for name in ("max_orders_per_run", "max_age_days", "max_generations"):
            if getattr(self, name) < 1:
                raise ConfigError(f"{name} は 1 以上を指定してください")

    @property
    def base_url(self) -> str:
        port = self.port if self.port is not None else ENV_PORTS[self.env]
        return f"http://{self.host}:{port}/kabusapi"


def load_env_file(path: str) -> dict[str, str]:
    """KEY=VALUE 形式のファイルを読む。存在しなければ空。"""
    values: dict[str, str] = {}
    if not path or not os.path.exists(path):
        return values
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            else:
                value = value.split(" #", 1)[0].strip()
            values[key.strip()] = value
    return values


def _int(env: Mapping[str, str], key: str, default: int) -> int:
    raw = env.get(key, "")
    if raw == "":
        return default
    try:
        return int(raw)
    except ValueError as e:
        raise ConfigError(f"{key} は整数で指定してください: {raw!r}") from e


def _bool(env: Mapping[str, str], key: str, default: bool) -> bool:
    raw = env.get(key, "").strip().lower()
    if raw == "":
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{key} は 0 か 1 で指定してください: {raw!r}")


def from_env(env: Mapping[str, str] | None = None, env_file: str = ".env") -> Config:
    """環境変数(優先)と .env から Config を作る。"""
    merged: dict[str, str] = dict(load_env_file(env_file))
    merged.update(os.environ if env is None else env)

    rec_raw = merged.get("KABU_EXPIRE_REC_TYPES", "") or "3"
    try:
        rec_types = frozenset(int(x) for x in rec_raw.split(",") if x.strip())
    except ValueError as e:
        raise ConfigError(f"KABU_EXPIRE_REC_TYPES が不正です: {rec_raw!r}") from e

    port_raw = merged.get("KABU_PORT", "")
    return Config(
        api_password=merged.get("KABU_API_PASSWORD", ""),
        env=merged.get("KABU_ENV", "") or "test",
        host=merged.get("KABU_HOST", "") or "localhost",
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
