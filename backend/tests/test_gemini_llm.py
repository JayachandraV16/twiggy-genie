import asyncio
import json
import logging

import httpx2
import pytest

from app.agent.gemini_llm import BASE, PLACEHOLDER_SIGNATURE, GeminiLLM
from app.agent.types import LLMError, ToolCall, ToolResult, assistant_msg, tool_msg, user_msg

KEY = "AIza_SECRET123"
MODEL = "gemini-3.1-flash-lite"
SPECS = [{"name": "view_cart", "description": "Show the cart", "input_schema": {"type": "object", "properties": {}}}]


def make(handler, model=MODEL, **kw):
    return GeminiLLM(KEY, model, client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)), **kw)


def reply(parts, **extra):
    return httpx2.Response(200, json={"candidates": [{"content": {"role": "model", "parts": parts}, **extra}]})


def gen(llm, messages=None, tools=None, system="SYS"):
    return asyncio.run(llm.generate(messages or [user_msg("hi")], SPECS if tools is None else tools, system))


def sent(model=MODEL, messages=None, tools=None):
    seen = {}

    def handler(request):
        seen["url"], seen["key"], seen["body"] = str(request.url), request.headers["x-goog-api-key"], json.loads(request.content)
        seen["query"] = request.url.query
        return reply([{"text": "ok"}])
    gen(make(handler, model), messages, tools)
    return seen


# ---- the request ----------------------------------------------------------------------------

def test_request_shape():
    seen = sent()
    assert seen["url"].startswith(f"{BASE}/{MODEL}:generateContent")
    assert seen["key"] == KEY and KEY not in seen["url"]  # the key is in a header, never in the URL
    body = seen["body"]
    assert body["systemInstruction"] == {"parts": [{"text": "SYS"}]}
    assert body["contents"] == [{"role": "user", "parts": [{"text": "hi"}]}]
    assert body["tools"] == [{"functionDeclarations": [{
        "name": "view_cart", "description": "Show the cart", "parametersJsonSchema": {"type": "object", "properties": {}}}]}]
    assert body["toolConfig"] == {"functionCallingConfig": {"mode": "AUTO"}}


def test_no_tools_means_no_tools_keys():
    body = sent(tools=[])["body"]
    assert "tools" not in body and "toolConfig" not in body


def test_results_of_one_step_are_grouped_into_one_user_turn_in_order():
    calls = [ToolCall("a", "view_cart", {}), ToolCall("b", "get_menu", {"restaurant_id": "R1"})]
    history = [user_msg("go"), assistant_msg(None, calls),
               tool_msg(calls[0], ToolResult(True, {"items": []})), tool_msg(calls[1], ToolResult(False, text="no such restaurant")),
               assistant_msg("done", []), user_msg("again")]
    contents = sent(messages=history)["body"]["contents"]
    assert [c["role"] for c in contents] == ["user", "model", "user", "model", "user"]
    results = contents[2]["parts"]
    assert results == [{"functionResponse": {"name": "view_cart", "response": {"items": []}}},
                       {"functionResponse": {"name": "get_menu", "response": {"error": "no such restaurant"}}}]
    assert all("_tool_results" not in c for c in contents)


def test_gemini_raw_parts_are_replayed_exactly():
    raw_parts = [{"functionCall": {"name": "view_cart", "args": {}}, "thoughtSignature": "SIG123"}]
    call = ToolCall("call_0", "view_cart", {})
    history = [user_msg("cart"), assistant_msg(None, [call], {"provider": "gemini", "model": MODEL, "parts": raw_parts}),
               tool_msg(call, ToolResult(True, {"items": []}))]
    assert sent(messages=history)["body"]["contents"][1] == {"role": "model", "parts": raw_parts}


def test_a_call_from_another_model_gets_a_placeholder_signature_on_gemini_3():
    call = ToolCall("x", "view_cart", {})
    history = [user_msg("cart"), assistant_msg("Looking", [call, ToolCall("y", "view_cart", {})]), tool_msg(call, ToolResult(True, {}))]
    parts = sent(messages=history)["body"]["contents"][1]["parts"]
    assert parts[0] == {"text": "Looking"}
    assert parts[1]["thoughtSignature"] == PLACEHOLDER_SIGNATURE and "thoughtSignature" not in parts[2]  # first call only


def test_no_placeholder_signature_for_gemini_2_5():
    call = ToolCall("x", "view_cart", {})
    history = [user_msg("cart"), assistant_msg(None, [call]), tool_msg(call, ToolResult(True, {}))]
    parts = sent(model="gemini-2.5-flash-lite", messages=history)["body"]["contents"][1]["parts"]
    assert "thoughtSignature" not in parts[0]


def test_raw_from_another_provider_is_not_replayed():
    call = ToolCall("x", "view_cart", {})
    history = [user_msg("c"), assistant_msg(None, [call], {"provider": "other", "parts": [{"text": "NOPE"}]}), tool_msg(call, ToolResult(True, {}))]
    assert "NOPE" not in json.dumps(sent(messages=history)["body"])


def test_a_tool_result_that_is_not_an_object_is_wrapped():
    call = ToolCall("x", "view_cart", {})
    history = [user_msg("c"), assistant_msg(None, [call]), tool_msg(call, ToolResult(True, {"a": 1}))]
    history[2]["content"] = "[1, 2]"
    assert sent(messages=history)["body"]["contents"][2]["parts"][0]["functionResponse"]["response"] == {"result": [1, 2]}
    history[2]["content"] = "plain text"
    assert sent(messages=history)["body"]["contents"][2]["parts"][0]["functionResponse"]["response"] == {"result": "plain text"}


# ---- the reply ------------------------------------------------------------------------------

def test_text_reply():
    r = gen(make(lambda req: reply([{"text": "Hello "}, {"text": "there"}])))
    assert r.text == "Hello there" and r.tool_calls == [] and r.provider == "gemini"


def test_tool_call_reply_keeps_the_raw_parts():
    parts = [{"functionCall": {"name": "view_cart", "args": {"a": 1}}, "thoughtSignature": "SIG"}]
    r = gen(make(lambda req: reply(parts)))
    assert r.text is None and [(c.name, c.args) for c in r.tool_calls] == [("view_cart", {"a": 1})]
    assert r.tool_calls[0].id == "call_0" and r.raw == {"provider": "gemini", "model": MODEL, "parts": parts}


def test_gemini_call_id_is_used_when_present():
    r = gen(make(lambda req: reply([{"functionCall": {"id": "g-7", "name": "view_cart", "args": {}}}])))
    assert r.tool_calls[0].id == "g-7"


def test_a_call_without_args_is_an_empty_object():
    r = gen(make(lambda req: reply([{"functionCall": {"name": "view_cart"}}])))
    assert r.tool_calls[0].args == {}


def test_thinking_summaries_are_not_shown():
    r = gen(make(lambda req: reply([{"text": "secret reasoning", "thought": True}, {"text": "Answer"}])))
    assert r.text == "Answer"


def test_text_and_two_calls_together():
    r = gen(make(lambda req: reply([{"text": "Checking"}, {"functionCall": {"name": "view_cart", "args": {}}},
                                    {"functionCall": {"name": "view_cart", "args": {}}}])))
    assert r.text == "Checking" and [c.id for c in r.tool_calls] == ["call_0", "call_1"]


# ---- failures -------------------------------------------------------------------------------

def failing(handler):
    with pytest.raises(LLMError) as info:
        gen(make(handler))
    assert KEY not in str(info.value) and KEY not in repr(info.value)
    return str(info.value)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 429, 500, 503])
def test_http_errors_become_llm_error_without_the_key(status):
    assert f"HTTP {status}" in failing(lambda r: httpx2.Response(status, text=f"bad key {KEY}"))


def test_a_safe_status_is_kept_and_free_text_is_dropped():
    body = {"error": {"code": 429, "message": f"quota for {KEY}", "status": "RESOURCE_EXHAUSTED"}}
    assert failing(lambda r: httpx2.Response(429, json=body)) == "gemini: HTTP 429 (RESOURCE_EXHAUSTED)"


def test_an_unsafe_status_is_dropped():
    assert failing(lambda r: httpx2.Response(500, json={"error": {"status": f"oops {KEY}"}})) == "gemini: HTTP 500"


def test_timeout_and_network_error():
    def slow(request):
        raise httpx2.ReadTimeout("slow", request=request)

    def down(request):
        raise httpx2.ConnectError(f"cannot connect {KEY}", request=request)
    assert failing(slow) == "gemini: timeout (ReadTimeout)"
    assert failing(down).startswith("gemini: network error")


@pytest.mark.parametrize("response", [
    httpx2.Response(200, text="not json"),
    httpx2.Response(200, json=[]),
    httpx2.Response(200, json={}),
    httpx2.Response(200, json={"candidates": []}),
    httpx2.Response(200, json={"candidates": [{}]}),
    httpx2.Response(200, json={"candidates": [{"content": {"parts": []}}]}),
    httpx2.Response(200, json={"candidates": [{"content": {"parts": "text"}}]}),
    httpx2.Response(200, json={"candidates": [{"content": {"parts": ["x"]}}]}),
    httpx2.Response(200, json={"candidates": [{"content": {"parts": [{"text": "  "}]}}]}),
    httpx2.Response(200, json={"candidates": [{"finishReason": "SAFETY"}]}),
    httpx2.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}, "candidates": [{"content": {"parts": [{"text": "hi"}]}}]}),
])
def test_invalid_blocked_or_empty_responses(response):
    failing(lambda r: response)


@pytest.mark.parametrize("call", [
    {"name": "", "args": {}}, {"args": {}}, {"name": "view_cart", "args": [1]}, {"name": "view_cart", "args": "x"}, "text",
])
def test_invalid_tool_calls(call):
    failing(lambda r: reply([{"functionCall": call}]))


def test_missing_key_or_model_sends_nothing():
    def handler(request):
        raise AssertionError("no request should be sent")
    for key, model in (("", MODEL), (KEY, "")):
        llm = GeminiLLM(key, model, client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))
        with pytest.raises(LLMError, match="not set"):
            gen(llm)


def test_key_is_not_in_repr_or_logs(caplog):
    caplog.set_level(logging.DEBUG)
    llm = make(lambda r: reply([{"text": "hi"}]))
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
        gen(GeminiLLM("", "m"))
    assert info.value.retryable is False


# ---- the fallback chain switches between Gemini models --------------------------------------

def test_the_reply_records_which_model_answered_and_keeps_it_with_the_raw_parts():
    parts = [{"functionCall": {"name": "view_cart", "args": {}}, "thoughtSignature": "SIG"}]
    r = gen(make(lambda req: reply(parts)))
    assert r.model == MODEL and r.raw["model"] == MODEL


def test_raw_parts_of_another_gemini_model_are_not_replayed():
    """Signatures belong to the model that made them. A different model gets the placeholder instead."""
    raw_parts = [{"functionCall": {"name": "view_cart", "args": {}}, "thoughtSignature": "SIG_OF_OTHER_MODEL"}]
    call = ToolCall("c1", "view_cart", {})
    history = [user_msg("cart"), assistant_msg(None, [call], {"provider": "gemini", "model": "gemini-3.5-flash-lite", "parts": raw_parts}),
               tool_msg(call, ToolResult(True, data={"items": []}))]
    body = sent(model=MODEL, messages=history)["body"]
    model_turn = body["contents"][1]["parts"][0]
    assert model_turn["thoughtSignature"] == PLACEHOLDER_SIGNATURE and "SIG_OF_OTHER_MODEL" not in json.dumps(body)


def test_raw_parts_without_a_recorded_model_are_not_replayed_either():
    raw_parts = [{"functionCall": {"name": "view_cart", "args": {}}, "thoughtSignature": "OLD"}]
    call = ToolCall("c1", "view_cart", {})
    history = [user_msg("cart"), assistant_msg(None, [call], {"provider": "gemini", "parts": raw_parts}),
               tool_msg(call, ToolResult(True, data={}))]
    assert "OLD" not in json.dumps(sent(messages=history)["body"])
