# Qwen4（制約解除版）を Ollama で提供するイメージ
# ベースイメージのタグは再現性のためビルド時に固定することを推奨:
#   docker build --build-arg OLLAMA_IMAGE_TAG=<バージョン> -t <レジストリ>/qwen4-ollama:<タグ> .
ARG OLLAMA_IMAGE_TAG=latest
FROM ollama/ollama:${OLLAMA_IMAGE_TAG}

# RunPod などコンテナ型サービスで SSH 接続（ポート転送）を使うための SSH サーバー
RUN apt-get update \
    && apt-get install -y --no-install-recommends openssh-server \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /run/sshd

ENV OLLAMA_HOST=0.0.0.0:11434 \
    OLLAMA_MODEL=huihui_ai/Qwen4-abliterated:latest \
    MODEL_ALIAS=qwen4-local \
    NUM_CTX=8192 \
    REQUIRE_GPU=1 \
    OLLAMA_KEEP_ALIVE=30m

COPY --chmod=755 docker/entrypoint.sh /usr/local/bin/entrypoint.sh
COPY --chmod=755 docker/healthcheck.sh /usr/local/bin/healthcheck.sh

EXPOSE 11434 22
VOLUME ["/root/.ollama"]

# モデルの初回ダウンロード（数十GB）を見込んで start-period を長く取る
HEALTHCHECK --interval=30s --timeout=10s --start-period=60m --retries=3 \
    CMD ["/usr/local/bin/healthcheck.sh"]

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD []
