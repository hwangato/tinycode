"""
TinyCode - LLM Providers
Supports OpenAI-compatible APIs and Google Gemini.
"""

import json
import uuid
import threading
from dataclasses import dataclass, field
from abc import ABC, abstractmethod
from typing import Callable, Optional

import httpx


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class LLMResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    interrupted: bool = False

    @property
    def has_tool_calls(self) -> bool:
        return len(self.tool_calls) > 0


class CancelFlag:
    """Thread-safe cancellation flag for streaming."""
    def __init__(self):
        self._event = threading.Event()

    def cancel(self):
        self._event.set()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()


class Provider(ABC):
    """Base class for LLM providers."""

    @abstractmethod
    def chat(
        self,
        messages: list[dict],
        tools: list[dict],
        system: str = "",
        on_text: Optional[Callable[[str], None]] = None,
        cancel: Optional[CancelFlag] = None,
    ) -> LLMResponse:
        ...


# ── OpenAI Compatible ─────────────────────────────────────────


class OpenAIProvider(Provider):
    """Works with any OpenAI-compatible API (OpenAI, DeepSeek, Together, vLLM, etc.)."""

    def __init__(self, api_key: str, base_url: str, model: str):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model

    def _convert_messages(self, messages: list[dict], system: str) -> list[dict]:
        result = []
        if system:
            result.append({"role": "system", "content": system})

        for msg in messages:
            role = msg["role"]
            if role == "user":
                result.append({"role": "user", "content": msg["content"]})
            elif role == "assistant":
                entry = {"role": "assistant"}
                entry["content"] = msg.get("content") or None
                if msg.get("tool_calls"):
                    entry["tool_calls"] = [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                            },
                        }
                        for tc in msg["tool_calls"]
                    ]
                result.append(entry)
            elif role == "tool":
                result.append({
                    "role": "tool",
                    "tool_call_id": msg["tool_call_id"],
                    "content": msg["content"],
                })
        return result

    def _convert_tools(self, tools: list[dict]) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t["description"],
                    "parameters": t["parameters"],
                },
            }
            for t in tools
        ]

    def chat(self, messages, tools, system="", on_text=None, cancel=None):
        msgs = self._convert_messages(messages, system)
        oai_tools = self._convert_tools(tools) if tools else None

        body = {
            "model": self.model,
            "messages": msgs,
            "max_tokens": 8192,
            "stream": True,
        }
        if oai_tools:
            body["tools"] = oai_tools

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        text = ""
        tool_calls_data: dict[int, dict] = {}
        interrupted = False

        with httpx.Client(timeout=180) as client:
            with client.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                json=body,
                headers=headers,
            ) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if cancel and cancel.is_cancelled:
                        interrupted = True
                        break
                    if not line.startswith("data: "):
                        continue
                    payload = line[6:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        chunk = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    choices = chunk.get("choices", [])
                    if not choices:
                        continue
                    delta = choices[0].get("delta", {})

                    if delta.get("content"):
                        text += delta["content"]
                        if on_text:
                            on_text(delta["content"])

                    for tc in delta.get("tool_calls", []):
                        idx = tc.get("index", 0)
                        if idx not in tool_calls_data:
                            tool_calls_data[idx] = {"id": "", "name": "", "arguments": ""}
                        if tc.get("id"):
                            tool_calls_data[idx]["id"] = tc["id"]
                        fn = tc.get("function", {})
                        if fn.get("name"):
                            tool_calls_data[idx]["name"] = fn["name"]
                        if fn.get("arguments"):
                            tool_calls_data[idx]["arguments"] += fn["arguments"]

        result_tcs = []
        if not interrupted:
            for idx in sorted(tool_calls_data):
                tc = tool_calls_data[idx]
                try:
                    args = json.loads(tc["arguments"]) if tc["arguments"] else {}
                except json.JSONDecodeError:
                    args = {}
                result_tcs.append(ToolCall(
                    id=tc["id"] or f"call_{uuid.uuid4().hex[:8]}",
                    name=tc["name"],
                    arguments=args,
                ))

        return LLMResponse(text=text, tool_calls=result_tcs, interrupted=interrupted)


# ── Google Gemini ──────────────────────────────────────────────


class GeminiProvider(Provider):
    """Google Gemini API with function calling."""

    def __init__(self, api_key: str, model: str, base_url: str = None):
        self.api_key = api_key
        self.model = model
        self.base_url = (base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")

    def _convert_messages(self, messages: list[dict], system: str) -> dict:
        contents = []
        i = 0
        while i < len(messages):
            msg = messages[i]
            role = msg["role"]

            if role == "user":
                contents.append({"role": "user", "parts": [{"text": msg["content"]}]})
            elif role == "assistant":
                parts = []
                if msg.get("content"):
                    parts.append({"text": msg["content"]})
                for tc in msg.get("tool_calls", []):
                    parts.append({
                        "functionCall": {
                            "name": tc.name,
                            "args": tc.arguments,
                        }
                    })
                if parts:
                    contents.append({"role": "model", "parts": parts})
            elif role == "tool":
                fn_parts = []
                while i < len(messages) and messages[i]["role"] == "tool":
                    m = messages[i]
                    fn_parts.append({
                        "functionResponse": {
                            "name": m["name"],
                            "response": {"result": m["content"]},
                        }
                    })
                    i += 1
                contents.append({"role": "user", "parts": fn_parts})
                continue

            i += 1

        body = {"contents": contents}
        if system:
            body["system_instruction"] = {"parts": [{"text": system}]}
        return body

    def _convert_tools(self, tools: list[dict]) -> list[dict]:
        declarations = []
        for t in tools:
            decl = {"name": t["name"], "description": t["description"]}
            params = dict(t["parameters"])
            if not params.get("required"):
                params.pop("required", None)
            decl["parameters"] = params
            declarations.append(decl)
        return [{"functionDeclarations": declarations}]

    def chat(self, messages, tools, system="", on_text=None, cancel=None):
        body = self._convert_messages(messages, system)
        if tools:
            body["tools"] = self._convert_tools(tools)

        url = f"{self.base_url}/models/{self.model}:streamGenerateContent?alt=sse&key={self.api_key}"

        text = ""
        tool_calls = []
        interrupted = False

        with httpx.Client(timeout=180) as client:
            with client.stream("POST", url, json=body) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if cancel and cancel.is_cancelled:
                        interrupted = True
                        break
                    if not line.startswith("data: "):
                        continue
                    try:
                        data = json.loads(line[6:])
                    except json.JSONDecodeError:
                        continue
                    candidates = data.get("candidates", [])
                    if not candidates:
                        continue
                    parts = candidates[0].get("content", {}).get("parts", [])
                    for part in parts:
                        if "text" in part:
                            text += part["text"]
                            if on_text:
                                on_text(part["text"])
                        if "functionCall" in part:
                            fc = part["functionCall"]
                            tool_calls.append(ToolCall(
                                id=f"call_{uuid.uuid4().hex[:8]}",
                                name=fc["name"],
                                arguments=fc.get("args", {}),
                            ))

        if interrupted:
            tool_calls = []

        return LLMResponse(text=text, tool_calls=tool_calls, interrupted=interrupted)


# ── Factory ────────────────────────────────────────────────────

def create_provider(provider: str, api_key: str, model: str,
                    base_url: str = None) -> Provider:
    if provider == "gemini":
        return GeminiProvider(api_key=api_key, model=model, base_url=base_url)
    else:
        url = base_url or "https://api.openai.com/v1"
        return OpenAIProvider(api_key=api_key, base_url=url, model=model)
