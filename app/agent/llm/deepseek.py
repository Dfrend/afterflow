"""DeepSeek Chat Completions adapter using the OpenAI Python SDK."""

import json
from collections.abc import Sequence
from typing import Any

from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError, OpenAI
from pydantic import ValidationError

from app.agent.exceptions import InvalidLLMResponse, LLMError
from app.agent.llm.base import LLMClient
from app.agent.types import AgentFinalAnswer, LLMMessage, LLMResponse, LLMRole, ToolCall, ToolDefinition
from app.core.config import Settings, get_settings


class DeepSeekLLMClient(LLMClient):
    provider_name = "deepseek"

    @property
    def model_name(self) -> str:
        return self.settings.deepseek_model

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
            raise LLMError("DeepSeek request timed out", error_type="PROVIDER_TIMEOUT") from exc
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
        metadata = DeepSeekLLMClient._provider_metadata(response)
        try:
            if len(response.choices) != 1 or response.choices[0].finish_reason not in ("stop", "tool_calls"):
                raise InvalidLLMResponse(
                    "DeepSeek returned an incomplete response", provider_metadata=metadata,
                )
            choice = response.choices[0]
            message = choice.message
            calls = message.tool_calls or []
            if len(calls) > 1:
                raise InvalidLLMResponse(
                    "DeepSeek returned multiple tool calls", guard_name="MULTI_TOOL_RESPONSE",
                    provider_metadata=metadata,
                )
            response_info = {
                **metadata,
                "finish_reason": choice.finish_reason,
            }
            if calls:
                call = calls[0]
                if (call.type != "function" or not isinstance(call.id, str) or not call.id.strip()
                        or not isinstance(call.function.name, str) or not call.function.name.strip()):
                    raise InvalidLLMResponse(
                        "DeepSeek returned an invalid tool call", provider_metadata=response_info,
                    )
                arguments = json.loads(call.function.arguments)
                if not isinstance(arguments, dict):
                    raise InvalidLLMResponse(
                        "DeepSeek tool arguments must be an object", provider_metadata=response_info,
                    )
                reasoning = getattr(message, "reasoning_content", None)
                if reasoning is None and getattr(message, "model_extra", None):
                    reasoning = message.model_extra.get("reasoning_content")
                return LLMResponse(
                    tool_call=ToolCall(id=call.id, name=call.function.name, arguments=arguments),
                    tool_call_content=message.content,
                    reasoning_content=reasoning,
                    **response_info,
                )
            if not isinstance(message.content, str) or not message.content.strip():
                raise InvalidLLMResponse(
                    "DeepSeek returned no final answer", provider_metadata=response_info,
                )
            try:
                payload = json.loads(message.content)
                final = AgentFinalAnswer.model_validate(payload)
            except (json.JSONDecodeError, TypeError, ValidationError) as exc:
                raise InvalidLLMResponse(
                    "DeepSeek final answer must match the structured answer contract",
                    provider_metadata=response_info,
                ) from exc
            return LLMResponse(
                answer=final.answer,
                used_evidence_ids=final.used_evidence_ids,
                **response_info,
            )
        except InvalidLLMResponse as exc:
            if exc.provider_metadata is None:
                exc.provider_metadata = metadata
            raise
        except (AttributeError, TypeError, ValueError, ValidationError) as exc:
            raise InvalidLLMResponse(
                "Could not parse DeepSeek response", provider_metadata=metadata,
            ) from exc

    @staticmethod
    def _provider_metadata(response: Any) -> dict[str, object | None]:
        """Extract only stable, non-sensitive fields from a provider response."""
        try:
            choices = response.choices
            finish_reason = choices[0].finish_reason if len(choices) == 1 else None
        except (AttributeError, IndexError, TypeError):
            finish_reason = None
        usage = getattr(response, "usage", None)

        def optional_int(value: object) -> int | None:
            return value if isinstance(value, int) and not isinstance(value, bool) else None

        request_id = getattr(response, "id", None)
        response_model = getattr(response, "model", None)
        return {
            "provider_request_id": request_id if isinstance(request_id, str) else None,
            "response_model": response_model if isinstance(response_model, str) else None,
            "finish_reason": finish_reason if isinstance(finish_reason, str) else None,
            "input_tokens": optional_int(getattr(usage, "prompt_tokens", None)),
            "output_tokens": optional_int(getattr(usage, "completion_tokens", None)),
            "total_tokens": optional_int(getattr(usage, "total_tokens", None)),
        }
