"""T-25〜T-27: 実機結合テスト（レンタル GPU 上で実行）

使用方法: OLLAMA_BASE_URL=http://127.0.0.1:11434 pytest -m integration
"""
import json
import os
import urllib.request

import chat
import pytest

BASE = os.environ.get("OLLAMA_BASE_URL")
MODEL = os.environ.get("MODEL_ALIAS", "qwen4-local")
pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not BASE, reason="OLLAMA_BASE_URL が未設定")]


def get(path):
    with urllib.request.urlopen(BASE.rstrip("/") + path, timeout=10) as r:
        return json.load(r)


def test_t25_model_registered():
    """T-25 API が応答し、別名モデルが登録されている"""
    assert get("/api/version")["version"]
    assert any(n.split(":")[0] == MODEL for n in chat.list_models(BASE))


def test_t26_generates_text():
    """T-26 実際に文章を生成できる"""
    msgs = [{"role": "user", "content": "1+1の答えを数字だけで答えて"}]
    reply = "".join(chat.stream_chat(BASE, chat.build_payload(MODEL, msgs)))
    assert reply.strip()


def test_t27_runs_on_gpu():
    """T-27 モデルが GPU（VRAM）に載っている"""
    test_t26_generates_text()
    loaded = [m for m in get("/api/ps")["models"] if m["name"].split(":")[0] == MODEL]
    assert loaded and loaded[0]["size_vram"] > 0
