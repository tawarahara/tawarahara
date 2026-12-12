"""テスト用の Ollama API 代替サーバー（/api/tags, /api/chat）。"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class MockOllama:
    def __init__(self, models=("qwen4-local",), reply=("こん", "にちは")):
        self.models, self.reply, self.requests = list(models), list(reply), []
        mock = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, code, obj):
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/api/tags":
                    self._json(200, {"models": [{"name": m} for m in mock.models]})
                else:
                    self._json(404, {"error": "not found"})

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                mock.requests.append((self.path, payload))
                if self.path != "/api/chat":
                    return self._json(404, {"error": "not found"})
                if payload["model"] not in mock.models:
                    return self._json(404, {"error": f"model '{payload['model']}' not found"})
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.end_headers()
                for part in mock.reply:
                    self.wfile.write(json.dumps({"message": {"role": "assistant", "content": part}, "done": False}).encode() + b"\n")
                self.wfile.write(json.dumps({"message": {"role": "assistant", "content": ""}, "done": True}).encode() + b"\n")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
