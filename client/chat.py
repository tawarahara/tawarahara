#!/usr/bin/env python3
"""Ollama API 用のチャットクライアント（標準ライブラリのみ）。

使用例:
  python3 client/chat.py -p "こんにちは"      # 1 回だけ質問
  python3 client/chat.py                      # 対話モード（/exit で終了）
  python3 client/chat.py --list               # 登録モデルの一覧
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Iterator

DEFAULT_BASE_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen4-local"


class OllamaError(RuntimeError):
    """サーバーに接続できない、またはエラー応答を受けた。"""


def _open(base_url: str, path: str, payload: dict | None, timeout: float):
    url = base_url.rstrip("/") + path
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        try:
            body = json.loads(body).get("error", body)
        except ValueError:
            pass
        raise OllamaError(f"HTTP {e.code}: {body}") from e
    except (urllib.error.URLError, OSError) as e:
        raise OllamaError(f"{url} に接続できない: {e}") from e


def list_models(base_url: str, timeout: float = 10) -> list[str]:
    with _open(base_url, "/api/tags", None, timeout) as res:
        return [m["name"] for m in json.load(res).get("models", [])]


def build_payload(model: str, messages: list[dict], num_ctx: int | None = None) -> dict:
    payload: dict = {"model": model, "messages": messages, "stream": True}
    if num_ctx is not None:
        payload["options"] = {"num_ctx": num_ctx}
    return payload


def stream_chat(base_url: str, payload: dict, timeout: float = 600) -> Iterator[str]:
    """/api/chat の NDJSON ストリームから本文の断片を順に返す。"""
    with _open(base_url, "/api/chat", payload, timeout) as res:
        for line in res:
            line = line.strip()
            if not line:
                continue
            chunk = json.loads(line)
            if "error" in chunk:
                raise OllamaError(chunk["error"])
            text = chunk.get("message", {}).get("content", "")
            if text:
                yield text
            if chunk.get("done"):
                return


def ask(base_url: str, model: str, messages: list[dict], num_ctx: int | None, out=None) -> str:
    out = out or sys.stdout
    parts = []
    for text in stream_chat(base_url, build_payload(model, messages, num_ctx)):
        parts.append(text)
        out.write(text)
        out.flush()
    out.write("\n")
    return "".join(parts)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Ollama チャットクライアント")
    p.add_argument("--base-url", default=os.environ.get("OLLAMA_BASE_URL", DEFAULT_BASE_URL))
    p.add_argument("--model", default=os.environ.get("MODEL_ALIAS", DEFAULT_MODEL))
    p.add_argument("--system", help="システムプロンプト")
    p.add_argument("--num-ctx", type=int)
    p.add_argument("-p", "--prompt", help="1 回だけ質問して終了")
    p.add_argument("--list", action="store_true", help="モデル一覧を表示")
    args = p.parse_args(argv)

    try:
        if args.list:
            print("\n".join(list_models(args.base_url)))
            return 0
        messages = [{"role": "system", "content": args.system}] if args.system else []
        if args.prompt is not None:
            messages.append({"role": "user", "content": args.prompt})
            ask(args.base_url, args.model, messages, args.num_ctx)
            return 0
        while True:
            try:
                line = input("> ").strip()
            except EOFError:
                return 0
            if line in ("/exit", "/quit"):
                return 0
            if not line:
                continue
            messages.append({"role": "user", "content": line})
            reply = ask(args.base_url, args.model, messages, args.num_ctx)
            messages.append({"role": "assistant", "content": reply})
    except OllamaError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
