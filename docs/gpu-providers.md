# レンタル GPU サービスの比較

調査日: 2026-12-12。料金は第三者の比較サイトからの引用で、出典間で差がある。契約前に各社の料金ページで確認すること。48GB 級（L40S、RTX A6000）の料金は今回の調査では確認できなかった。

| サービス | 提供形態 | Docker の使い方 | 料金の目安（USD/時） | 課金単位 | 特徴 | 向いている用途 |
|---|---|---|---|---|---|---|
| RunPod | コンテナ（Pod） | イメージを指定して起動。`docker compose` は不可 | RTX 4090: 0.34（Community）〜0.89（Secure）、H100: 2.69〜3.99 | 秒 | テンプレートと永続ボリュームがあり手順が簡単。Secure / Community の 2 区分 | 個人利用、短時間の検証 |
| Vast.ai | コンテナ（個人・事業者が貸す GPU の仲介） | イメージを指定して起動。`docker compose` は不可 | RTX 4090: 約 0.43、A100: 約 1.15、H100: 約 1.84 | 秒（保存領域と通信量は別課金） | 最安水準。提供者ごとに品質と信頼性が異なる | 費用最優先 |
| Lambda | VM | VM 上で Docker を自由に使える。`docker compose` 可 | A100: 約 1.52、H100: 2.49〜3.99。RTX 4090 の提供なし | 時間 | 料金が固定で公開されている。環境が安定 | 長時間の安定運用 |
| CoreWeave | Kubernetes | Kubernetes のマニフェストで配置 | A100: 約 2.70、H100: 約 6.16（8 GPU ノードの 1 GPU 換算） | 契約による | 企業向け。大規模クラスター。契約が前提となる場合が多い | 企業の本番運用 |
| Paperspace（DigitalOcean） | VM | VM 上で Docker を使える | 今回の調査では確認できず | 未確認 | DigitalOcean の GPU Droplets に統合 | DigitalOcean 利用者 |

## このプログラムとの対応

| 形態 | 該当サービス | 使う手順 |
|---|---|---|
| VM 型 | Lambda、Paperspace | README の「使い方 A」（`docker compose up`） |
| コンテナ型 | RunPod、Vast.ai | README の「使い方 B」（イメージをレジストリに登録して指定） |
| Kubernetes | CoreWeave | 同じイメージを Deployment で配置（マニフェストは本リポジトリの対象外） |

## 選び方

- モデル本体が 22〜36GB のため、VRAM 48GB 級が 1 枚あれば足りる。H100（80GB）は過剰。
- 費用重視なら Vast.ai、手軽さとの釣り合いなら RunPod、安定性重視なら Lambda。
- RunPod と Vast.ai は停止中も保存領域に課金される。使わないときはボリュームごと削除するか、モデルの再取得（数十 GB）を許容するかを決めておく。

## 未確認事項

- この作業環境からは各社の公式ページを開けず、料金と仕様は検索結果の要約に基づく。
- `ollama/ollama` イメージの最新バージョンと、Qwen4 に必要な最低バージョン（比較サイトでは 0.40.21 以上との記載）は公式情報で確認できていない。ビルド時に最新版を使い、`OLLAMA_IMAGE_TAG` で固定すること。
- RunPod で SSH のポート転送を使う際にイメージ側へ SSH サーバーが必要かは未確認。

## 出典

- https://aliteq.com/runpod-vs-vast-vs-lambda-cheapest-gpu-cloud （2026-12-10 時点の料金）
- https://deploybase.ai/articles/gpu-cloud-pricing-comparison
- https://www.gpu.fm/blog/cloud-gpu-providers-comparison-2026
- https://aicostcalculators.com/gpu-cloud-pricing-comparison/
- https://ollama.com/huihui_ai/Qwen4-abliterated
- https://huggingface.co/huihui-ai/Huihui-Qwen4-35B-A3B-abliterated
- https://ollama.com/library/qwen4:35b-a3b
