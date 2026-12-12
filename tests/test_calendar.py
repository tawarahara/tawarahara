"""T-CAL: 営業日判定"""
from datetime import date

import pytest

from kabu_reorder.calendar_jp import is_business_day, load_holidays, parse_yyyymmdd


@pytest.mark.parametrize("d,expected", [
    (date(2026, 1, 6), True),     # 火曜
    (date(2026, 1, 10), False),   # 土曜
    (date(2026, 1, 11), False),   # 日曜
    (date(2025, 12, 31), False),  # 年末
    (date(2026, 1, 2), False),    # 年始
])
def test_cal_01_weekend_and_year_end(d, expected):
    assert is_business_day(d) is expected


def test_cal_02_holiday_file(tmp_path):
    f = tmp_path / "holidays.txt"
    f.write_text("2026-06-17  # 見本の休業日\n\n", encoding="utf-8")
    holidays = load_holidays(str(f))
    assert holidays == frozenset({date(2026, 6, 17)})
    assert is_business_day(date(2026, 6, 17), holidays) is False
    assert is_business_day(date(2026, 6, 18), holidays) is True


def test_cal_03_missing_holiday_file_is_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_holidays(str(tmp_path / "none.txt"))
    assert load_holidays("") == frozenset()


def test_cal_04_parse_yyyymmdd():
    assert parse_yyyymmdd(20260105) == date(2026, 1, 5)
    with pytest.raises(ValueError):
        parse_yyyymmdd("2026-01-05")
