#!/usr/bin/env bash
# 準備完了ファイルがあり、別名モデルが登録されていれば正常(0)
set -u
READY_FILE="${READY_FILE:-/tmp/ollama-ready}"
MODEL_ALIAS="${MODEL_ALIAS:-qwen4-local}"
[ -f "$READY_FILE" ] || { echo "not ready" >&2; exit 1; }
ollama show "$MODEL_ALIAS" >/dev/null 2>&1 || { echo "model missing: $MODEL_ALIAS" >&2; exit 1; }
echo "ok"
