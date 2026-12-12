# qwen4-ollama

レンタル GPU 上で、Qwen4 の制約解除版（`huihui_ai/Qwen4-abliterated`、Qwen4-35B-A3B の abliterated 版）を Docker + Ollama で動かすための一式。

| ファイル | 役割 |
|---|---|
| `Dockerfile` | `ollama/ollama` を基にしたイメージ定義 |
| `docker/entrypoint.sh` | 設定検証 → GPU 検出 → サーバー起動 → モデル取得 → 別名登録 → 待機 |
| `docker/healthcheck.sh` | コンテナの正常性確認 |
| `docker-compose.yml` | VM 型サービス用の起動定義（GPU 予約、モデル保存用ボリューム） |
| `client/chat.py` | チャット用クライアント（Python 標準ライブラリのみ） |
| `scripts/generate_sbom.py` | SBOM（CycloneDX 1.6）の生成 |
| `sbom/sbom.cdx.json` | 生成済み SBOM |
| `docs/gpu-providers.md` | レンタル GPU サービスの比較 |
| `docs/flowchart.html` | フローチャート |
| `docs/testing.md` | テストの要件・仕様・使用方法・判定基準 |

## 必要な GPU

モデル本体は量子化タグにより 22〜36GB 程度（出典により差がある）。VRAM 48GB 級（L40S、RTX A6000 など）を推奨。24GB 級では小さい量子化タグを `OLLAMA_MODEL` に指定する。ディスクは 60GB 以上を確保する。

## 使い方 A: VM 型（Lambda など、Docker を自分で動かせる環境）

```bash
git clone <このリポジトリ> && cd tawarahara
```

```bash
cp .env.example .env
```

```bash
docker compose up -d --build
```

```bash
docker compose logs -f ollama
```

ログに `準備完了` が出れば利用できる。

## 使い方 B: コンテナ型（RunPod、Vast.ai など、イメージを指定して起動する環境）

これらのサービスではインスタンス自体がコンテナのため、`docker compose` は使えない。イメージをレジストリに登録して指定する。

```bash
docker build -t <レジストリ>/qwen4-ollama:0.1.0 .
```

```bash
docker push <レジストリ>/qwen4-ollama:0.1.0
```

サービス側の設定:

- イメージ: 上で登録したもの
- 環境変数: `.env.example` の項目（必要なものだけ）
- 永続ボリューム: `/root/.ollama` にマウント（モデルの再取得を避ける）
- ディスク: 60GB 以上

## 接続

Ollama の API は認証を持たないため、ポート 11434 は外部に公開せず SSH トンネルで接続する。

```bash
ssh -N -L 11434:127.0.0.1:11434 <ユーザー>@<ホスト> -p <SSHポート>
```

```bash
python3 client/chat.py -p "自己紹介して"
```

```bash
python3 client/chat.py
```

OpenAI 互換 API（`http://127.0.0.1:11434/v1`）も使える。モデル名は `MODEL_ALIAS`（既定 `qwen4-local`）。

RunPod の HTTP プロキシ URL でポートを公開すると、URL を知る第三者が認証なしで利用できる点に注意。

## 設定項目

| 変数 | 既定値 | 内容 |
|---|---|---|
| `OLLAMA_MODEL` | `huihui_ai/Qwen4-abliterated:latest` | 取得するモデルのタグ |
| `MODEL_ALIAS` | `qwen4-local` | API で使う別名 |
| `NUM_CTX` | `8192` | コンテキスト長（512 以上） |
| `SYSTEM_PROMPT` | なし | システムプロンプト |
| `REQUIRE_GPU` | `1` | GPU がなければ起動中止（`0` で CPU 続行） |
| `MIN_VRAM_MB` | `24000` | これ未満で警告 |
| `PULL_RETRIES` | `3` | モデル取得の試行回数 |
| `READY_TIMEOUT` | `60` | サーバー応答待ちの秒数 |
| `WARMUP` | `1` | 起動時にモデルを VRAM へ読み込む |
| `OLLAMA_KEEP_ALIVE` | `30m` | モデルを VRAM に保持する時間 |

終了コード: 2=設定不正、3=GPU なし、4=サーバー起動失敗、5=モデル取得失敗、6=モデル登録失敗。

## テストと SBOM

```bash
pip install -r requirements-dev.txt
```

```bash
python3 -m pytest
```

```bash
python3 scripts/generate_sbom.py
```

詳細は `docs/testing.md` を参照。
