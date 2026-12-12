"""T-14〜T-18: チャットクライアント client/chat.py"""
import io

import chat
import pytest


def test_t14_build_payload():
    """T-14 リクエスト本文の組み立て"""
    msgs = [{"role": "user", "content": "a"}]
    assert chat.build_payload("m", msgs) == {"model": "m", "messages": msgs, "stream": True}
    assert chat.build_payload("m", msgs, 4096)["options"] == {"num_ctx": 4096}


def test_t15_stream_chat(mock_ollama):
    """T-15 ストリーム応答を順に受け取り連結"""
    out = io.StringIO()
    reply = chat.ask(mock_ollama.url, "qwen4-local", [{"role": "user", "content": "やあ"}], None, out)
    assert reply == "こんにちは" and out.getvalue() == "こんにちは\n"
    path, payload = mock_ollama.requests[0]
    assert path == "/api/chat" and payload["messages"][0]["content"] == "やあ"


def test_t16_one_shot_cli(mock_ollama, capsys):
    """T-16 CLI: -p と --system、--list"""
    assert chat.main(["--base-url", mock_ollama.url, "--system", "S", "-p", "Q"]) == 0
    assert capsys.readouterr().out == "こんにちは\n"
    assert [m["role"] for m in mock_ollama.requests[0][1]["messages"]] == ["system", "user"]
    assert chat.main(["--base-url", mock_ollama.url, "--list"]) == 0
    assert capsys.readouterr().out.strip() == "qwen4-local"


def test_t17_interactive_keeps_history(mock_ollama, monkeypatch):
    """T-17 対話モード: 履歴を次の質問に含める、/exit で終了"""
    lines = iter(["1つ目", "", "2つ目", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(lines))
    assert chat.main(["--base-url", mock_ollama.url]) == 0
    assert len(mock_ollama.requests) == 2
    assert [m["role"] for m in mock_ollama.requests[1][1]["messages"]] == ["user", "assistant", "user"]


def test_t18_errors(mock_ollama, capsys):
    """T-18 エラー処理: 未登録モデルと接続不可で終了コード 1"""
    assert chat.main(["--base-url", mock_ollama.url, "--model", "none", "-p", "x"]) == 1
    assert "HTTP 404" in capsys.readouterr().err
    with pytest.raises(chat.OllamaError):
        chat.list_models("http://127.0.0.1:1", timeout=2)
    assert chat.main(["--base-url", "http://127.0.0.1:1", "-p", "x"]) == 1
