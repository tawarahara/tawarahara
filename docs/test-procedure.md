# テスト手順書

テストの実施手順。各テストの要件・仕様・判定基準は `docs/testing.md` を参照。

| 段階 | 内容 | 実施場所 | GPU | 所要時間 |
|---|---|---|---|---|
| A | 単体・静的テスト（T-01〜T-24、T-28〜T-30） | 手元の PC または GitHub Actions | 不要 | 1 分 |
| B | イメージのビルド確認 | GitHub Actions | 不要 | 5 分 |
| C | 実機結合テスト（T-25〜T-27） | RunPod の Pod に接続した手元の PC | 必要 | 5 分 |

A → B → C の順に実施し、前の段階が合格してから次へ進む。

## A. 単体・静的テスト

### A-1. 準備（初回のみ）

```bash
git clone https://github.com/tawarahara/tawarahara.git && cd tawarahara
```

```bash
git switch claude/qwen4-ollama-docker
```

```bash
pip install -r requirements-dev.txt
```

前提: Python 3.10 以上、bash（Windows は WSL を使う）。

### A-2. 実行

```bash
python3 -m pytest
```

### A-3. 判定

| 確認項目 | 合格 |
|---|---|
| 最終行 | `40 passed, 3 skipped`（`docker` がない PC では `39 passed, 4 skipped`） |
| `failed`、`error` の表示 | なし |
| 終了コード（`echo $?`） | `0` |

skipped の 3 件は段階 C のテストで、ここでは実行されないのが正しい。

### A-4. 不合格のとき

1. 失敗したテストだけを詳細表示で再実行する（例は T-08）。

```bash
python3 -m pytest -k t08 -vv
```

2. `docs/testing.md` の該当 ID の判定基準と出力を見比べ、原因を修正する。
3. A-2 から全件をやり直す。

## B. イメージのビルド確認

GitHub に push すると自動で実行される。

1. リポジトリの **Actions** → **docker-image** を開く。
2. 最新の実行を開く。

| 確認項目 | 合格 |
|---|---|
| `test` ジョブ | 緑のチェック |
| `image` ジョブ | 緑のチェック（ビルド成功、SSH サーバーと起動スクリプトの存在確認を含む） |

不合格のときは、赤くなったステップのログを開いて原因を確認する。

## C. 実機結合テスト

### C-1. 準備

1. `docs/runpod-setup.md` の手順 1〜7 を実施し、SSH トンネルを張った状態にする。
2. Pod のログに `準備完了` が出ていることを確認する。

### C-2. 実行

```bash
OLLAMA_BASE_URL=http://127.0.0.1:11434 python3 -m pytest -m integration -v
```

別名を変えた場合は `MODEL_ALIAS=<別名>` も付ける。

### C-3. 判定

| ID | 確認内容 | 合格 |
|---|---|---|
| T-25 | API が応答し、モデルが登録されている | `PASSED` |
| T-26 | 文章を生成できる | `PASSED` |
| T-27 | モデルが GPU に載っている | `PASSED` |
| 全体 | 最終行 | `3 passed` |

### C-4. 不合格のとき

| 失敗 | 主な原因 | 対処 |
|---|---|---|
| 3 件とも接続エラー | SSH トンネルが切れている | `docs/runpod-setup.md` の手順 7 をやり直す |
| T-25 | モデルの取得・登録が未完了 | Pod のログで `準備完了` を待つ |
| T-26 | 初回の読み込みに時間がかかった | 1 分待って再実行 |
| T-27 | モデルが VRAM に載っていない | Pod のログで GPU 検出を確認。VRAM 不足なら小さい量子化タグにする |

### C-5. 手動確認（任意）

1. 対話モードで日本語の質問に答えることを確認する。

```bash
python3 client/chat.py
```

2. Pod を **Stop** → 再開し、ログに `モデルは取得済み` が出る（再取得しない）ことを確認する。

## 記録

実施のたびに次の表を埋め、`docs/testing.md` の「実施結果」に追記する。

| 項目 | 記入内容 |
|---|---|
| 実施日 | |
| コミット | `git rev-parse --short HEAD` の出力 |
| 段階 A | passed / failed / skipped の件数 |
| 段階 B | Actions の実行 URL と結果 |
| 段階 C | GPU の種類、passed / failed の件数 |
| 不合格の内容と対処 | |

## 実施のタイミング

| 場面 | 実施する段階 |
|---|---|
| プログラムを変更したとき | A、B |
| イメージを作り直して RunPod に反映するとき | A、B、C |
| モデルや GPU の種類を変えたとき | C |
