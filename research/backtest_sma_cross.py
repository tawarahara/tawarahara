"""backtrader の動作確認用サンプル(移動平均線のゴールデンクロス/デッドクロス)。

準備:  pip install -e ".[research]"
実行:  python research/backtest_sma_cross.py [--csv 日足.csv] [--plot]

CSV 形式(ヘッダーあり): date,open,high,low,close,volume  (date は yyyy-mm-dd)
--csv を省略すると乱数で作った見本データを使う(実在の株価ではない)。
"""

from __future__ import annotations

import argparse
import csv
import os
import random
from datetime import date, timedelta

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")


def make_sample_csv(path: str, days: int = 500, seed: int = 1) -> str:
    """乱数で見本の日足データを作る。"""
    rng = random.Random(seed)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    price, d = 2000.0, date(2024, 1, 4)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "open", "high", "low", "close", "volume"])
        n = 0
        while n < days:
            if d.weekday() < 5:
                o = price
                c = max(100.0, o * (1 + rng.gauss(0.0003, 0.015)))
                h, lo = max(o, c) * (1 + rng.random() * 0.01), min(o, c) * (1 - rng.random() * 0.01)
                w.writerow([d.isoformat(), round(o, 1), round(h, 1), round(lo, 1), round(c, 1),
                            rng.randint(100_000, 1_000_000)])
                price = c
                n += 1
            d += timedelta(days=1)
    return path


def run(csv_path: str | None = None, fast: int = 5, slow: int = 25,
        cash: float = 1_000_000, plot: bool = False) -> dict:
    import backtrader as bt

    class SmaCross(bt.Strategy):
        params = dict(fast=fast, slow=slow)

        def __init__(self):
            sma_fast = bt.indicators.SMA(self.data.close, period=self.p.fast)
            sma_slow = bt.indicators.SMA(self.data.close, period=self.p.slow)
            self.cross = bt.indicators.CrossOver(sma_fast, sma_slow)

        def next(self):
            if not self.position and self.cross > 0:
                self.buy()
            elif self.position and self.cross < 0:
                self.close()

    if csv_path is None:
        csv_path = make_sample_csv(os.path.join(OUT_DIR, "sample.csv"))

    cerebro = bt.Cerebro()
    cerebro.adddata(bt.feeds.GenericCSVData(
        dataname=csv_path, dtformat="%Y-%m-%d", headers=True,
        datetime=0, open=1, high=2, low=3, close=4, volume=5, openinterest=-1))
    cerebro.addstrategy(SmaCross)
    cerebro.broker.setcash(cash)
    cerebro.addsizer(bt.sizers.FixedSize, stake=100)   # 単元株(100株)
    cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name="trades")
    cerebro.addanalyzer(bt.analyzers.DrawDown, _name="dd")
    result = cerebro.run()[0]
    summary = {
        "start_cash": cash,
        "final_value": cerebro.broker.getvalue(),
        "max_drawdown_pct": result.analyzers.dd.get_analysis().max.drawdown,
        "closed_trades": result.analyzers.trades.get_analysis().get("total", {}).get("closed", 0),
    }
    if plot:
        cerebro.plot()
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--csv")
    p.add_argument("--plot", action="store_true")
    args = p.parse_args()
    for key, value in run(args.csv, plot=args.plot).items():
        print(f"{key}: {value}")
