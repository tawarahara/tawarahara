# RunPod 設定手順書

RunPod の契約（アカウント作成）後、Qwen4 を動かして手元の PC から使うまでの手順。

- 対象: `ghcr.io/tawarahara/tawarahara` イメージ（このリポジトリから自動ビルド）
- 所要時間: 初回 40〜60 分（うちモデル取得が 10〜30 分）
- 画面の項目名は RunPod 側の変更で変わることがある。2026-12 時点の公式ドキュメントに基づく

## 0. 事前に用意するもの

| 項目 | 内容 |
|---|---|
| RunPod アカウント | 作成済みであること |
| 支払い方法 | クレジットカード（前払いで残高を追加する方式） |
| 手元の PC | `ssh` と Python 3.10 以上が使えること |
| GitHub アカウント | このリポジトリの所有者（イメージの公開設定に使う） |

## 1. コンテナイメージを用意する（初回のみ）

1. GitHub のリポジトリ画面で **Actions** → **docker-image** → **Run workflow** を選び、ブランチ `claude/qwen4-ollama-docker`（マージ後は `master`）で実行する。
2. 完了（緑のチェック）を待つ。`ghcr.io/tawarahara/tawarahara:latest` が登録される。
3. GitHub のプロフィール → **Packages** → `tawarahara` → **Package settings** → **Change visibility** で **Public** にする。

Public にしない場合は、RunPod の **Settings** → **Container Registry Auth** に GitHub のユーザー名と、`read:packages` 権限を付けた個人アクセストークンを登録し、手順 4 でその認証情報を選ぶ。

版を固定したい場合は、`v0.1.0` のようなタグを push すると `ghcr.io/tawarahara/tawarahara:0.1.0` が登録される。

## 2. 残高を追加する

1. RunPod の **Billing** を開く。
2. 残高を追加する。目安は 10〜25 USD（48GB 級 GPU を数時間〜十数時間使える程度。単価は手順 4 の画面で確認）。
3. 自動チャージは、使いすぎを避けるため最初は無効のままにする。

## 3. SSH 公開鍵を登録する

Pod の起動前に登録する。起動後に登録した鍵は、その Pod には反映されない。

1. 手元の PC に鍵がなければ作成する。

```bash
ssh-keygen -t ed25519 -f ~/.ssh/runpod_ed25519
```

2. 公開鍵を表示してコピーする。

```bash
cat ~/.ssh/runpod_ed25519.pub
```

3. RunPod の **Settings** → **SSH Public Keys** に貼り付けて保存する。

## 4. テンプレートを作成する

**Pods** → **Templates** → **New Template** で次のとおり設定する。

| 項目 | 設定値 | 理由 |
|---|---|---|
| Template Name | `qwen4-ollama` | 任意 |
| Container Image | `ghcr.io/tawarahara/tawarahara:latest` | 手順 1 のイメージ |
| Container Disk | `20` GB | イメージと一時ファイル用。Pod 停止時に消える |
| Volume Disk | `60` GB | モデル保存用。Pod 停止後も残る |
| Volume Mount Path | `/workspace` | 起動スクリプトがここにモデルを保存する |
| Expose HTTP Ports | 空欄 | API を認証なしで公開しないため |
| Expose TCP Ports | `22` | SSH 接続用 |
| Environment Variables | 下表 | 既定値でよければ不要 |

環境変数（必要なものだけ）:

| 変数 | 例 | 内容 |
|---|---|---|
| `OLLAMA_MODEL` | `huihui_ai/Qwen4-abliterated:latest` | 取得するモデル。VRAM に合わせて量子化タグを指定 |
| `NUM_CTX` | `8192` | コンテキスト長 |
| `SYSTEM_PROMPT` | `日本語で答える` | システムプロンプト |

`PUBLIC_KEY` は RunPod が手順 3 の鍵を自動で設定するため、入力しない。

## 5. Pod を起動する

1. **Pods** → **Deploy** を開く。
2. GPU を選ぶ。VRAM 48GB 級（L40S、RTX A6000、A40 のいずれか）を 1 枚。
3. テンプレートに `qwen4-ollama` を選ぶ。
4. 料金区分は **On-Demand** を選ぶ（Spot は途中で停止されることがある）。
5. 1 時間あたりの料金を確認して **Deploy** を押す。

## 6. 起動を確認する

1. Pod の **Logs** → **Container Logs** を開く。
2. 次の順にログが出ることを確認する。

| ログ | 意味 |
|---|---|
| `GPU: NVIDIA L40S (46068 MiB)` | GPU を検出 |
| `モデル保存先: /workspace/ollama` | 永続ボリュームを使用 |
| `SSH サーバーを起動（公開鍵認証のみ）` | SSH 接続が可能 |
| `モデル取得 1/3: ...` | モデルを取得中（10〜30 分） |
| `準備完了: model=qwen4-local ...` | 利用可能 |

`ERROR` が出て Pod が再起動を繰り返す場合は、末尾の「困ったとき」を参照する。

## 7. 手元の PC から接続する

1. Pod の **Connect** を開き、**SSH over exposed TCP** に表示される IP アドレスとポート番号を控える。ポート番号は Pod ごとに変わる。
2. 手元の PC で SSH トンネルを張る（このターミナルは開いたままにする）。

```bash
ssh -N -L 11434:127.0.0.1:11434 root@<IPアドレス> -p <ポート番号> -i ~/.ssh/runpod_ed25519
```

3. 別のターミナルで動作を確認する。

```bash
python3 client/chat.py --list
```

```bash
python3 client/chat.py -p "自己紹介して"
```

4. 対話モードで使う。

```bash
python3 client/chat.py
```

他のアプリから使う場合の接続先は `http://127.0.0.1:11434`（OpenAI 互換は `http://127.0.0.1:11434/v1`）、モデル名は `qwen4-local`。

実機テスト（T-25〜T-27）はこの状態で実施する。手順は `docs/test-procedure.md` を参照。

## 8. 使い終わったら

| 操作 | GPU 料金 | ボリューム料金 | モデル | 次回の起動 |
|---|---|---|---|---|
| **Stop** | 止まる | かかり続ける | 残る | 数分（再取得なし） |
| **Terminate** | 止まる | 止まる | 消える | 再取得に 10〜30 分 |

- 翌日以降も使うなら **Stop**、しばらく使わないなら **Terminate**。
- Stop した Pod を再開すると、SSH のポート番号が変わることがある。手順 7 をやり直す。
- 終了後に **Billing** で課金が止まっていることを確認する。

## 困ったとき

| 症状 | 原因 | 対処 |
|---|---|---|
| ログに `ERROR: GPU を検出できない` | GPU なしの Pod を選んだ | GPU 付きで起動し直す |
| `ERROR: モデル取得に失敗` | モデル名の誤り、ボリューム容量不足 | `OLLAMA_MODEL` を確認。Volume Disk を増やす |
| `WARN: VRAM 合計 ... 未満` | GPU の VRAM が小さい | 48GB 級に変えるか、小さい量子化タグを指定 |
| SSH で `Permission denied (publickey)` | 鍵の登録が Pod 起動より後、または `-i` の鍵が違う | 手順 3 を確認し、Pod を Terminate して作り直す |
| SSH で `Connection refused` | Expose TCP Ports に 22 がない、または起動途中 | テンプレートを確認。ログで SSH サーバーの起動を確認 |
| `chat.py` で「接続できない」 | SSH トンネルが切れている | 手順 7 の 2 をやり直す |
| イメージを取得できない | パッケージが Private | 手順 1 の 3 を確認 |
| 応答が極端に遅い | モデルが VRAM に収まらず CPU を併用 | `docs/test-procedure.md` の T-27 で確認。量子化タグを小さくする |

## 出典

- https://docs.runpod.io/pods/templates/create-custom-template
- https://docs.runpod.io/pods/configuration/use-ssh
- https://docs.runpod.io/pods/configuration/connect-to-ide
