# tawarahara

ボイスレコーダなどの音声ファイルを、フォルダ単位で一括して文字起こしするプログラム。

## 採用したライブラリ

[faster-whisper](https://github.com/SYSTRAN/faster-whisper) (MIT) と OpenAI Whisper **large-v3** を使う。モデルは openai/whisper-large-v3 が Apache-2.0、実際に取得する CTranslate2 変換版 Systran/faster-whisper-large-v3 が MIT の表記。処理はすべて手元の計算機で行い、音声を外部に送信しない。

| 候補 | ライセンス | 対応言語 | 評価 |
|---|---|---|---|
| **Whisper large-v3 (faster-whisper)** | MIT / Apache-2.0 | 約 100 言語 | 採用。多言語・長時間録音・雑音のある録音に対応し、言語を自動判定できる |
| NVIDIA Canary-Qwen-2.5B | CC-BY-4.0 | 英語のみ | Open ASR Leaderboard の英語平均 WER は最良 (5.63) だが日本語に使えない |
| NVIDIA Parakeet TDT 0.6B v2 / v3 | CC-BY-4.0 | 英語 / 欧州 25 言語 | 英語 WER 6.05 / 6.32 で高速。日本語は別モデル (parakeet-tdt_ctc-0.6b-ja) |
| Qwen3-ASR-1.7B | Apache-2.0 | 日本語を含む多言語 | 開発元は Whisper large-v3 を上回ると報告。第三者による日本語の長時間録音での比較は未確認 |
| Kotoba-Whisper v2.2 | Apache-2.0 | 日本語 | large-v3 より高速。専門用語を含む会話では誤りが多いとの報告あり |
| ReazonSpeech K2 v2 | Apache-2.0 | 日本語 | 日本語専用で高速。固有名詞に弱いとの報告あり |

英語に限れば Whisper large-v3 (平均 WER 7.44) より精度の高い公開モデルがある。一方、日本語を含む多言語で、同一条件の第三者比較により large-v3 を一貫して上回ると確認できた公開モデルは見つからなかったため、large-v3 を既定とした。英語だけを扱う場合は他モデルの方が高精度になりうる。

出典: [Open ASR Leaderboard (arXiv 2510.06961)](https://arxiv.org/abs/2510.06961) / [Hugging Face の解説記事](https://huggingface.co/blog/open-asr-leaderboard) / [Qwen3-ASR Technical Report (arXiv 2601.21337)](https://arxiv.org/abs/2601.21337) / [クラスメソッドの日本語 ASR 比較](https://dev.classmethod.jp/articles/japanese-asr-l40s-fleurs-benchmark/) / [Kotoba-Whisper モデルカード](https://huggingface.co/kotoba-tech/kotoba-whisper-v1.0)

## 使い方

```bash
pip install -r requirements.txt
```

```bash
python transcribe_folder.py ./recordings --language ja
```

初回はモデル (約 3 GB) を Hugging Face Hub から取得する。出力は既定で `./recordings/transcripts/` に、音声 1 件につき次の 3 ファイルができる。

| ファイル | 内容 |
|---|---|
| `<音声ファイル名>.txt` | 本文のみ |
| `<音声ファイル名>.srt` | 時刻付き (字幕形式) |
| `<音声ファイル名>.json` | 言語、長さ、区間ごとの時刻と本文 |

対応形式: wav, mp3, m4a, wma, aac, flac, ogg, opus, amr, 3gp, aif, aiff, mp4, webm

| オプション | 既定 | 説明 |
|---|---|---|
| `-o, --output-dir` | `<入力>/transcripts` | 出力先 |
| `-l, --language` | 自動判定 | 言語コード (`ja`, `en` など)。分かっていれば指定した方が確実 |
| `-m, --model` | `large-v3` | モデル名またはローカルパス |
| `-f, --formats` | `txt,srt,json` | 出力形式 |
| `-r, --recursive` | 無効 | サブフォルダも処理 |
| `--overwrite` | 無効 | 出力済みのファイルも再処理 |
| `--device` | `auto` | `cpu` / `cuda` |
| `--compute-type` | `default` | `int8` にすると CPU で速くなるが精度は下がりうる |
| `--initial-prompt` | なし | 固有名詞や専門用語を含む手がかり文 |
| `--no-vad` | VAD 有効 | 無音区間の除去を無効化 |

出力済みのファイルは再実行時に飛ばすので、中断しても同じコマンドで続きから処理できる。終了コードは 0 (成功)、1 (一部失敗)、2 (フォルダ不在・引数誤り)、3 (モデル読み込み失敗)。

処理時間の実測: CPU 4 コアで 5 秒の音声に約 40 秒 (large-v3、モデル読み込み別)。長時間の録音には GPU を推奨する。

## 文書

- [docs/flowchart.html](docs/flowchart.html) — 処理のフローチャート
- [docs/TEST_SPEC.md](docs/TEST_SPEC.md) — テストの要件・仕様・使用方法・判定基準
- [sbom.cdx.json](sbom.cdx.json) — SBOM (CycloneDX 1.6)。`python tools/generate_sbom.py` で再生成

## 注意

`faster-whisper==1.2.1` は `av` 19 系で動かない (`av.open` が `metadata_errors` 引数を受け付けず `TypeError` になる) ので、`requirements.txt` で `av==18.1.1` に固定している。
