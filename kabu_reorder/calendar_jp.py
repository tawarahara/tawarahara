"""取引所営業日の判定。

土日と年末年始(12/31〜1/3)は常に休業日とする。祝日は
  1. 休業日ファイル(1行1日, yyyy-mm-dd)
  2. jpholiday(インストールされている場合のみ)
で判定する。どちらも無い場合、祝日は営業日として扱われる。
"""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))
_YEAR_END = {(12, 31), (1, 1), (1, 2), (1, 3)}


def today_jst() -> date:
    return datetime.now(JST).date()


def parse_yyyymmdd(value: int | str) -> date:
    return datetime.strptime(str(value), "%Y%m%d").date()


def load_holidays(path: str) -> frozenset[date]:
    if not path:
        return frozenset()
    if not os.path.exists(path):
        raise FileNotFoundError(f"休業日ファイルがありません: {path}")
    days = set()
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.split("#", 1)[0].strip()
            if line:
                days.add(date.fromisoformat(line))
    return frozenset(days)


def _is_national_holiday(d: date) -> bool:
    try:
        import jpholiday  # type: ignore
    except ImportError:
        return False
    return bool(jpholiday.is_holiday(d))


def is_business_day(d: date, holidays: frozenset[date] = frozenset()) -> bool:
    if d.weekday() >= 5:
        return False
    if (d.month, d.day) in _YEAR_END:
        return False
    if d in holidays:
        return False
    return not _is_national_holiday(d)
