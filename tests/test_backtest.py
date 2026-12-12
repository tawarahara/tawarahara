"""T-BT: バックテスト環境(backtrader が無い環境では T-BT-02 をスキップ)"""
import csv
import importlib.util
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load():
    spec = importlib.util.spec_from_file_location(
        "backtest_sma_cross", os.path.join(ROOT, "research", "backtest_sma_cross.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_bt_01_sample_csv_is_valid_ohlc(tmp_path):
    path = _load().make_sample_csv(str(tmp_path / "s.csv"), days=60)
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 60
    for r in rows:
        o, h, lo, c = (float(r[k]) for k in ("open", "high", "low", "close"))
        assert lo <= min(o, c) and h >= max(o, c)


def test_bt_02_backtest_runs(tmp_path):
    pytest.importorskip("backtrader")
    mod = _load()
    path = mod.make_sample_csv(str(tmp_path / "s.csv"), days=300)
    summary = mod.run(path)
    assert summary["final_value"] > 0
    assert summary["closed_trades"] >= 0
