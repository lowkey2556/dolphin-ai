"""OllamaProvider against a local fake HTTP server; no real model needed."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from builder.llm import FakeProvider, LLMError, OllamaProvider
from contracts.interfaces import LLMProvider


class FakeOllama(BaseHTTPRequestHandler):
    reply: dict | str = {}
    status = 200
    seen: list = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOllama.seen.append((self.path, body))
        out = self.reply if isinstance(self.reply, str) else json.dumps(self.reply)
        self.send_response(self.status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(out.encode())

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    FakeOllama.seen, FakeOllama.status = [], 200
    srv = HTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


SCHEMA = {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}


def test_sends_schema_as_structured_output_and_parses_reply(server):
    FakeOllama.reply = {"message": {"role": "assistant", "content": '{"name": "ESE helper"}'}}
    p = OllamaProvider(url=server, model="qwen2.5:7b")
    assert p.complete_json("make an agent", SCHEMA) == {"name": "ESE helper"}
    path, body = FakeOllama.seen[0]
    assert path == "/api/chat" and body["model"] == "qwen2.5:7b" and body["stream"] is False
    assert body["format"] == SCHEMA and body["options"]["temperature"] == 0
    assert body["options"]["num_ctx"] >= 8192          # prompt + worked example + draft must fit
    assert body["messages"] == [{"role": "user", "content": "make an agent"}]


@pytest.mark.parametrize("content", ["not json", "[1, 2]", ""])
def test_non_object_output_raises(server, content):
    FakeOllama.reply = {"message": {"content": content}}
    with pytest.raises(LLMError):
        OllamaProvider(url=server).complete_json("x", SCHEMA)


def test_http_error_raises(server):
    FakeOllama.status, FakeOllama.reply = 404, {"error": "model 'qwen2.5:7b' not found"}
    with pytest.raises(LLMError, match="HTTP 404.*not found"):
        OllamaProvider(url=server).complete_json("x", SCHEMA)


def test_small_model_settings_are_sent(server):
    FakeOllama.reply = {"message": {"content": "{}"}}
    OllamaProvider(url=server, options={"num_ctx": 2048}, keep_alive="1m", think=False).complete_json("x", SCHEMA)
    body = FakeOllama.seen[0][1]
    assert body["options"] == {"temperature": 0, "num_ctx": 2048} and body["keep_alive"] == "1m" and body["think"] is False


def test_unreachable_ollama_says_so():
    with pytest.raises(LLMError, match="Cannot reach Ollama"):
        OllamaProvider(url="http://127.0.0.1:9", timeout_s=2).complete_json("x", SCHEMA)


def test_env_settings(monkeypatch):
    monkeypatch.setenv("DOLPHIN_OLLAMA_URL", "http://gpu-box:11434/")
    monkeypatch.setenv("DOLPHIN_OLLAMA_MODEL", "qwen2.5:14b")
    p = OllamaProvider()
    assert (p.url, p.model) == ("http://gpu-box:11434", "qwen2.5:14b")


def test_providers_match_the_contract():
    def use(p: LLMProvider) -> dict:
        return p.complete_json("x", SCHEMA)
    assert use(FakeProvider([{"name": "a"}])) == {"name": "a"}
    with pytest.raises(LLMError):
        use(FakeProvider([]))
