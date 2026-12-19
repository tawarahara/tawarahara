"""backtrader の動作確認用サンプル(移動平均線のゴールデンクロス/デッドクロス)。

準備:  pip install -e ".[research]"
実行:  python research/backtest_sma_cross.py [--csv 日足.csv] [--plot]

CSV 形式(ヘッダーあり): date,open,high,low,close,volume  (date は yyyy-mm-dd)
--csv を省略すると乱数で作った見本データを使う(実在の株価ではない)。

入力: 日足データの CSV(省略時は見本データを自動生成)
出力: 検証結果(開始資金、最終評価額、最大ドローダウン、決済済み取引数)を標準出力に表示
"""

from __future__ import annotations

import argparse
import csv
import os
import random
from datetime import date, timedelta

# 見本データの出力先フォルダー(research/out。git の管理対象外)
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")


def make_sample_csv(path: str, days: int = 500, seed: int = 1) -> str:
    """乱数で見本の日足データを作る。

    入力: path = 出力する CSV のパス
          days = 作成する営業日の日数
          seed = 乱数の種。同じ値なら毎回同じデータになる
    出力: path(書き込んだ CSV のパス)
    """
    rng = random.Random(seed)   # 再現性のある乱数生成器
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # price: その日の始値にする価格(前日の終値)、d: 処理中の日付
    price, d = 2000.0, date(2024, 1, 4)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "open", "high", "low", "close", "volume"])
        n = 0   # 書き出した行数
        # 繰り返し: 1 日ずつ進める。終了条件 = days 行を書き出す
        while n < days:
            # 分岐: 平日(月〜金)だけデータを作る。土日は日付を進めるだけ
            if d.weekday() < 5:
                o = price   # 始値
                # c: 終値。始値から平均 +0.03%、標準偏差 1.5% の変動。100 円を下限とする
                c = max(100.0, o * (1 + rng.gauss(0.0003, 0.015)))
                # h: 高値(始値・終値の高い方以上)、lo: 安値(始値・終値の低い方以下)
                h, lo = max(o, c) * (1 + rng.random() * 0.01), min(o, c) * (1 - rng.random() * 0.01)
                w.writerow([d.isoformat(), round(o, 1), round(h, 1), round(lo, 1), round(c, 1),
                            rng.randint(100_000, 1_000_000)])
                price = c
                n += 1
            d += timedelta(days=1)
    return path


def run(csv_path: str | None = None, fast: int = 5, slow: int = 25,
        cash: float = 1_000_000, plot: bool = False) -> dict:
    """移動平均線の交差で売買する戦略を検証する。

    入力: csv_path = 日足 CSV のパス。None なら見本データを作って使う
          fast     = 短期移動平均の日数
          slow     = 長期移動平均の日数
          cash     = 開始資金(円)
          plot     = True なら結果の図を表示する(matplotlib が必要)
    出力: 検証結果の辞書
          start_cash       = 開始資金
          final_value      = 最終評価額(現金 + 保有株の評価額)
          max_drawdown_pct = 最大ドローダウン(%)
          closed_trades    = 決済済みの取引数
    """
    # backtrader は任意依存のため、この関数を呼んだときに初めて読み込む
    import backtrader as bt

    class SmaCross(bt.Strategy):
        """短期線が長期線を上抜けたら買い、下抜けたら売る戦略。"""

        params = dict(fast=fast, slow=slow)

        def __init__(self):
            sma_fast = bt.indicators.SMA(self.data.close, period=self.p.fast)   # 短期移動平均
            sma_slow = bt.indicators.SMA(self.data.close, period=self.p.slow)   # 長期移動平均
            # cross: 短期線が長期線を上抜けた日は +1、下抜けた日は -1、それ以外は 0
            self.cross = bt.indicators.CrossOver(sma_fast, sma_slow)

        def next(self):
            """日足 1 本ごとに呼ばれる。"""
            # 分岐: 保有なし、かつ上抜け → 買う
            if not self.position and self.cross > 0:
                self.buy()
            # 分岐: 保有あり、かつ下抜け → 全部売る
            elif self.position and self.cross < 0:
                self.close()

    # 分岐: CSV の指定なし → 見本データを作る
    if csv_path is None:
        csv_path = make_sample_csv(os.path.join(OUT_DIR, "sample.csv"))

    cerebro = bt.Cerebro()   # backtrader の検証エンジン
    # CSV の列番号を指定して日足データを読み込む(0 列目が日付、1〜5 列目が 4 本値と出来高)
    cerebro.adddata(bt.feeds.GenericCSVData(
        dataname=csv_path, dtformat="%Y-%m-%d", headers=True,
        datetime=0, open=1, high=2, low=3, close=4, volume=5, openinterest=-1))
    cerebro.addstrategy(SmaCross)
    cerebro.broker.setcash(cash)
    cerebro.addsizer(bt.sizers.FixedSize, stake=100)   # 単元株(100株)
    cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name="trades")   # 取引の集計
    cerebro.addanalyzer(bt.analyzers.DrawDown, _name="dd")            # ドローダウンの集計
    result = cerebro.run()[0]   # 検証を実行し、戦略 1 つ分の結果を取り出す
    summary = {
        "start_cash": cash,
        "final_value": cerebro.broker.getvalue(),
        "max_drawdown_pct": result.analyzers.dd.get_analysis().max.drawdown,
        # 取引が 1 件も無い場合は total が無いため、その場合は 0 とする
        "closed_trades": result.analyzers.trades.get_analysis().get("total", {}).get("closed", 0),
    }
    # 分岐: 図の表示を指定された場合
    if plot:
        cerebro.plot()
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--csv")                         # 日足 CSV のパス(省略可)
    p.add_argument("--plot", action="store_true")   # 図を表示する
    args = p.parse_args()
    # 検証結果を「項目名: 値」の形で 1 行ずつ表示する
    for key, value in run(args.csv, plot=args.plot).items():
        print(f"{key}: {value}")
