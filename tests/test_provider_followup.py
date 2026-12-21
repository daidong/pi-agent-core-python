"""Compatibility boundaries for the selective Pi 1.10 protocol update."""

import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from pi_python import *
from pi_python.providers import (
    AnthropicProvider,
    DeepSeekProvider,
    HTTPTransport,
    OpenAICodexProvider,
    OpenAICompletionsProvider,
    OpenAIProvider,
)
from test_cache_sessions import TOKEN, reply

CAPTURE = json.loads(
    (Path(__file__).resolve().parents[1] / "compat/cache-1.10.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("explicit", [True, False])
async def test_new_codex_catalog_url_for_direct_and_resolved_models(explicit):
    seen = []

    def respond(req):
        seen.append(str(req.url))
        return reply()

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        p = OpenAICodexProvider(api_key=TOKEN, transport=HTTPTransport(client))
        m = p.catalog.get(p.name, "gpt-6.2-sol")
        bot = Agent(provider=p, model=m if explicit else m.id)
        assert (await bot.prompt("go")).status == "completed"
    assert seen == ["https://chatgpt.com/backend-api/codex/responses"]


def test_codex_prompt_default_and_legacy_gateway():
    provider = OpenAICodexProvider(api_key=TOKEN)
    req = ModelRequest(
        [SystemMessage("policy"), UserMessage("one"), SystemMessage("update"), UserMessage("two")],
        model="gpt-6.1-sol",
    )
    body = provider.build_request(req)
    assert "instructions" not in body
    assert body["input"][0] == {"role": "developer", "content": "policy"}
    assert body["input"][2]["role"] == "developer"
    assert "update" in body["input"][2]["content"]
    custom = OpenAICodexProvider(base_url="https://chatgpt.com.example/codex", api_key=TOKEN)
    assert custom.build_request(req)["instructions"] == "policy"
    req.model_info = provider.model_info(req)
    req.model_info.compat["codexUseInstructions"] = True
    assert provider.build_request(req)["instructions"] == "policy"
    req.model_info.compat["codexUseInstructions"] = False
    assert "instructions" not in custom.build_request(req)


async def test_codex_effort_follows_replayed_history_not_provider_state():
    requests = []

    def respond(req):
        requests.append(json.loads(req.content))
        return reply()

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        p = OpenAICodexProvider(api_key=TOKEN, transport=HTTPTransport(client))
        model = "gpt-6.1-terra"
        history = [SystemMessage("policy")]
        for level, native in [
            ("high", "high"),
            ("high", "high"),
            ("minimal", "low"),
            ("off", "none"),
            ("high", "high"),
        ]:
            history.append(UserMessage("go"))
            req = ModelRequest(history, model=model, options={"reasoning": level})
            events = [e async for e in p.stream(req, CancelToken())]
            answer = events[-1].message
            assert answer.provider_thinking_level == native and answer.thinking_level == level
            history = decode_messages(encode_messages([*history, answer]))
    assert all(b["reasoning"] == {"effort": "high", "summary": "auto"} for b in requests)
    updates = [
        [i["reasoning"]["effort"] for i in b["input"] if i.get("type") == "configuration_update"]
        for b in requests
    ]
    assert updates == [[], [], ["low"], ["low", "none"], ["low", "none", "high"]]
    old = replace(history[2], provider_thinking_level=None)
    other = replace(history[2], model="gpt-6.1-sol")
    body = p.build_request(
        ModelRequest(
            [UserMessage("old"), old, UserMessage("cross"), other, UserMessage("new")],
            model=model,
            options={"reasoning": "low"},
        )
    )
    assert body["reasoning"]["effort"] == "low"
    assert not any(i.get("type") == "configuration_update" for i in body["input"])


def test_codex_no_off_and_explicit_legacy_effort():
    p = OpenAICodexProvider(api_key=TOKEN)
    req = ModelRequest([UserMessage("go")], model="gpt-6.3-astra")
    assert "reasoning" not in p.build_request(req)
    req.options["reasoning"] = "off"
    assert p.build_request(req)["reasoning"]["effort"] == "low"
    req.model_info = p.model_info(req)
    req.model_info.compat["supportsMidConvoEffort"] = False
    assert "reasoning" not in p.build_request(req)


@pytest.mark.parametrize(
    "kind,model,expected",
    [
        (OpenAIProvider, "gpt-5.4", True),
        (OpenAICodexProvider, "gpt-6.1-sol", True),
        (DeepSeekProvider, "deepseek-flash", False),
    ],
)
def test_completed_only_on_replayed_calls_for_supported_endpoints(kind, model, expected):
    p = kind(api_key=TOKEN)
    req = ModelRequest(
        [
            UserMessage("go"),
            AssistantMessage([ToolCall("call|fc_1", "test", {})], stop_reason="tool_use"),
            ToolResultMessage("call|fc_1", "test", [TextContent("ok")]),
        ],
        model=model,
    )

    def status():
        items = p.build_request(req)["input"]
        assert "status" not in items[-1]
        return next(i for i in items if i.get("type") == "function_call").get("status")

    assert status() == ("completed" if expected else None)
    if kind is OpenAIProvider:
        assert "status" not in p.build_request(req, chatgpt_sign_in=True)["input"][1]
    if expected:
        p.base_url = "https://custom.example/v1"
        assert status() is None
        req.model_info = replace(
            p.model_info(req), base_url=p.base_url, compat={"supportsToolCallStatus": True}
        )
        assert status() == "completed"


@pytest.mark.parametrize(
    "url,override,role",
    [
        ("https://api.openai.com/v1", None, "developer"),
        ("https://api.openai.com.test/v1", None, "system"),
        ("http://localhost:8000/v1", True, "developer"),
        ("https://api.openai.com/v1", False, "system"),
    ],
)
def test_chat_roles(url, override, role):
    p = OpenAICompletionsProvider(base_url=url)
    m = p.model(
        "model",
        reasoning=True,
        compat={} if override is None else {"supportsDeveloperRole": override},
    )
    req = ModelRequest([SystemMessage("policy"), UserMessage("go")], model=m.id, model_info=m)
    assert p.build_request(req)["messages"][0]["role"] == role


@pytest.mark.parametrize(
    "host,fmt,expected",
    [
        ("api.openai.com", None, {"session-id", "x-client-request-id"}),
        ("openrouter.ai", None, {"x-session-id"}),
        ("openrouter.ai.test", None, {"x-client-request-id"}),
        ("proxy.test", "openai", {"session-id", "x-client-request-id"}),
        ("api.openai.com", "openai-nosession", {"x-client-request-id"}),
    ],
)
async def test_responses_affinity_headers(host, fmt, expected):
    seen = []

    def respond(req):
        seen.append(req.headers)
        return reply()

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        p = OpenAIProvider(api_key="sk-fixture", transport=HTTPTransport(client))
        m = replace(
            p.catalog.get("openai", "gpt-5.4"),
            base_url=f"https://{host}/v1",
            compat={} if not fmt else {"sessionAffinityFormat": fmt},
        )
        for extra in [
            {},
            {
                "headers": {
                    "Session-Id": None,
                    "X-Client-Request-Id": "custom",
                    "X-Session-ID": "override",
                }
            },
            {"cache_retention": "none"},
        ]:
            req = ModelRequest(
                [UserMessage("go")], model=m.id, model_info=m, options={"session_id": "id", **extra}
            )
            assert [e async for e in p.stream(req, CancelToken())][-1].type == "done"
    keys = {"session-id", "x-client-request-id", "x-session-id"}
    assert keys.intersection(seen[0]) == expected
    assert all(seen[0][k] == "id" for k in expected)
    if fmt is None and host in CAPTURE["affinity"]:
        assert {k: seen[0][k] for k in keys if k in seen[0]} == CAPTURE["affinity"][host]
    assert (
        "session-id" not in seen[1]
        and seen[1]["x-client-request-id"] == "custom"
        and seen[1]["x-session-id"] == "override"
    )
    assert not keys.intersection(seen[2])


@pytest.mark.parametrize("flag,wire,returned", [(True, "Bash", "bash"), (False, "bash", "Bash")])
async def test_oauth_dynamic_names_and_stream_preserve_case_when_disabled(flag, wire, returned):
    requests = []

    def respond(req):
        requests.append(json.loads(req.content))
        return httpx.Response(
            200, content=reply("anthropic-tool").content.replace(b'"echo"', b'"Bash"')
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        p = AnthropicProvider(api_key="fixture", auth_mode="oauth", transport=HTTPTransport(client))
        initial = ToolDeclaration("first", "first", {"type": "object", "properties": {}})
        added = replace(initial, name="bash")
        req = ModelRequest(
            [
                SystemMessage("policy", tools_added=[initial]),
                UserMessage("go"),
                AssistantMessage.text("ok"),
                SystemMessage(tools_added=[added]),
                UserMessage("more"),
            ],
            tools=[initial, added],
            model="claude-opus-5-5",
            options={"claude_code_tool_names": flag},
        )
        events = [e async for e in p.stream(req, CancelToken())]
        assert events[-1].message.tool_calls[0].name == returned
    assert [
        b["tool"]["definition"]["name"]
        for m in requests[0]["messages"]
        for b in m["content"]
        if isinstance(b, dict) and b.get("type") == "tool_addition"
    ] == [wire]


@pytest.mark.parametrize(
    "oauth,flag,name", [(True, True, "Bash"), (True, False, "bash"), (False, True, "bash")]
)
def test_anthropic_oauth_names_on_declaration_and_replay(oauth, flag, name):
    p = AnthropicProvider(api_key="fixture")
    declaration = ToolDeclaration("bash", "shell", {"type": "object", "properties": {}})
    req = ModelRequest(
        [
            UserMessage("go"),
            AssistantMessage([ToolCall("call", "bash", {})], stop_reason="tool_use"),
            ToolResultMessage("call", "bash", [TextContent("ok")]),
        ],
        tools=[declaration],
        model="claude-sonnet-4-5",
        options={"claude_code_tool_names": flag},
    )
    body = p.build_request(req, oauth=oauth)
    assert body["tools"][0]["name"] == name
    if oauth:
        assert name == CAPTURE["names"][str(flag).lower()]
    assert (
        next(
            b["name"]
            for m in body["messages"]
            for b in m["content"]
            if isinstance(b, dict) and b.get("type") == "tool_use"
        )
        == name
    )
