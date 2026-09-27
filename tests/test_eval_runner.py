from __future__ import annotations

import json

import pytest

from app.core.config import Settings
from app.evals.dataset import DEFAULT_DATASET_ROOT, load_dataset
from app.evals.real_backend import RealEvalBackend
from app.evals.runner import (
    CaseExecution,
    CaseResultStatus,
    EvalEnvironmentFailure,
    EvalFixtureFailure,
    EvalRunStatus,
    EvalRunner,
    ExecutionClass,
    EvalRunMetadata,
    select_cases,
    write_result,
)


class FakeBackend:
    def __init__(self):
        self.prepared = []
        self.executed = []
        self.cleaned = []
        self.closed = 0
        self.prepare_error = None
        self.cleanup_error = None
        self.environment_error = None
        self.execution = None

    def check_environment(self):
        if self.environment_error:
            raise self.environment_error

    def prepare(self, case, fixture, eval_run_id, repetition):
        self.prepared.append((case.id, repetition, fixture.id))
        if self.prepare_error:
            raise self.prepare_error
        return {"case_id": case.id, "repetition": repetition}

    def execute(self, case, prepared):
        self.executed.append((case.id, prepared["repetition"]))
        if self.execution:
            return self.execution
        return CaseExecution(
            agent_runs=[{"run_id": 101, "status": "COMPLETED"}],
            business_final_state={"conversation_status": "AGENT_ACTIVE"},
        )

    def cleanup(self, prepared):
        self.cleaned.append(prepared)
        if self.cleanup_error:
            raise self.cleanup_error

    def close(self):
        self.closed += 1


def dataset():
    return load_dataset(DEFAULT_DATASET_ROOT)


def metadata():
    return EvalRunMetadata(
        git_commit="test-commit",
        provider="fake",
        model="fake-model",
        prompt_version="prompt-v1",
        tool_contract_version="tools-v1",
        knowledge_version="knowledge-v1",
    )


def test_single_case_runs_and_writes_machine_readable_result(tmp_path):
    backend = FakeBackend()
    result = EvalRunner(dataset(), backend, metadata()).run(case_id="greeting_capabilities")

    assert result["status"] == EvalRunStatus.COMPLETED.value
    assert len(result["case_results"]) == 1
    case_result = result["case_results"][0]
    assert case_result["case_id"] == "greeting_capabilities"
    assert case_result["execution_environment"]["provider"] == "fake"
    assert case_result["status"] == CaseResultStatus.COMPLETED.value
    assert case_result["execution_class"] == ExecutionClass.PASSABLE_EXECUTION.value
    assert case_result["agent_runs"][0]["run_id"] == 101
    assert "verdict" not in case_result
    assert "evaluation" in case_result
    assert case_result["evaluation"]["final_result"] in {"PASS", "FAIL", "INVALID", "NEEDS_REVIEW"}
    assert result["evaluator_version"]
    assert result["dataset_fingerprint"].startswith("sha256:")
    assert result["case_set_fingerprint"].startswith("sha256:")
    assert result["fixture_set_fingerprint"].startswith("sha256:")
    assert backend.cleaned and backend.closed == 1

    result_path = write_result(result, tmp_path)
    decoded = json.loads(result_path.read_text(encoding="utf-8"))
    assert decoded["eval_run_id"] == result["eval_run_id"]
    assert decoded["case_results"][0]["case_id"] == "greeting_capabilities"


def test_category_filter_and_repeats_run_sequentially():
    backend = FakeBackend()
    result = EvalRunner(dataset(), backend, metadata()).run(category="order", repeats=2)

    assert len(result["case_results"]) == 4
    assert [item["repetition"] for item in result["case_results"]] == [1, 2, 1, 2]
    assert all(item["category"] == "order" for item in result["case_results"])
    assert backend.executed == [(case_id, repeat) for case_id in
                                ["multi_step_order_detail", "recent_orders"]
                                for repeat in (1, 2)]
    assert len(backend.cleaned) == 4


def test_select_cases_rejects_unknown_or_ambiguous_selector():
    loaded = dataset()
    with pytest.raises(ValueError, match="unknown Case ID"):
        select_cases(loaded, case_id="missing")
    with pytest.raises(ValueError, match="exactly one"):
        select_cases(loaded, all_cases=True, category="order")


def test_missing_fixture_resource_marks_case_invalid_without_invalidating_run():
    backend = FakeBackend()
    backend.prepare_error = EvalFixtureFailure("FIXTURE_RESOURCE_MISSING", "missing product")
    result = EvalRunner(dataset(), backend, metadata()).run(case_id="greeting_capabilities")

    case_result = result["case_results"][0]
    assert result["status"] == EvalRunStatus.COMPLETED.value
    assert case_result["status"] == CaseResultStatus.INVALID.value
    assert case_result["execution_class"] == ExecutionClass.ENVIRONMENT_FAILURE.value
    assert case_result["error"]["code"] == "FIXTURE_RESOURCE_MISSING"
    assert not backend.executed
    assert not backend.cleaned


def test_runtime_failure_is_not_a_quality_verdict_or_environment_failure():
    backend = FakeBackend()
    backend.execution = CaseExecution(
        agent_runs=[{"run_id": 202, "status": "FAILED"}],
        business_final_state={},
        runtime_failure={"code": "PROVIDER_RETRY_EXHAUSTED", "error_type": "PROVIDER_ERROR"},
    )
    result = EvalRunner(dataset(), backend, metadata()).run(case_id="greeting_capabilities")

    case_result = result["case_results"][0]
    assert result["status"] == EvalRunStatus.COMPLETED.value
    assert case_result["status"] == CaseResultStatus.FAILED_TO_RUN.value
    assert case_result["execution_class"] == ExecutionClass.RUNTIME_FAILURE.value
    assert case_result["error"]["code"] == "PROVIDER_RETRY_EXHAUSTED"


def test_missing_agent_trace_invalidates_case():
    backend = FakeBackend()
    backend.execution = CaseExecution(
        agent_runs=[],
        business_final_state={},
        expected_trace_count=1,
    )
    result = EvalRunner(dataset(), backend, metadata()).run(case_id="greeting_capabilities")

    case_result = result["case_results"][0]
    assert case_result["status"] == CaseResultStatus.INVALID.value
    assert case_result["execution_class"] == ExecutionClass.TRACE_FAILURE.value
    assert case_result["error"]["code"] == "AGENT_RUN_TRACE_MISSING"


def test_cleanup_failure_invalidates_case_and_eval_run():
    backend = FakeBackend()
    backend.cleanup_error = RuntimeError("cleanup refused")
    result = EvalRunner(dataset(), backend, metadata()).run(case_id="greeting_capabilities")

    assert result["status"] == EvalRunStatus.INVALID.value
    case_result = result["case_results"][0]
    assert case_result["status"] == CaseResultStatus.INVALID.value
    assert case_result["execution_class"] == ExecutionClass.ENVIRONMENT_FAILURE.value
    assert case_result["error"]["code"] == "FIXTURE_CLEANUP_FAILED"


def test_public_environment_failure_marks_entire_eval_run_invalid():
    backend = FakeBackend()
    backend.environment_error = EvalEnvironmentFailure(
        "PROVIDER_CONFIGURATION_MISSING", "provider key absent"
    )
    result = EvalRunner(dataset(), backend, metadata()).run(case_id="greeting_capabilities")

    assert result["status"] == EvalRunStatus.INVALID.value
    assert result["error"]["code"] == "PROVIDER_CONFIGURATION_MISSING"
    assert result["case_results"] == []
    assert backend.closed == 1
    assert not backend.prepared


def test_missing_provider_configuration_exits_before_database_or_provider_start():
    settings = Settings(
        _env_file=None,
        postgres_password="placeholder-not-used",
        deepseek_api_key=None,
    )
    backend = RealEvalBackend(settings)

    with pytest.raises(EvalEnvironmentFailure) as error:
        backend.check_environment()

    assert error.value.code == "PROVIDER_CONFIGURATION_MISSING"
    assert backend.client is None
    assert backend.provider is None
