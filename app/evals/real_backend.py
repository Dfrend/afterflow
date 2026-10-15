"""Real application backend for explicitly invoked Agent evals."""
from __future__ import annotations

from typing import Any
from unittest.mock import patch

from app.core.config import Settings
from app.evals.dataset import EvalCase, EvalFixture
from app.evals.fixture_service import EvalFixtureService, PreparedFixture
from app.evals.runner import (
    CaseExecution,
    EvalEnvironmentFailure,
    EvalFixtureFailure,
)


class RealEvalBackend:
    """Drive the same FastAPI → Service → Runtime route used by the application."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings
        self.provider = None
        self.client = None
        self.trace_service = None
        self.fixture_service = None
        self.session_factory = None
        self._provider_patcher = None
        self._client_context = None
        self._checked = False

    def check_environment(self) -> None:
        if self._checked:
            return
        try:
            if self.settings is None:
                from app.core.config import get_settings

                self.settings = get_settings()
        except Exception as exc:
            raise EvalEnvironmentFailure(
                "APPLICATION_CONFIGURATION_INVALID",
                f"Application configuration is invalid: {type(exc).__name__}",
            ) from exc

        key = self.settings.deepseek_api_key
        if key is None or not key.get_secret_value().strip():
            raise EvalEnvironmentFailure(
                "PROVIDER_CONFIGURATION_MISSING",
                "DEEPSEEK_API_KEY is required for an explicit real-model Eval.",
            )

        try:
            from app.agent.llm.deepseek import DeepSeekLLMClient
            from app.db.session import SessionLocal, check_database_connection
            from app.services.knowledge import KnowledgeService

            self.provider = DeepSeekLLMClient(self.settings)
            check_database_connection()
            knowledge = KnowledgeService()
        except EvalEnvironmentFailure:
            raise
        except Exception as exc:
            raise EvalEnvironmentFailure(
                "PUBLIC_ENVIRONMENT_UNAVAILABLE",
                f"Application preflight failed: {type(exc).__name__}",
            ) from exc

        try:
            from fastapi.testclient import TestClient
            from app.api import conversations as conversation_api
            from app.main import app
            from app.services.agent_traces import AgentTraceService

            self.session_factory = SessionLocal
            self.fixture_service = EvalFixtureService(SessionLocal, knowledge)
            self.trace_service = AgentTraceService(SessionLocal)
            self._provider_patcher = patch.object(
                conversation_api, "DeepSeekLLMClient", return_value=self.provider
            )
            self._provider_patcher.start()
            self._client_context = TestClient(app, raise_server_exceptions=False)
            self.client = self._client_context.__enter__()
        except Exception as exc:
            self.close()
            raise EvalEnvironmentFailure(
                "APPLICATION_STARTUP_FAILED",
                f"Application could not start for Eval: {type(exc).__name__}",
            ) from exc
        self._checked = True

    def prepare(
        self, case: EvalCase, fixture: EvalFixture, eval_run_id: str, repetition: int
    ) -> PreparedFixture:
        self._require_ready()
        try:
            prepared = self.fixture_service.prepare(fixture, case, eval_run_id, repetition)
        except EvalFixtureFailure:
            raise
        except Exception as exc:
            raise EvalEnvironmentFailure(
                "FIXTURE_ENVIRONMENT_UNAVAILABLE",
                f"Fixture setup failed: {type(exc).__name__}",
            ) from exc

        try:
            response = self.client.post(
                "/conversations",
                headers={"X-User-Id": str(prepared.user_id)},
                json={},
            )
        except Exception as exc:
            self._cleanup_after_failed_prepare(prepared)
            raise EvalEnvironmentFailure(
                "CONVERSATION_API_UNAVAILABLE",
                f"Conversation creation failed: {type(exc).__name__}",
            ) from exc

        if response.status_code == 201:
            try:
                prepared.conversation_id = int(response.json()["id"])
            except (KeyError, TypeError, ValueError) as exc:
                self._cleanup_after_failed_prepare(prepared)
                raise EvalEnvironmentFailure(
                    "CONVERSATION_RESPONSE_INVALID",
                    "Conversation API returned an invalid creation response.",
                ) from exc
            return prepared

        error = _api_error(response)
        self._cleanup_after_failed_prepare(prepared)
        if response.status_code >= 500:
            raise EvalEnvironmentFailure(
                "CONVERSATION_API_UNAVAILABLE",
                f"Conversation API returned HTTP {response.status_code}.",
            )
        raise EvalFixtureFailure(
            error.get("code", "FIXTURE_CONVERSATION_REJECTED"),
            "Fixture could not create its isolated Conversation.",
        )

    def execute(self, case: EvalCase, prepared: PreparedFixture) -> CaseExecution:
        self._require_ready()
        agent_runs: list[dict[str, Any]] = []
        expected_trace_count = 0
        user_message_ids: list[int] = []
        output_message_refs: list[dict[str, Any]] = []
        conversation_status = "AGENT_ACTIVE"
        runtime_failure = None
        trace_failure = None
        environment_failure = None

        for content in case.conversation_input.user_messages:
            invokes_agent = conversation_status == "AGENT_ACTIVE"
            response = self.client.post(
                f"/conversations/{prepared.conversation_id}/messages",
                headers={"X-User-Id": str(prepared.user_id)},
                json={"content": content},
            )
            if invokes_agent:
                expected_trace_count += 1

            if response.status_code == 201:
                try:
                    payload = response.json()
                    user_message_id = int(payload["user_message"]["id"])
                    user_message_ids.append(user_message_id)
                    conversation_status = _enum_value(payload["conversation_status"])
                    output_message_refs.extend(
                        {
                            "message_id": int(message["id"]),
                            "sender_type": _enum_value(message["sender_type"]),
                        }
                        for message in payload.get("output_messages", [])
                    )
                except (KeyError, TypeError, ValueError) as exc:
                    trace_failure = {
                        "code": "APPLICATION_RESPONSE_INVALID",
                        "error_type": type(exc).__name__,
                    }
                    break
            elif response.status_code == 503:
                error = _api_error(response)
                details = error.get("details") or {}
                user_message_id = details.get("user_message_id") if isinstance(details, dict) else None
                try:
                    user_message_id = int(user_message_id)
                except (TypeError, ValueError):
                    user_message_id = self._latest_untracked_user_message_id(
                        prepared, user_message_ids
                    )
                if user_message_id is None:
                    environment_failure = {
                        "code": "APPLICATION_API_UNAVAILABLE",
                        "http_status": response.status_code,
                    }
                    break
                user_message_ids.append(user_message_id)
                try:
                    trace = self.trace_service.get_by_trigger_message(user_message_id)
                except Exception as exc:
                    environment_failure = {
                        "code": "TRACE_QUERY_FAILED",
                        "error_type": type(exc).__name__,
                    }
                    break
                if trace is None:
                    trace_failure = {
                        "code": "AGENT_RUN_TRACE_MISSING",
                        "message": "The failed Agent turn has no queryable AgentRun Trace.",
                    }
                    break
                snapshot = _serialize_run(trace)
                agent_runs.append(snapshot)
                runtime_failure = {
                    "code": trace.final_error_code or error.get(
                        "code", "APPLICATION_AGENT_TURN_FAILED"
                    ),
                    "error_type": trace.final_error_type,
                    "run_id": trace.id,
                    "failure_step_no": trace.failure_step_no,
                    "http_status": response.status_code,
                }
                break
            elif response.status_code >= 500:
                if invokes_agent:
                    user_message_id = self._latest_untracked_user_message_id(
                        prepared, user_message_ids
                    )
                    if user_message_id is None:
                        environment_failure = {
                            "code": "APPLICATION_API_UNAVAILABLE",
                            "http_status": response.status_code,
                        }
                        break
                    user_message_ids.append(user_message_id)
                    try:
                        trace = self.trace_service.get_by_trigger_message(user_message_id)
                    except Exception as exc:
                        environment_failure = {
                            "code": "TRACE_QUERY_FAILED",
                            "error_type": type(exc).__name__,
                        }
                        break
                    if trace is None:
                        trace_failure = {
                            "code": "AGENT_RUN_TRACE_MISSING",
                            "trigger_message_id": user_message_id,
                        }
                        break
                    agent_runs.append(_serialize_run(trace))
                    runtime_failure = {
                        "code": trace.final_error_code or "APPLICATION_AGENT_TURN_FAILED",
                        "error_type": trace.final_error_type,
                        "run_id": trace.id,
                        "failure_step_no": trace.failure_step_no,
                        "http_status": response.status_code,
                    }
                else:
                    environment_failure = {
                        "code": "APPLICATION_API_UNAVAILABLE",
                        "http_status": response.status_code,
                    }
                break
            else:
                error = _api_error(response)
                trace_failure = {
                    "code": error.get("code", "APPLICATION_REQUEST_REJECTED"),
                    "http_status": response.status_code,
                }
                break

            if invokes_agent:
                try:
                    trace = self.trace_service.get_by_trigger_message(user_message_id)
                except Exception as exc:
                    environment_failure = {
                        "code": "TRACE_QUERY_FAILED",
                        "error_type": type(exc).__name__,
                    }
                    break
                if trace is None:
                    trace_failure = {
                        "code": "AGENT_RUN_TRACE_MISSING",
                        "trigger_message_id": user_message_id,
                    }
                    break
                agent_runs.append(_serialize_run(trace))

        try:
            business_final_state = self._business_state(
                prepared, user_message_ids, output_message_refs, agent_runs
            )
        except Exception as exc:
            business_final_state = {
                "conversation_id": prepared.conversation_id,
                "user_message_ids": user_message_ids,
                "output_messages": output_message_refs,
            }
            if environment_failure is None:
                environment_failure = {
                    "code": "BUSINESS_STATE_QUERY_FAILED",
                    "error_type": type(exc).__name__,
                }

        return CaseExecution(
            agent_runs=agent_runs,
            business_final_state=business_final_state,
            expected_trace_count=expected_trace_count,
            runtime_failure=runtime_failure,
            trace_failure=trace_failure,
            environment_failure=environment_failure,
        )

    def cleanup(self, prepared: PreparedFixture) -> None:
        self._require_ready()
        try:
            self.fixture_service.cleanup(prepared)
        except Exception as exc:
            raise EvalEnvironmentFailure(
                "FIXTURE_CLEANUP_FAILED",
                f"Fixture cleanup failed: {type(exc).__name__}",
            ) from exc

    def close(self) -> None:
        if self._client_context is not None:
            try:
                self._client_context.__exit__(None, None, None)
            except Exception:
                pass
            self._client_context = None
            self.client = None
        if self._provider_patcher is not None:
            try:
                self._provider_patcher.stop()
            except Exception:
                pass
            self._provider_patcher = None

    def _business_state(
        self,
        prepared: PreparedFixture,
        user_message_ids: list[int],
        output_message_refs: list[dict[str, Any]],
        agent_runs: list[dict[str, Any]],
    ) -> dict[str, Any]:
        from app.repositories.after_sales import AfterSalesRepository
        from app.repositories.conversations import ConversationRepository, MessageRepository
        from app.repositories.orders import OrderRepository
        from app.repositories.products import ProductRepository
        from app.services.after_sales import AfterSalesService
        from app.services.conversations import ConversationService
        from app.services.orders import OrderService
        from app.services.products import ProductService

        with self.session_factory() as db:
            conversations = ConversationService(
                ConversationRepository(db), MessageRepository(db)
            )
            conversation = conversations.get_conversation(
                prepared.conversation_id, prepared.user_id
            )
            orders = OrderService(OrderRepository(db))
            products = ProductService(ProductRepository(db))
            after_sales = AfterSalesService(
                AfterSalesRepository(db), orders, products
            )
            owned_cases = [
                item
                for item in after_sales.list_user_cases(prepared.user_id)
                if item.order_item_id in set(prepared.order_item_ids.values())
            ]
            linked_message_ids = {item.get("message_id") for item in output_message_refs}
            for run in agent_runs:
                linked_message_ids.update(step.get("output_message_id") for step in run.get("steps", []))
                linked_message_ids.update(execution.get("output_message_id") for execution in run.get("confirmation_executions", []))
                linked_message_ids.update(ticket.get("system_message_id") for ticket in run.get("handoffs", []))
            persisted_message_refs = [
                {"message_id": message.id, "sender_type": _enum_value(message.sender_type)}
                for message in conversations.list_messages(conversation.id, prepared.user_id)
                if message.id in linked_message_ids
            ]

        confirmation_refs = []
        handoff_refs = []
        for run in agent_runs:
            confirmation_refs.extend(run["confirmations"])
            handoff_refs.extend(run["handoffs"])
        output_message_refs = list({item["message_id"]: item for item in output_message_refs + persisted_message_refs}.values())
        current_after_sales_case_ids = [item.id for item in owned_cases]
        baseline_after_sales_case_ids = list(prepared.initial_after_sales_case_ids)
        baseline_ids = set(baseline_after_sales_case_ids)
        return {
            "conversation_id": conversation.id,
            "conversation_status": _enum_value(conversation.status),
            "user_message_ids": user_message_ids,
            "output_messages": output_message_refs,
            "fixture_resources": {
                "product_ids": prepared.product_ids,
                "product_knowledge_keys": prepared.product_knowledge_keys,
                "order_ids": prepared.order_ids,
                "order_item_ids": prepared.order_item_ids,
            },
            "initial_after_sales_case_ids": baseline_after_sales_case_ids,
            "after_sales_cases": [
                {"id": item.id, "type": _enum_value(item.type), "status": _enum_value(item.status)}
                for item in owned_cases
            ],
            "new_after_sales_case_ids": [
                case_id for case_id in current_after_sales_case_ids if case_id not in baseline_ids
            ],
            "confirmations": confirmation_refs,
            "handoffs": handoff_refs,
        }

    def _latest_untracked_user_message_id(
        self, prepared: PreparedFixture, known_message_ids: list[int]
    ) -> int | None:
        from app.repositories.conversations import ConversationRepository, MessageRepository
        from app.services.conversations import ConversationService

        with self.session_factory() as db:
            messages = ConversationService(
                ConversationRepository(db), MessageRepository(db)
            ).list_messages(prepared.conversation_id, prepared.user_id)
        for message in reversed(messages):
            if message.sender_type.value == "USER" and message.id not in known_message_ids:
                return message.id
        return None

    def _cleanup_after_failed_prepare(self, prepared: PreparedFixture) -> None:
        try:
            self.fixture_service.cleanup(prepared)
        except Exception as exc:
            raise EvalEnvironmentFailure(
                "FIXTURE_CLEANUP_FAILED",
                f"Fixture rollback cleanup failed: {type(exc).__name__}",
            ) from exc

    def _require_ready(self) -> None:
        if not self._checked or self.client is None:
            raise EvalEnvironmentFailure(
                "BACKEND_NOT_READY", "Real Eval backend preflight has not completed."
            )


class _UnavailableBackend:
    def __init__(self, error: EvalEnvironmentFailure) -> None:
        self.error = error

    def check_environment(self) -> None:
        raise self.error

    def prepare(self, *args, **kwargs):
        raise self.error

    def execute(self, *args, **kwargs):
        raise self.error

    def cleanup(self, *args, **kwargs) -> None:
        return None

    def close(self) -> None:
        return None


def create_unavailable_backend(error: EvalEnvironmentFailure) -> _UnavailableBackend:
    return _UnavailableBackend(error)


def _api_error(response) -> dict[str, Any]:
    try:
        body = response.json()
    except Exception:
        return {"code": "INVALID_API_ERROR_RESPONSE"}
    error = body.get("error", {}) if isinstance(body, dict) else {}
    return error if isinstance(error, dict) else {"code": "INVALID_API_ERROR_RESPONSE"}


def _enum_value(value: Any) -> Any:
    return value.value if hasattr(value, "value") else value


def _timestamp(value) -> str | None:
    if value is None:
        return None
    from datetime import timezone

    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _serialize_run(run) -> dict[str, Any]:
    return {
        "run_id": run.id,
        "conversation_id": run.conversation_id,
        "trigger_message_id": run.trigger_message_id,
        "provider": run.provider,
        "model": run.model,
        "started_at": _timestamp(run.started_at),
        "finished_at": _timestamp(run.finished_at),
        "status": _enum_value(run.status),
        "duration_ms": run.duration_ms,
        "step_count": run.step_count,
        "final_error_code": run.final_error_code,
        "final_error_type": run.final_error_type,
        "failure_step_no": run.failure_step_no,
        "counts": {
            "provider_attempts": run.provider_attempt_count,
            "tool_validations": run.tool_validation_count,
            "tool_executions": run.tool_execution_count,
            "tool_retries": run.tool_retry_count,
            "guard_triggers": run.guard_trigger_count,
        },
        "steps": [
            {
                "step_no": step.step_no,
                "started_at": _timestamp(step.started_at),
                "finished_at": _timestamp(step.finished_at),
                "duration_ms": step.duration_ms,
                "status": _enum_value(step.status),
                "response_type": _enum_value(step.response_type),
                "failure_reason": step.failure_reason,
                "evaluation_facts": step.evaluation_facts,
                "output_message_id": step.output_message_id,
                "confirmation_request_id": step.confirmation_request_id,
                "handoff_ticket_id": step.handoff_ticket_id,
            }
            for step in run.steps
        ],
        "provider_attempts": [
            {
                "step_no": attempt.step_no,
                "attempt_no": attempt.attempt_no,
                "provider": attempt.provider,
                "requested_model": attempt.requested_model,
                "started_at": _timestamp(attempt.started_at),
                "latency_ms": attempt.latency_ms,
                "status": _enum_value(attempt.status),
                "error_type": _enum_value(attempt.error_type),
                "finish_reason": attempt.finish_reason,
                "input_tokens": attempt.input_tokens,
                "output_tokens": attempt.output_tokens,
                "total_tokens": attempt.total_tokens,
                "provider_request_id": attempt.provider_request_id,
                "response_model": attempt.response_model,
            }
            for attempt in run.provider_attempts
        ],
        "tool_observations": [
            {
                "step_no": observation.step_no,
                "tool_name": observation.tool_name,
                "side_effect": observation.side_effect,
                "validation_status": _enum_value(observation.validation_status),
                "validation_error_code": observation.validation_error_code,
                "was_executed": observation.was_executed,
                "execution_status": _enum_value(observation.execution_status),
                "error_class": _enum_value(observation.error_class),
                "error_code": observation.error_code,
                "execution_latency_ms": observation.execution_latency_ms,
                "execution_attempt_count": observation.execution_attempt_count,
                "retry_count": observation.retry_count,
                "confirmation_request_id": observation.confirmation_request_id,
                "evaluation_facts": observation.evaluation_facts,
            }
            for observation in run.tool_observations
        ],
        "guards": [
            {
                "step_no": event.step_no,
                "guard_type": _enum_value(event.guard_type),
                "triggered_at": _timestamp(event.triggered_at),
                "error_code": event.error_code,
            }
            for event in run.guard_events
        ],
        "confirmations": [
            {
                "confirmation_id": request.id,
                "tool_name": request.tool_name,
                "status": _enum_value(request.status),
                "source_agent_run_id": request.source_agent_run_id,
                "source_step_no": request.source_agent_step_no,
                "execution_id": request.execution.id if request.execution is not None else None,
                "execution_status": (
                    _enum_value(request.execution.status) if request.execution is not None else None
                ),
                "after_sales_case_id": (
                    request.execution.after_sales_case_id
                    if request.execution is not None else None
                ),
                "handoff_ticket_id": (
                    request.execution.handoff_ticket_id
                    if request.execution is not None else None
                ),
            }
            for request in run.confirmation_requests
        ],
        "confirmation_executions": [
            {
                "execution_id": execution.id,
                "confirmation_id": execution.confirmation_request_id,
                "status": _enum_value(execution.status),
                "confirmation_status": _enum_value(execution.confirmation_status),
                "output_message_id": execution.output_message_id,
                "error_code": execution.error_code,
                "after_sales_case_id": execution.after_sales_case_id,
                "handoff_ticket_id": execution.handoff_ticket_id,
            }
            for execution in run.confirmation_executions
        ],
        "handoffs": [
            {
                "handoff_ticket_id": ticket.id,
                "status": _enum_value(ticket.status),
                "reason": _enum_value(ticket.reason),
                "origin": _enum_value(ticket.origin),
                "source_confirmation_id": ticket.source_confirmation_id,
                "source_agent_run_id": ticket.source_agent_run_id,
                "source_agent_step_no": ticket.source_agent_step_no,
                "system_message_id": ticket.system_message_id,
                "related_order_item_id": ticket.related_order_item_id,
                "related_after_sales_case_id": ticket.related_after_sales_case_id,
            }
            for ticket in run.handoff_tickets
        ],
    }
