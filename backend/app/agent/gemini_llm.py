"""Gemini adapter (REST generateContent). Same job as the Groq adapter: our messages in, an LLMReply out.

Gemini 3 models return a "thought signature" with tool calls. It must go back unchanged, so we keep the
raw reply parts in the saved history (`raw`) and replay them, but only to the SAME model that made them.
A tool call that came from another provider or another Gemini model (the fallback chain switches models)
gets a placeholder signature instead. Any failure becomes an LLMError, and the
API key is never put in an error message.
"""
import json
import re

import httpx2

from app.agent.types import LLMError, LLMReply, ToolCall, clean_usage

BASE = "https://generativelanguage.googleapis.com/v1beta/models"
SAFE_CODE = re.compile(r"^[A-Za-z0-9_.\-]{1,50}$")
PLACEHOLDER_SIGNATURE = "skip_thought_signature_validator"  # Google's documented value for calls it did not make


class GeminiLLM:
    def __init__(self, api_key: str, model: str, client: httpx2.AsyncClient | None = None, timeout: float = 20.0):
        self._api_key = api_key  # private, and not in repr()
        self.model = model
        self._client = client
        self._timeout = timeout

    def __repr__(self) -> str:
        return f"GeminiLLM(model={self.model!r})"

    async def generate(self, messages: list, tools: list, system: str) -> LLMReply:
        if not self._api_key or not self.model:
            raise LLMError("gemini: API key or model is not set")
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": to_gemini_contents(messages, sign_placeholders=self.model.startswith("gemini-3"), model=self.model)}
        if tools:
            body["tools"] = [{"functionDeclarations": [to_gemini_tool(t) for t in tools]}]
            body["toolConfig"] = {"functionCallingConfig": {"mode": "AUTO"}}
        url = f"{BASE}/{self.model}:generateContent"
        headers = {"x-goog-api-key": self._api_key}
        try:
            if self._client is not None:
                response = await self._client.post(url, json=body, headers=headers, timeout=self._timeout)
            else:
                async with httpx2.AsyncClient() as client:
                    response = await client.post(url, json=body, headers=headers, timeout=self._timeout)
        except httpx2.TimeoutException as error:
            raise LLMError(f"gemini: timeout ({type(error).__name__})", retryable=True) from None
        except httpx2.HTTPError as error:
            raise LLMError(f"gemini: network error ({type(error).__name__})", retryable=True) from None
        if response.status_code != 200:
            raise LLMError(f"gemini: HTTP {response.status_code}{_error_code(response)}", retryable=response.status_code >= 500)
        reply = from_gemini_response(response)
        reply.model = self.model
        if reply.raw is not None:
            reply.raw["model"] = self.model  # so that only this model gets these signatures back
        return reply


def to_gemini_tool(spec: dict) -> dict:
    return {"name": spec["name"], "description": spec.get("description", ""), "parametersJsonSchema": spec["input_schema"]}


def to_gemini_contents(messages: list, sign_placeholders: bool, model: str | None = None) -> list:
    """`model` is the model that will read the history. Raw parts of another model are not replayed."""
    out = []
    for m in messages:
        role = m["role"]
        if role == "user":
            out.append({"role": "user", "parts": [{"text": m["text"]}]})
        elif role == "assistant":
            raw = m.get("raw")
            if raw and raw.get("provider") == "gemini" and raw.get("parts") and (model is None or raw.get("model") == model):
                parts = raw["parts"]  # exactly what Gemini sent, signatures included
            else:
                parts = []
                if m.get("text"):
                    parts.append({"text": m["text"]})
                for i, c in enumerate(m.get("tool_calls") or []):
                    part = {"functionCall": {"name": c["name"], "args": c["args"]}}
                    if sign_placeholders and i == 0:  # Gemini 3 wants a signature on the first call of a step
                        part["thoughtSignature"] = PLACEHOLDER_SIGNATURE
                    parts.append(part)
            if parts:
                out.append({"role": "model", "parts": parts})
        elif role == "tool":
            response_part = {"functionResponse": {"name": m["name"], "response": _response_object(m)}}
            if out and out[-1]["role"] == "user" and out[-1].get("_tool_results"):
                out[-1]["parts"].append(response_part)  # results of one step go together, in order
            else:
                out.append({"role": "user", "parts": [response_part], "_tool_results": True})
    for item in out:
        item.pop("_tool_results", None)
    return out


def _response_object(m: dict) -> dict:
    """Gemini wants an object. A good result is our JSON; an error becomes {"error": text}."""
    if m.get("is_error"):
        return {"error": m["content"]}
    try:
        value = json.loads(m["content"])
    except ValueError:
        return {"result": m["content"]}
    return value if isinstance(value, dict) else {"result": value}


def from_gemini_response(response: httpx2.Response) -> LLMReply:
    try:
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError
    except ValueError:
        raise LLMError("gemini: invalid response", retryable=True) from None
    if (data.get("promptFeedback") or {}).get("blockReason"):
        raise LLMError("gemini: the prompt was blocked")
    try:
        candidate = data["candidates"][0]
        parts = candidate.get("content", {}).get("parts") or []
    except (KeyError, IndexError, TypeError, AttributeError):
        raise LLMError("gemini: invalid response", retryable=True) from None
    if not isinstance(parts, list):
        raise LLMError("gemini: invalid response", retryable=True)
    texts, calls = [], []
    for part in parts:
        if not isinstance(part, dict):
            raise LLMError("gemini: invalid response", retryable=True)
        if part.get("thought"):  # a thinking summary, never shown to the user
            continue
        if "functionCall" in part:
            fc = part["functionCall"]
            name = fc.get("name") if isinstance(fc, dict) else None
            args = fc.get("args", {}) if isinstance(fc, dict) else None
            if not isinstance(name, str) or not name or not isinstance(args, dict):
                raise LLMError("gemini: invalid tool call", retryable=True)
            calls.append(ToolCall(id=str(fc.get("id") or f"call_{len(calls)}"), name=name, args=args))
        elif isinstance(part.get("text"), str):
            texts.append(part["text"])
    text = "".join(texts).strip() or None
    if text is None and not calls:
        reason = str(candidate.get("finishReason", ""))
        raise LLMError("gemini: empty reply" + (f" ({reason})" if SAFE_CODE.match(reason) else ""), retryable=True)
    meta = data.get("usageMetadata") if isinstance(data.get("usageMetadata"), dict) else {}
    answer, thinking = meta.get("candidatesTokenCount", 0), meta.get("thoughtsTokenCount", 0)  # both are billed as output
    output = answer + thinking if all(isinstance(n, int) and not isinstance(n, bool) for n in (answer, thinking)) else None
    usage = clean_usage(meta.get("promptTokenCount"), output)
    return LLMReply(text=text, tool_calls=calls, provider="gemini", raw={"provider": "gemini", "parts": parts}, usage=usage)


def _error_code(response: httpx2.Response) -> str:
    """A short status such as RESOURCE_EXHAUSTED, only if it looks safe. Never the whole body."""
    try:
        code = response.json()["error"].get("status")
    except (ValueError, KeyError, AttributeError, TypeError):
        return ""
    return f" ({code})" if isinstance(code, str) and SAFE_CODE.match(code) else ""
