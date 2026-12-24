import asyncio
import json
import logging

import httpx2
import pytest

from app.agent.groq_llm import URL, GroqLLM
from app.agent.types import LLMError, assistant_msg, tool_msg, user_msg, ToolCall, ToolResult

KEY = "gsk_SECRET123"
MODEL = "openai/gpt-oss-120b"
SPECS = [{"name": "view_cart", "description": "Show the cart", "input_schema": {"type": "object", "properties": {}}}]


def make(handler, **kw):
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    return GroqLLM(KEY, MODEL, client=client, **kw)


def ok(message):
    return httpx2.Response(200, json={"choices": [{"message": message}]})


def gen(llm, messages=None, tools=None, system="SYS"):
    return asyncio.run(llm.generate(messages or [user_msg("hi")], SPECS if tools is None else tools, system))


# ---- the request we send --------------------------------------------------------------------

def test_request_shape():
    seen = {}

    def handler(request):
        seen["url"], seen["auth"], seen["body"] = str(request.url), request.headers["authorization"], json.loads(request.content)
        return ok({"content": "hello"})

    gen(make(handler))
    assert seen["url"] == URL and seen["auth"] == f"Bearer {KEY}"
    body = seen["body"]
    assert body["model"] == MODEL and body["tool_choice"] == "auto"
    assert body["messages"][0] == {"role": "system", "content": "SYS"}
    assert body["messages"][1] == {"role": "user", "content": "hi"}
    assert body["tools"] == [{"type": "function", "function": {
        "name": "view_cart", "description": "Show the cart", "parameters": {"type": "object", "properties": {}}}}]


def test_no_tools_means_no_tools_key():
    seen = {}
    gen(make(lambda r: (seen.update(body=json.loads(r.content)), ok({"content": "x"}))[1]), tools=[])
    assert "tools" not in seen["body"] and "tool_choice" not in seen["body"]


def test_history_with_tool_calls_is_converted():
    call = ToolCall("call_1", "view_cart", {"a": 1})
    history = [user_msg("cart?"), assistant_msg(None, [call]), tool_msg(call, ToolResult(True, {"items": []})),
               assistant_msg("It is empty", []), user_msg("thanks")]
    seen = {}
    gen(make(lambda r: (seen.update(body=json.loads(r.content)), ok({"content": "x"}))[1]), messages=history)
    m = seen["body"]["messages"]
    assert [x["role"] for x in m] == ["system", "user", "assistant", "tool", "assistant", "user"]
    assert m[2]["content"] == "" and m[2]["tool_calls"] == [
        {"id": "call_1", "type": "function", "function": {"name": "view_cart", "arguments": '{"a": 1}'}}]
    assert m[3] == {"role": "tool", "tool_call_id": "call_1", "name": "view_cart", "content": '{"items": []}'}
    assert "tool_calls" not in m[4]


# ---- the reply we read ----------------------------------------------------------------------

def test_text_reply():
    reply = gen(make(lambda r: ok({"content": "  Hello there  "})))
    assert reply.text == "Hello there" and reply.tool_calls == [] and reply.provider == "groq"


def test_tool_call_reply():
    message = {"content": None, "tool_calls": [{"id": "call_9", "type": "function", "function": {
        "name": "view_cart", "arguments": '{"x": 2}'}}]}
    reply = gen(make(lambda r: ok(message)))
    assert reply.text is None
    assert [(c.id, c.name, c.args) for c in reply.tool_calls] == [("call_9", "view_cart", {"x": 2})]


def test_text_and_two_tool_calls_together():
    message = {"content": "Looking", "tool_calls": [
        {"id": "a", "function": {"name": "view_cart", "arguments": "{}"}},
        {"id": "b", "function": {"name": "view_cart", "arguments": ""}}]}
    reply = gen(make(lambda r: ok(message)))
    assert reply.text == "Looking" and [c.id for c in reply.tool_calls] == ["a", "b"] and reply.tool_calls[1].args == {}


def test_missing_tool_call_id_gets_one():
    message = {"tool_calls": [{"function": {"name": "view_cart", "arguments": "{}"}}]}
    assert gen(make(lambda r: ok(message))).tool_calls[0].id == "call_0"


# ---- failures -------------------------------------------------------------------------------

def failing(handler):
    with pytest.raises(LLMError) as info:
        gen(make(handler))
    assert KEY not in str(info.value) and KEY not in repr(info.value)
    return str(info.value)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 429, 500, 503])
def test_http_errors_become_llm_error_without_the_key(status):
    text = failing(lambda r: httpx2.Response(status, text=f"bad key {KEY}"))
    assert f"HTTP {status}" in text


def test_a_safe_error_code_is_kept_and_free_text_is_dropped():
    body = {"error": {"message": f"your key {KEY} is wrong", "code": "invalid_api_key"}}
    text = failing(lambda r: httpx2.Response(401, json=body))
    assert text == "groq: HTTP 401 (invalid_api_key)"


def test_an_unsafe_error_code_is_dropped():
    body = {"error": {"code": f"oops {KEY}"}}
    assert failing(lambda r: httpx2.Response(500, json=body)) == "groq: HTTP 500"


def test_timeout():
    def handler(request):
        raise httpx2.ReadTimeout("slow", request=request)
    assert failing(handler) == "groq: timeout (ReadTimeout)"


def test_connection_error():
    def handler(request):
        raise httpx2.ConnectError(f"cannot connect with {KEY}", request=request)
    text = failing(handler)
    assert text.startswith("groq: network error")


@pytest.mark.parametrize("response", [
    httpx2.Response(200, text="not json at all"),
    httpx2.Response(200, json={}),
    httpx2.Response(200, json={"choices": []}),
    httpx2.Response(200, json={"choices": [{}]}),
    httpx2.Response(200, json={"choices": [{"message": "a string"}]}),
    httpx2.Response(200, json={"choices": [{"message": {"content": ""}}]}),
    httpx2.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": []}}]}),
])
def test_invalid_or_empty_responses(response):
    failing(lambda r: response)


@pytest.mark.parametrize("call", [
    {"id": "a", "function": {"name": "view_cart", "arguments": "{not json"}},
    {"id": "a", "function": {"name": "view_cart", "arguments": "[1, 2]"}},
    {"id": "a", "function": {"name": "", "arguments": "{}"}},
    {"id": "a", "function": {"arguments": "{}"}},
    {"id": "a"},
    "just a string",
])
def test_invalid_tool_calls(call):
    failing(lambda r: ok({"tool_calls": [call]}))


def test_missing_key_or_model_fails_without_a_request():
    def handler(request):
        raise AssertionError("no request should be sent")
    for key, model in (("", MODEL), (KEY, "")):
        llm = GroqLLM(key, model, client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))
        with pytest.raises(LLMError, match="not set"):
            gen(llm)


# ---- the key stays secret -------------------------------------------------------------------

def test_key_is_not_in_repr_or_logs(caplog):
    caplog.set_level(logging.DEBUG)
    llm = make(lambda r: ok({"content": "hi"}))
    assert KEY not in repr(llm) and KEY not in str(llm)
    gen(llm)
    assert KEY not in caplog.text


@pytest.mark.parametrize("status, retryable", [(400, False), (401, False), (403, False), (404, False), (429, False), (500, True), (503, True)])
def test_only_passing_http_problems_are_retryable(status, retryable):
    with pytest.raises(LLMError) as info:
        gen(make(lambda r: httpx2.Response(status, text="x")))
    assert info.value.retryable is retryable


def test_timeouts_and_network_errors_are_retryable():
    def slow(request):
        raise httpx2.ReadTimeout("slow", request=request)

    def down(request):
        raise httpx2.ConnectError("down", request=request)
    for handler in (slow, down):
        with pytest.raises(LLMError) as info:
            gen(make(handler))
        assert info.value.retryable is True


def test_a_broken_reply_is_retryable_but_a_missing_key_is_not():
    with pytest.raises(LLMError) as info:
        gen(make(lambda r: httpx2.Response(200, text="not json")))
    assert info.value.retryable is True
    with pytest.raises(LLMError) as info:
        gen(GroqLLM("", "m"))
    assert info.value.retryable is False
