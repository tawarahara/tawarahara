"""取引所営業日の判定。

入力: 判定したい日付、休業日の集合(休業日ファイルから読み込んだもの)
出力: 営業日なら True、休業日なら False

土日と年末年始(12/31〜1/3)は常に休業日とする。祝日は
  1. 休業日ファイル(1行1日, yyyy-mm-dd)
  2. jpholiday(インストールされている場合のみ)
で判定する。どちらも無い場合、祝日は営業日として扱われる。
"""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone

# 日本標準時(UTC+9)。実行する PC の時刻設定に関係なく日本の日付を得るために使う
JST = timezone(timedelta(hours=9))
# 年末年始の休業日を (月, 日) の組で持つ集合
_YEAR_END = {(12, 31), (1, 1), (1, 2), (1, 3)}


def today_jst() -> date:
    """出力: 日本時間での今日の日付。"""
    return datetime.now(JST).date()


def parse_yyyymmdd(value: int | str) -> date:
    """入力: yyyyMMdd 形式の整数または文字列(例 20260105)。出力: 日付。

    例外: ValueError(形式が違う、または存在しない日付)
    """
    return datetime.strptime(str(value), "%Y%m%d").date()


def load_holidays(path: str) -> frozenset[date]:
    """休業日ファイルを読む。

    入力: path = ファイルのパス。空文字なら読まない
    出力: 休業日の集合。path が空なら空集合
    例外: FileNotFoundError(path を指定したのにファイルが無い)
          ValueError(yyyy-mm-dd として読めない行がある)
    """
    # 分岐: パス未指定 → 空集合
    if not path:
        return frozenset()
    # 分岐: 指定されたファイルが無い → 設定の誤りとしてエラー
    if not os.path.exists(path):
        raise FileNotFoundError(f"休業日ファイルがありません: {path}")
    days = set()   # 読み取った休業日
    with open(path, encoding="utf-8") as f:
        # 繰り返し: ファイルの全行。終了条件 = 最終行まで読み終える
        for raw in f:
            line = raw.split("#", 1)[0].strip()   # # 以降のコメントと空白を除いた部分
            # 分岐: 内容が残っている行だけ日付として読む(空行・コメント行は無視)
            if line:
                days.add(date.fromisoformat(line))
    return frozenset(days)


def _is_national_holiday(d: date) -> bool:
    """入力: 日付。出力: 国民の祝日なら True。jpholiday が無ければ常に False。"""
    try:
        import jpholiday  # type: ignore
    # 分岐: jpholiday が未インストール → 祝日判定はしない
    except ImportError:
        return False
    return bool(jpholiday.is_holiday(d))


def is_business_day(d: date, holidays: frozenset[date] = frozenset()) -> bool:
    """入力: d = 判定する日付、holidays = 休業日の集合。出力: 営業日なら True。

    判定は上から順に行い、どれかに当たった時点で休業日(False)とする。
    """
    # 分岐: 土曜(5)または日曜(6) → 休業日
    if d.weekday() >= 5:
        return False
    # 分岐: 12/31〜1/3 → 休業日
    if (d.month, d.day) in _YEAR_END:
        return False
    # 分岐: 休業日ファイルに記載あり → 休業日
    if d in holidays:
        return False
    # 残り: 国民の祝日なら休業日、そうでなければ営業日
    return not _is_national_holiday(d)
