# kabu-reorder

三菱UFJ eスマート証券の kabuステーションAPI を使い、期限切れになった株式注文を翌営業日に再発注するツール。
バックテスト用に backtrader を試せる構成も含む。

- 処理の流れ: [docs/flowchart.html](docs/flowchart.html)
- テスト仕様: [docs/TESTING.md](docs/TESTING.md)
- SBOM: [sbom/sbom.cdx.json](sbom/sbom.cdx.json)(CycloneDX 1.5)

## 重要: 本番で使う前に

開発環境から API リファレンス(kabucom.github.io)に接続できなかったため、API の項目名とコード値は
記憶に基づいて実装しており、リファレンスとの照合は済んでいない。特に次の値を
[リファレンス](https://kabucom.github.io/kabusapi/reference/index.html)で確認すること。

| 箇所 | 実装で仮定している値 |
|---|---|
| `GET /orders` の `State` | 5 = 終了 |
| `Details[].RecType` | 3 = 期限切れ、4 = 発注、7 = 失効 |
| `Details[].State` | 3 = エラー |
| `GET /orders` の `OrdType` | 1 = ザラバ |
| `POST /sendorder` の `FrontOrderType` | 10 = 成行、20 = 指値 |
| `POST /sendorder` の `Exchange` | 1, 3, 5, 6, 9, 27 を株式として許可 |
| `POST /sendorder` の `FundType` | 現物売 = 空白2文字、信用 = `11`、現物買 = `AA` か `02` |
| `ExpireDay` | 0 = 当日 |
| 注文パスワード | `Password` 項目。`KABU_ORDER_PASSWORD` を設定したときだけ送信 |

値は `kabu_reorder/reorder.py` の先頭にまとめてある。確認の手順は docs/TESTING.md の「実機での確認」を参照。

## 仕組み

1. `scan`: `GET /orders` で注文を取得し、期限切れ(終了済み・明細に期限切れあり・未約定数量あり)を SQLite に記録する。
2. `reorder`: 記録のうち有効期限の翌日以降になったものを、取引所営業日に `POST /sendorder` で発注する。数量は未約定の残り、価格は元の指値。

翌朝の注文照会に前日の注文が残っているとは限らないため、検出と発注を分けている。両方を続けて行う `run` もある。

安全のための仕様:

- 既定はドライラン。`--execute` を付けたときだけ発注する。
- 既定の接続先は検証用ポート(18081)。本番は `KABU_ENV=prod`。
- 元注文IDを主キーに記録し、同じ注文を二度発注しない。送信前に状態を「送信中」にするため、異常終了しても自動再送されない。
- 発注エラーと通信断は「失敗」として記録し、自動では再送しない。
- 1回あたりの発注件数、期限切れからの経過日数、同じ注文の再発注回数に上限がある。

### 自動再発注の対象

`GET /orders` の応答には資産区分・執行条件の詳細・逆指値条件・返済建玉の指定が含まれないため、復元できる注文に限る。

| 対象 | 対象外(理由を記録してスキップ) |
|---|---|
| 現物・信用のザラバ指値注文 | 寄付・引け・不成・IOC などザラバ以外 |
| 成行(`KABU_ALLOW_MARKET=1` のときのみ) | 逆指値(取引所へ未発注のまま終わった注文) |
| | 先物・オプション |
| | 返済建玉を個別指定した信用返済(決済順序の設定で代替) |

## 準備

kabuステーションは Windows の同じ PC 上で起動し、API を有効にしておく。Python 3.10 以上。本体は標準ライブラリだけで動く。

```bash
pip install -e .
```

`.env.example` を `.env` にコピーし、`KABU_API_PASSWORD` を設定する。項目の説明は `.env.example` にある。

祝日は自動判定されない。次のどちらかを行う。

```bash
pip install -e ".[calendar]"
```

または、休業日を 1 行 1 日(`yyyy-mm-dd`)で書いたファイルを `KABU_HOLIDAYS_FILE` に指定する。
どちらも無い場合、祝日にも発注を試みる(`ExpireDay=0` のため API 側の扱いに従う)。

## 使い方

大引け後、期限切れが注文照会に反映されてから検出する。

```bash
python -m kabu_reorder scan
```

翌営業日の朝、まず発注内容を確認する(ドライラン)。

```bash
python -m kabu_reorder reorder
```

実際に発注する。

```bash
python -m kabu_reorder reorder --execute
```

記録を表示する。

```bash
python -m kabu_reorder list
```

終了コード: 0 = 正常、1 = 発注失敗あり、2 = 設定・認証・通信エラー。

自動化する場合は Windows のタスク スケジューラに `scan`(平日夕方)と `reorder --execute`(平日朝)を登録する。
kabuステーションが起動・ログイン済みであることが前提。

### kabuステーションなしで試す

模擬サーバーを起動する(APIパスワードは `test`)。

```bash
python -m tests.mock_kabu_server --port 18081 --expire-day 20261210
```

別の端末で実行する。

```bash
KABU_API_PASSWORD=test python -m kabu_reorder run --today 20261211 --execute
```

## バックテスト環境(backtrader)

```bash
pip install -e ".[research]"
```

```bash
python research/backtest_sma_cross.py
```

移動平均線の交差で売買する見本。`--csv` で自分の日足データ(`date,open,high,low,close,volume`)を指定でき、`--plot` で図を表示する。
省略時は乱数で作った見本データを使う(実在の株価ではない)。開発環境では backtrader をインストールできなかったため、この見本は未実行。

売買ロジックは `research/` に置き、発注は `kabu_reorder.client.KabuClient` を通す構成にしている。
検証した戦略を実運用に移すときは、戦略が出した売買指示を `KabuClient.send_order` に渡す処理を追加する。

## 構成

| パス | 内容 |
|---|---|
| `kabu_reorder/config.py` | 設定の読み込みと検証 |
| `kabu_reorder/client.py` | API クライアント(認証、注文照会、発注、流量制限) |
| `kabu_reorder/calendar_jp.py` | 営業日判定 |
| `kabu_reorder/reorder.py` | 期限切れ判定と発注内容の組み立て |
| `kabu_reorder/store.py` | 再発注の記録(SQLite) |
| `kabu_reorder/service.py` | 検出・再発注の処理 |
| `kabu_reorder/cli.py` | コマンド |
| `research/` | バックテスト |
| `tests/` | テストと模擬サーバー |
| `tools/gen_sbom.py` | SBOM 生成 |
| `tools/gen_flowchart.py` | フローチャート生成 |

## SBOM

```bash
python tools/gen_sbom.py
```

必須の依存はなく、任意の依存(jpholiday、backtrader、matplotlib、pytest)を `scope: optional` で掲載する。
実行環境にインストール済みのものは実際のバージョン、未インストールのものは `pyproject.toml` の指定範囲を記録する。
利用する環境で再生成すると、その環境のバージョンが入る。
