"""Groq adapter. Groq speaks the OpenAI chat-completions format, so this is a plain HTTP call.

It turns our neutral messages into Groq's format and Groq's reply into an LLMReply.
Any failure becomes an LLMError. The API key is never put in an error message.
"""
import json
import re

import httpx2

from app.agent.types import LLMError, LLMReply, ToolCall, clean_usage

URL = "https://api.groq.com/openai/v1/chat/completions"
SAFE_CODE = re.compile(r"^[A-Za-z0-9_.\-]{1,50}$")


class GroqLLM:
    def __init__(self, api_key: str, model: str, client: httpx2.AsyncClient | None = None, timeout: float = 20.0):
        self._api_key = api_key  # private, and not in repr()
        self.model = model
        self._client = client
        self._timeout = timeout

    def __repr__(self) -> str:
        return f"GroqLLM(model={self.model!r})"

    async def generate(self, messages: list, tools: list, system: str) -> LLMReply:
        if not self._api_key or not self.model:
            raise LLMError("groq: API key or model is not set")
        body = {"model": self.model, "messages": to_groq_messages(messages, system)}
        if tools:
            body["tools"] = [to_groq_tool(t) for t in tools]
            body["tool_choice"] = "auto"
        headers = {"Authorization": f"Bearer {self._api_key}"}
        try:
            if self._client is not None:
                response = await self._client.post(URL, json=body, headers=headers, timeout=self._timeout)
            else:
                async with httpx2.AsyncClient() as client:
                    response = await client.post(URL, json=body, headers=headers, timeout=self._timeout)
        except httpx2.TimeoutException as error:
            raise LLMError(f"groq: timeout ({type(error).__name__})", retryable=True) from None
        except httpx2.HTTPError as error:
            raise LLMError(f"groq: network error ({type(error).__name__})", retryable=True) from None
        if response.status_code != 200:
            raise LLMError(f"groq: HTTP {response.status_code}{_error_code(response)}", retryable=response.status_code >= 500)
        reply = from_groq_response(response)
        reply.model = self.model
        return reply


def to_groq_tool(spec: dict) -> dict:
    return {"type": "function", "function": {
        "name": spec["name"], "description": spec.get("description", ""), "parameters": spec["input_schema"]}}


def to_groq_messages(messages: list, system: str) -> list:
    out = [{"role": "system", "content": system}]
    for m in messages:
        if m["role"] == "user":
            out.append({"role": "user", "content": m["text"]})
        elif m["role"] == "assistant":
            item = {"role": "assistant", "content": m.get("text") or ""}
            if m.get("tool_calls"):
                item["tool_calls"] = [
                    {"id": c["id"], "type": "function",
                     "function": {"name": c["name"], "arguments": json.dumps(c["args"])}}
                    for c in m["tool_calls"]]
            out.append(item)
        elif m["role"] == "tool":
            out.append({"role": "tool", "tool_call_id": m["call_id"], "name": m["name"], "content": m["content"]})
    return out


def from_groq_response(response: httpx2.Response) -> LLMReply:
    try:
        message = response.json()["choices"][0]["message"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise LLMError("groq: invalid response", retryable=True) from None
    if not isinstance(message, dict):
        raise LLMError("groq: invalid response", retryable=True)
    text = message.get("content")
    text = text.strip() if isinstance(text, str) and text.strip() else None
    calls = []
    for i, raw in enumerate(message.get("tool_calls") or []):
        try:
            function = raw["function"]
            name = function["name"]
            args = json.loads(function.get("arguments") or "{}")
        except (KeyError, TypeError, ValueError):
            raise LLMError("groq: invalid tool call", retryable=True) from None
        if not isinstance(name, str) or not name or not isinstance(args, dict):
            raise LLMError("groq: invalid tool call", retryable=True)
        calls.append(ToolCall(id=str(raw.get("id") or f"call_{i}"), name=name, args=args))
    if text is None and not calls:
        raise LLMError("groq: empty reply", retryable=True)
    meta = response.json().get("usage")
    meta = meta if isinstance(meta, dict) else {}
    return LLMReply(text=text, tool_calls=calls, provider="groq",
                    usage=clean_usage(meta.get("prompt_tokens"), meta.get("completion_tokens")))


def _error_code(response: httpx2.Response) -> str:
    """A short error code from the body, only if it looks safe. Never the whole body."""
    try:
        error = response.json()["error"]
        code = error.get("code") or error.get("type")
    except (ValueError, KeyError, AttributeError, TypeError):
        return ""
    return f" ({code})" if isinstance(code, str) and SAFE_CODE.match(code) else ""
