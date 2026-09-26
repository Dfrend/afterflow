"""DeepSeek Chat Completions adapter using the OpenAI Python SDK."""

import json
from collections.abc import Sequence
from typing import Any

from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError, OpenAI
from pydantic import ValidationError

from app.agent.exceptions import InvalidLLMResponse, LLMError
from app.agent.llm.base import LLMClient
from app.agent.types import LLMMessage, LLMResponse, LLMRole, ToolCall, ToolDefinition
from app.core.config import Settings, get_settings


class DeepSeekLLMClient(LLMClient):
    def __init__(self, settings: Settings | None = None, *, client: OpenAI | None = None) -> None:
        self.settings = settings or get_settings()
        secret = self.settings.deepseek_api_key
        if secret is None or not secret.get_secret_value().strip():
            raise LLMError("DEEPSEEK_API_KEY is not configured")
        self.client = client or OpenAI(
            api_key=secret.get_secret_value(),
            base_url=self.settings.deepseek_base_url,
            timeout=self.settings.deepseek_timeout_seconds,
            max_retries=0,  # AgentRuntime owns the single safe retry.
        )

    def generate(
        self, messages: Sequence[LLMMessage], tools: Sequence[ToolDefinition]
    ) -> LLMResponse:
        request: dict[str, Any] = {
            "model": self.settings.deepseek_model,
            "messages": self._messages_to_api(messages, with_tools=bool(tools)),
            "stream": False,
            "reasoning_effort": self.settings.deepseek_reasoning_effort,
            "extra_body": {"thinking": {"type": "enabled"}},
        }
        if tools:
            request["tools"] = [self._tool_to_api(tool) for tool in tools]
            request["parallel_tool_calls"] = False
        try:
            response = self.client.chat.completions.create(**request)
        except APITimeoutError as exc:
            raise LLMError("DeepSeek request timed out") from exc
        except APIConnectionError as exc:
            raise LLMError("Cannot connect to DeepSeek") from exc
        except APIStatusError as exc:
            raise LLMError(f"DeepSeek API returned HTTP {exc.status_code}") from exc
        except APIError as exc:
            raise LLMError("DeepSeek API request failed") from exc
        return self._response_from_api(response)

    @staticmethod
    def _tool_to_api(tool: ToolDefinition) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.input_schema,
            },
        }

    @staticmethod
    def _messages_to_api(messages: Sequence[LLMMessage], *, with_tools: bool) -> list[dict[str, Any]]:
        converted: list[dict[str, Any]] = []
        for message in messages:
            if message.role == LLMRole.TOOL:
                if not message.tool_call_id:
                    raise InvalidLLMResponse("Tool result is missing tool_call_id")
                converted.append({
                    "role": "tool", "tool_call_id": message.tool_call_id,
                    "content": message.content or "",
                })
            elif message.role == LLMRole.ASSISTANT:
                item: dict[str, Any] = {"role": "assistant", "content": message.content}
                if message.tool_call_id is not None:
                    if not message.tool_name or message.arguments is None:
                        raise InvalidLLMResponse("Assistant tool call is incomplete")
                    item["tool_calls"] = [{
                        "id": message.tool_call_id,
                        "type": "function",
                        "function": {
                            "name": message.tool_name,
                            "arguments": json.dumps(message.arguments, ensure_ascii=False, separators=(",", ":")),
                        },
                    }]
                if with_tools:
                    # DeepSeek thinking mode requires this on assistant history
                    # when tools are supplied. It remains in memory only.
                    item["reasoning_content"] = message.reasoning_content or ""
                converted.append(item)
            elif message.role in (LLMRole.SYSTEM, LLMRole.USER):
                converted.append({"role": message.role.value.lower(), "content": message.content or ""})
            else:
                raise InvalidLLMResponse("Unsupported LLM message role")
        return converted

    @staticmethod
    def _response_from_api(response: Any) -> LLMResponse:
        try:
            if len(response.choices) != 1 or response.choices[0].finish_reason not in ("stop", "tool_calls"):
                raise InvalidLLMResponse("DeepSeek returned an incomplete response")
            message = response.choices[0].message
            calls = message.tool_calls or []
            if len(calls) > 1:
                raise InvalidLLMResponse("DeepSeek returned multiple tool calls")
            if calls:
                call = calls[0]
                if (call.type != "function" or not isinstance(call.id, str) or not call.id.strip()
                        or not isinstance(call.function.name, str) or not call.function.name.strip()):
                    raise InvalidLLMResponse("DeepSeek returned an invalid tool call")
                arguments = json.loads(call.function.arguments)
                if not isinstance(arguments, dict):
                    raise InvalidLLMResponse("DeepSeek tool arguments must be an object")
                reasoning = getattr(message, "reasoning_content", None)
                if reasoning is None and getattr(message, "model_extra", None):
                    reasoning = message.model_extra.get("reasoning_content")
                return LLMResponse(
                    tool_call=ToolCall(id=call.id, name=call.function.name, arguments=arguments),
                    tool_call_content=message.content,
                    reasoning_content=reasoning,
                )
            if not isinstance(message.content, str) or not message.content.strip():
                raise InvalidLLMResponse("DeepSeek returned no final answer")
            return LLMResponse(final_answer=message.content)
        except (AttributeError, TypeError, ValueError, ValidationError) as exc:
            raise InvalidLLMResponse("Could not parse DeepSeek response") from exc
