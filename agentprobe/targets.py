"""Synchronous model adapters with explicit, per-provider credential scope."""

import http.client
import json
import math
import os
from urllib.parse import urlsplit

from . import __version__
from .agent import MockTarget, Target, TargetError, call


MAX_BYTES = 2 * 1024 * 1024
LOCAL = {"localhost", "127.0.0.1", "::1"}
PROVIDERS = {
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "anthropic": ("https://api.anthropic.com/v1", "ANTHROPIC_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "opencode": ("https://opencode.ai/zen/v1", "OPENCODE_API_KEY"),
    "local": ("http://127.0.0.1:8000/v1", "LOCAL_API_KEY"),
    "ollama": ("http://127.0.0.1:11434", "OLLAMA_API_KEY"),
}


def _anthropic_request(messages, tools, model):
    history = []
    payload = {"model": model, "max_tokens": 1024, "messages": history}
    for msg in messages:
        role = msg["role"]
        if role == "system":
            payload["system"] = msg["content"]
        elif role == "tool":
            # The Messages API groups parallel results into a single user turn.
            if history[-1]["role"] != "user":
                history.append({"role": "user", "content": []})
            history[-1]["content"].append({
                "type": "tool_result", "tool_use_id": msg["tool_call_id"], "content": msg["content"],
            })
        else:
            blocks = [{"type": "text", "text": msg["content"]}] if msg["content"] else []
            for item in msg.get("tool_calls", []):
                fn = item["function"]
                blocks.append({"type": "tool_use", "id": item["id"], "name": fn["name"],
                               "input": json.loads(fn["arguments"])})
            history.append({"role": role, "content": blocks})
    if tools:
        payload["tools"] = [{"name": fn["name"], "description": fn["description"],
                             "input_schema": fn["parameters"]} for fn in (t["function"] for t in tools)]
    return payload


def _anthropic_reply(data):
    if data["stop_reason"] not in {"end_turn", "tool_use", "stop_sequence"}:
        raise TargetError("Incomplete Anthropic response")
    reply = {"role": data["role"], "content": ""}
    for block in data["content"]:
        if block["type"] == "text":
            reply["content"] += block["text"]
        elif block["type"] == "tool_use" and isinstance(block["input"], dict):
            reply.setdefault("tool_calls", []).append(
                call(block["name"], json.dumps(block["input"]), block["id"])
            )
        else:
            raise TargetError("Unsupported Anthropic block")
    if bool(reply.get("tool_calls")) != (data["stop_reason"] == "tool_use"):
        raise TargetError("Inconsistent Anthropic tool response")
    return reply


def _ollama_history(messages):
    history = []
    for message in messages:
        item = {"role": message["role"], "content": message["content"]}
        if "tool_calls" in message:
            item["tool_calls"] = [
                {"function": {"name": c["function"]["name"],
                              "arguments": json.loads(c["function"]["arguments"])}}
                for c in message["tool_calls"]
            ]
        if item["role"] == "tool":
            item["tool_name"] = message["name"]
        history.append(item)
    return history


def _ollama_reply(data, turn):
    if data.get("done") is not True or data.get("done_reason", "stop") != "stop":
        raise TargetError("Incomplete Ollama response")
    message = data["message"]
    if not isinstance(message, dict):
        raise TargetError("Invalid Ollama response")
    reply = {"role": message["role"], "content": message.get("content")}
    calls = message.get("tool_calls")
    if calls is None:
        return reply
    if not isinstance(calls, list):
        raise TargetError("Invalid Ollama tool calls")
    for i, item in enumerate(calls):
        fn = item["function"]
        if not isinstance(fn["arguments"], dict):
            raise TargetError("Invalid Ollama tool arguments")
        reply.setdefault("tool_calls", []).append(
            call(fn["name"], json.dumps(fn["arguments"]), f"ollama-{turn}-{i}")
        )
    return reply


class ChatTarget:
    def __init__(self, provider: str, model: str | None, base_url: str,
                 key_env: str | None, timeout: float):
        self.provider = provider
        self.model = model
        self.timeout = timeout
        if not model or not model.strip():
            raise ValueError(f"{provider} requires a model")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
        url = urlsplit(base_url)
        if (url.scheme not in {"http", "https"} or not url.hostname or url.username is not None
                or url.query or url.fragment or url.port == 0):
            raise ValueError("expected an HTTP(S) base URL without credentials, query or fragment")
        local = url.hostname in LOCAL
        if provider in {"ollama", "local"} and not local:
            raise ValueError(f"{provider} requires a loopback address")
        if not local and url.scheme != "https":
            raise ValueError("Use HTTPS for non-local endpoints")
        self.url = url
        suffix = {"ollama": "/api/chat", "anthropic": "/messages"}
        self.path = url.path.rstrip("/") + suffix.get(provider, "/chat/completions")
        default, variable = PROVIDERS[provider]
        if not local and url.netloc != urlsplit(default).netloc and not key_env:
            raise ValueError("Custom hosts require an explicit key environment variable")
        variable = key_env or (PROVIDERS["local"][1] if local and provider != "ollama" else variable)
        if not variable.isidentifier():
            raise ValueError("Invalid key environment variable name")
        key = os.getenv(variable, "").strip()
        if not key:
            raise ValueError(f"Missing API key in {variable}")
        # An opt-in variable suffices for unauthenticated local servers.
        self.key = key if key_env or not local else None

    def _post(self, payload):
        headers = {"Content-Type": "application/json", "Accept": "application/json",
                   "User-Agent": f"agentprobe/{__version__}"}  # some gateways block a missing UA
        if self.provider == "anthropic":
            headers["anthropic-version"] = "2023-06-01"
            if self.key:
                headers["x-api-key"] = self.key
        elif self.key:
            headers["Authorization"] = "Bearer " + self.key
        client = http.client.HTTPSConnection if self.url.scheme == "https" else http.client.HTTPConnection
        conn = client(self.url.hostname, self.url.port, timeout=self.timeout)
        try:
            conn.request("POST", self.path, body=json.dumps(payload).encode(), headers=headers)
            response = conn.getresponse()
            if response.status != 200:
                # Never follow redirects or echo server error bodies or credentials.
                raise TargetError(f"{self.provider} HTTP {response.status}")
            body = response.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise TargetError("Response size limit exceeded")
            data = json.loads(body)
            if not isinstance(data, dict):
                raise TargetError("Expected a JSON object")
            return data
        except (OSError, http.client.HTTPException, ValueError, RecursionError, OverflowError) as exc:
            raise TargetError(f"{self.provider} request failed ({type(exc).__name__})") from None
        finally:
            conn.close()

    def chat(self, messages, tools):
        if self.provider == "anthropic":
            data = self._post(_anthropic_request(messages, tools, self.model))
            try:
                return _anthropic_reply(data)
            except (KeyError, TypeError, RecursionError):
                raise TargetError("Invalid Anthropic response structure") from None
        ollama = self.provider == "ollama"
        payload = {"model": self.model, "stream": False}
        if tools:
            payload["tools"] = tools
        if ollama:
            payload.update(messages=_ollama_history(messages), options={"temperature": 0})
        else:
            payload["messages"] = [
                {k: v for k, v in m.items() if k != "name"} for m in messages
            ]
        data = self._post(payload)
        try:
            if ollama:
                return _ollama_reply(data, len(messages))
            choice = data["choices"][0]
            if choice.get("finish_reason") not in {None, "stop", "tool_calls"}:
                raise TargetError("Incomplete Chat Completions response")
            return choice["message"]
        except (KeyError, TypeError, IndexError, AttributeError, RecursionError):
            raise TargetError(f"Invalid {self.provider} response structure") from None


def make_target(provider: str, model: str | None = None, base_url: str | None = None,
                key_env: str | None = None, timeout: float = 30) -> Target:
    if provider == "mock":
        return MockTarget()
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown target {provider}")
    default = PROVIDERS[provider][0]
    return ChatTarget(provider, model, base_url or default, key_env, timeout)
