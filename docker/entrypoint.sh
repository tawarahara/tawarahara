#!/usr/bin/env bash
# Ollama サーバーを起動し、モデルを取得・登録して待機する。
# 終了コード: 2=設定不正 3=GPUなし 4=サーバー起動失敗 5=モデル取得失敗 6=モデル登録失敗
set -Eeuo pipefail

OLLAMA_MODEL="${OLLAMA_MODEL:-huihui_ai/Qwen4-abliterated:latest}"
MODEL_ALIAS="${MODEL_ALIAS:-qwen4-local}"
NUM_CTX="${NUM_CTX:-8192}"
SYSTEM_PROMPT="${SYSTEM_PROMPT:-}"
REQUIRE_GPU="${REQUIRE_GPU:-1}"
MIN_VRAM_MB="${MIN_VRAM_MB:-24000}"
PULL_RETRIES="${PULL_RETRIES:-3}"
PULL_BACKOFF_SEC="${PULL_BACKOFF_SEC:-10}"
READY_TIMEOUT="${READY_TIMEOUT:-60}"
READY_INTERVAL="${READY_INTERVAL:-1}"
WARMUP="${WARMUP:-1}"
READY_FILE="${READY_FILE:-/tmp/ollama-ready}"
MODELFILE_PATH="${MODELFILE_PATH:-/tmp/Modelfile}"
PUBLIC_KEY="${PUBLIC_KEY:-}"
WORKSPACE_DIR="${WORKSPACE_DIR:-/workspace}"
SSHD_PID=""
SERVER_PID=""

log() { printf '[entrypoint] %s\n' "$*" >&2; }
die() { local code=$1; shift; log "ERROR: $*"; stop_server; exit "$code"; }

stop_server() {
  rm -f "$READY_FILE"
  if [ -n "$SERVER_PID" ] && kill -0 "$SERVER_PID" 2>/dev/null; then
    kill -TERM "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
  fi
  if [ -n "$SSHD_PID" ]; then kill -TERM "$SSHD_PID" 2>/dev/null || true; fi
}

is_uint() { [[ "$1" =~ ^[0-9]+$ ]]; }

validate_config() {
  [[ "$OLLAMA_MODEL" =~ ^[A-Za-z0-9._/-]+(:[A-Za-z0-9._-]+)?$ ]] || die 2 "OLLAMA_MODEL が不正: '$OLLAMA_MODEL'"
  [[ "$MODEL_ALIAS" =~ ^[A-Za-z0-9._-]+$ ]] || die 2 "MODEL_ALIAS が不正: '$MODEL_ALIAS'"
  is_uint "$NUM_CTX" && [ "$NUM_CTX" -ge 512 ] || die 2 "NUM_CTX は 512 以上の整数: '$NUM_CTX'"
  is_uint "$PULL_RETRIES" && [ "$PULL_RETRIES" -ge 1 ] || die 2 "PULL_RETRIES は 1 以上の整数: '$PULL_RETRIES'"
  is_uint "$READY_TIMEOUT" || die 2 "READY_TIMEOUT は整数: '$READY_TIMEOUT'"
  is_uint "$MIN_VRAM_MB" || die 2 "MIN_VRAM_MB は整数: '$MIN_VRAM_MB'"
  [[ "$REQUIRE_GPU" =~ ^[01]$ ]] || die 2 "REQUIRE_GPU は 0 か 1: '$REQUIRE_GPU'"
  [[ "$WARMUP" =~ ^[01]$ ]] || die 2 "WARMUP は 0 か 1: '$WARMUP'"
  [[ "$SYSTEM_PROMPT" != *'"""'* ]] || die 2 'SYSTEM_PROMPT に """ は使えない'
}

check_gpu() {
  local out total=0 name mem
  if out=$(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits 2>/dev/null) && [ -n "$out" ]; then
    while IFS=, read -r name mem; do
      mem="${mem//[^0-9]/}"
      total=$((total + ${mem:-0}))
      log "GPU: ${name} (${mem:-?} MiB)"
    done <<<"$out"
    if [ "$total" -lt "$MIN_VRAM_MB" ]; then
      log "WARN: VRAM 合計 ${total} MiB は目安 ${MIN_VRAM_MB} MiB 未満。小さい量子化タグを検討"
    fi
  elif [ "$REQUIRE_GPU" = 1 ]; then
    die 3 "GPU を検出できない（nvidia-smi 失敗）。CPU で続行するなら REQUIRE_GPU=0"
  else
    log "WARN: GPU を検出できない。CPU で続行"
  fi
}

# RunPod: 永続ボリューム（/workspace）にモデルを保存する
select_model_dir() {
  if [ -z "${OLLAMA_MODELS:-}" ] && [ -n "${RUNPOD_POD_ID:-}" ] && [ -d "$WORKSPACE_DIR" ]; then
    export OLLAMA_MODELS="$WORKSPACE_DIR/ollama"
    mkdir -p "$OLLAMA_MODELS"
    log "モデル保存先: $OLLAMA_MODELS"
  fi
}

# PUBLIC_KEY が渡されたら公開鍵認証のみの SSH サーバーを起動する（失敗しても続行）
start_sshd() {
  [ -n "$PUBLIC_KEY" ] || return 0
  if mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh" \
    && printf '%s\n' "$PUBLIC_KEY" >"$HOME/.ssh/authorized_keys" && chmod 600 "$HOME/.ssh/authorized_keys" \
    && ssh-keygen -A >/dev/null 2>&1; then
    "${SSHD_BIN:-/usr/sbin/sshd}" -D -e -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no &
    SSHD_PID=$!
    log "SSH サーバーを起動（公開鍵認証のみ）"
  else
    log "WARN: SSH サーバーの準備に失敗。SSH 接続は使えない"
  fi
}

start_server() {
  ollama serve &
  SERVER_PID=$!
  local deadline=$((SECONDS + READY_TIMEOUT))
  while :; do
    kill -0 "$SERVER_PID" 2>/dev/null || { SERVER_PID=""; die 4 "ollama serve が終了した"; }
    ollama list >/dev/null 2>&1 && break
    [ "$SECONDS" -lt "$deadline" ] || die 4 "サーバーが ${READY_TIMEOUT} 秒以内に応答しない"
    sleep "$READY_INTERVAL"
  done
  log "サーバー応答を確認"
}

pull_model() {
  if ollama show "$OLLAMA_MODEL" >/dev/null 2>&1; then
    log "モデルは取得済み: $OLLAMA_MODEL"
    return
  fi
  local i
  for ((i = 1; i <= PULL_RETRIES; i++)); do
    log "モデル取得 ${i}/${PULL_RETRIES}: $OLLAMA_MODEL"
    ollama pull "$OLLAMA_MODEL" && return
    [ "$i" -lt "$PULL_RETRIES" ] && sleep "$PULL_BACKOFF_SEC"
  done
  die 5 "モデル取得に失敗: $OLLAMA_MODEL"
}

create_alias() {
  {
    printf 'FROM %s\n' "$OLLAMA_MODEL"
    printf 'PARAMETER num_ctx %s\n' "$NUM_CTX"
    [ -z "$SYSTEM_PROMPT" ] || printf 'SYSTEM """%s"""\n' "$SYSTEM_PROMPT"
  } >"$MODELFILE_PATH"
  ollama create "$MODEL_ALIAS" -f "$MODELFILE_PATH" || die 6 "モデル登録に失敗: $MODEL_ALIAS"
  log "モデルを登録: $MODEL_ALIAS (num_ctx=$NUM_CTX)"
}

warmup() {
  [ "$WARMUP" = 1 ] || return 0
  # 空のプロンプトで実行するとモデルが読み込まれる
  ollama run "$MODEL_ALIAS" "" >/dev/null 2>&1 || log "WARN: ウォームアップに失敗（初回リクエスト時に読み込まれる）"
}

on_signal() { log "停止シグナルを受信"; stop_server; exit 0; }
trap on_signal TERM INT

rm -f "$READY_FILE"
validate_config
check_gpu
select_model_dir
start_sshd
start_server
pull_model
create_alias
warmup
touch "$READY_FILE"
log "準備完了: model=$MODEL_ALIAS host=${OLLAMA_HOST:-127.0.0.1:11434}"

rc=0
wait "$SERVER_PID" || rc=$?
rm -f "$READY_FILE"
log "ollama serve が終了 (code=$rc)"
exit "$rc"
