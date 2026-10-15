"""Offline contract tests for the DeepSeek Chat Completions adapter."""

from types import SimpleNamespace as NS
from unittest.mock import Mock

import httpx
import pytest
from openai import APIConnectionError, APIStatusError, APITimeoutError
from pydantic import SecretStr

from app.agent.exceptions import InvalidLLMResponse, LLMError
from app.agent.llm.deepseek import DeepSeekLLMClient
from app.agent.types import LLMMessage, LLMRole, ToolDefinition
from app.core.config import Settings


def settings(**overrides):
    return Settings(postgres_password="test", deepseek_api_key=SecretStr("test-key"), **overrides)


def response(*, content=None, calls=None, reasoning=None, finish="stop",
             request_id=None, model=None, usage=None):
    return NS(id=request_id, model=model, usage=usage,
              choices=[NS(finish_reason=finish, message=NS(
                  content=content, tool_calls=calls, reasoning_content=reasoning,
              ))])


def call(arguments='{"order_id": 3}'):
    return NS(id="call_123", type="function", function=NS(name="get_order", arguments=arguments))


def make_client(api_response):
    sdk = Mock()
    sdk.chat.completions.create.return_value = api_response
    return DeepSeekLLMClient(settings(), client=sdk), sdk


def test_final_answer_and_request_configuration():
    adapter, sdk = make_client(response(content='{"answer":"你好","used_evidence_ids":[]}'))
    result = adapter.generate([LLMMessage(role=LLMRole.USER, content="你好")], [])
    assert result.final_answer == "你好"
    assert result.used_evidence_ids == []
    assert result.tool_call is None
    request = sdk.chat.completions.create.call_args.kwargs
    assert request["model"] == "deepseek-flash"
    assert request["stream"] is False
    assert request["reasoning_effort"] == "high"
    assert request["extra_body"] == {"thinking": {"type": "enabled"}}
    assert request["messages"] == [{"role": "user", "content": "你好"}]


def test_response_metadata_is_extracted_without_reasoning_content():
    adapter, _ = make_client(response(
        content='{"answer":"metadata response","used_evidence_ids":[]}', request_id="req-123", model="deepseek-flash-2026",
        usage=NS(prompt_tokens=23, completion_tokens=7, total_tokens=30),
    ))
    result = adapter.generate([], [])
    assert result.provider_request_id == "req-123"
    assert result.response_model == "deepseek-flash-2026"
    assert result.finish_reason == "stop"
    assert (result.input_tokens, result.output_tokens, result.total_tokens) == (23, 7, 30)
    assert "reasoning_content" not in result.model_dump(exclude_none=True)


def test_final_answer_parses_attributed_evidence_contract():
    adapter, _ = make_client(response(content='{"answer":"已提供排查方式","used_evidence_ids":["earbuds:left_ear_no_sound"]}'))
    result = adapter.generate([], [])
    assert result.answer == "已提供排查方式"
    assert result.used_evidence_ids == ["earbuds:left_ear_no_sound"]


def test_tool_call_definition_and_thinking_round_trip():
    adapter, sdk = make_client(response(content=None, calls=[call()], reasoning="internal reasoning"))
    tool = ToolDefinition(name="get_order", description="Read order", input_schema={
        "type": "object", "properties": {"order_id": {"type": "integer"}},
        "required": ["order_id"],
    })
    result = adapter.generate([LLMMessage(role=LLMRole.USER, content="订单")], [tool])
    assert result.tool_call.id == "call_123"
    assert result.tool_call.name == "get_order"
    assert result.tool_call.arguments == {"order_id": 3}
    assert result.reasoning_content == "internal reasoning"
    assert sdk.chat.completions.create.call_args.kwargs["tools"] == [{
        "type": "function", "function": {
            "name": "get_order", "description": "Read order", "parameters": tool.input_schema,
        },
    }]
    assert sdk.chat.completions.create.call_args.kwargs["parallel_tool_calls"] is False

    adapter.generate([
        LLMMessage(role=LLMRole.ASSISTANT, content=None, tool_call_id="call_123",
                   tool_name="get_order", arguments={"order_id": 3},
                   reasoning_content="internal reasoning"),
        LLMMessage(role=LLMRole.TOOL, tool_call_id="call_123", content='{"success": true}'),
    ], [tool])
    messages = sdk.chat.completions.create.call_args.kwargs["messages"]
    assert messages[0]["reasoning_content"] == "internal reasoning"
    assert messages[0]["tool_calls"][0]["function"]["arguments"] == '{"order_id":3}'
    assert messages[1] == {"role": "tool", "tool_call_id": "call_123", "content": '{"success": true}'}


@pytest.mark.parametrize("invalid", [
    response(content="", calls=[]),
    response(content="partial", finish="length"),
    response(content='{"answer":"answer"}'),
    response(content='{"answer":"answer","used_evidence_ids":7}'),
    response(calls=[call(), call()]),
    response(calls=[call("not json")]),
    response(calls=[call("[]")]),
    NS(choices=[]),
])
def test_invalid_responses(invalid):
    adapter, _ = make_client(invalid)
    with pytest.raises(InvalidLLMResponse):
        adapter.generate([], [])


def test_missing_key():
    with pytest.raises(LLMError, match="DEEPSEEK_API_KEY"):
        DeepSeekLLMClient(Settings(postgres_password="test", deepseek_api_key=""), client=Mock())


@pytest.mark.parametrize("error,expected", [
    (APITimeoutError(request=httpx.Request("POST", "https://api.deepseek.com")), "timed out"),
    (APIConnectionError(request=httpx.Request("POST", "https://api.deepseek.com")), "connect"),
    (APIStatusError("bad", response=httpx.Response(429, request=httpx.Request("POST", "https://api.deepseek.com")), body=None), "HTTP 429"),
])
def test_api_errors_are_mapped_without_secret(error, expected):
    adapter, sdk = make_client(None)
    sdk.chat.completions.create.side_effect = error
    with pytest.raises(LLMError, match=expected) as caught:
        adapter.generate([], [])
    assert "test-key" not in str(caught.value)
    if isinstance(error, APITimeoutError):
        assert caught.value.error_type == "PROVIDER_TIMEOUT"
    else:
        assert caught.value.error_type == "PROVIDER_ERROR"
