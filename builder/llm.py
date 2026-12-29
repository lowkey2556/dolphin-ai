"""LLMProvider implementations. Ollama runs the local model; tests use FakeProvider.

Ollama's structured output (the "format" field on /api/chat) constrains the
model to the JSON Schema we pass, so a small model like Qwen2.5 7B still
returns parseable JSON. It can still return JSON that fails our validators;
the builder's validate-and-retry loop handles that.
"""

import json
import os
import urllib.error
import urllib.request

DEFAULT_URL = "http://localhost:11434"
DEFAULT_MODEL = "qwen2.5:7b"
NUM_CTX = 8192


class LLMError(RuntimeError):
    """The model could not be reached or did not return a JSON object."""


class OllamaProvider:
    def __init__(self, url: str | None = None, model: str | None = None, timeout_s: float = 600,
                 options: dict | None = None, keep_alive: str | None = None,
                 think: bool | None = None):
        self.url = (url or os.environ.get("DOLPHIN_OLLAMA_URL") or DEFAULT_URL).rstrip("/")
        self.model = model or os.environ.get("DOLPHIN_OLLAMA_MODEL") or DEFAULT_MODEL
        self.options = options or {}
        self.keep_alive = keep_alive   # how long Ollama keeps the model in memory; None is its default
        self.think = think             # False stops a reasoning model from thinking first, which is slow
        self.timeout_s = timeout_s   # CPU-only machines are slow: a 7B draft can take minutes

    def complete_json(self, prompt: str, schema: dict) -> dict:
        body = {"model": self.model, "stream": False, "format": schema,
                "messages": [{"role": "user", "content": prompt}],
                # num_ctx: Ollama's default context is 4096 tokens on smaller GPUs and it trims
                # silently. The builder prompt with its worked example is about 4000 tokens and a
                # full draft about 2000 more, so 8192 leaves room. Qwen2.5 supports 32k.
                "options": {"temperature": 0, "num_ctx": NUM_CTX, **self.options}}
        if self.keep_alive:
            body["keep_alive"] = self.keep_alive
        if self.think is not None:
            body["think"] = self.think
        req = urllib.request.Request(f"{self.url}/api/chat", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                reply = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            raise LLMError(f"Ollama returned HTTP {exc.code}: {exc.read()[:300].decode(errors='replace')}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise LLMError(f"Cannot reach Ollama at {self.url}: {exc}. The builder needs the local model running.") from exc
        except json.JSONDecodeError as exc:
            raise LLMError("Ollama sent a reply that is not JSON") from exc
        return parse_json_object((reply.get("message") or {}).get("content", ""))


def parse_json_object(text: str) -> dict:
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError) as exc:
        raise LLMError(f"Model output is not JSON: {str(text)[:200]!r}") from exc
    if not isinstance(data, dict):
        raise LLMError("Model output is JSON but not an object")
    return data


class FakeProvider:
    """Returns canned replies in order and records every prompt (tests and offline demos)."""

    def __init__(self, replies: list[dict | Exception]):
        self.replies = list(replies)
        self.calls: list[tuple[str, dict]] = []

    def complete_json(self, prompt: str, schema: dict) -> dict:
        self.calls.append((prompt, schema))
        if not self.replies:
            raise LLMError("FakeProvider has no replies left")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply
