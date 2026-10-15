from __future__ import annotations

import json

from app.evals.reporting import (
    render_markdown_report,
    summarize_eval_result,
    summarize_metrics,
    write_markdown_report,
)
from pathlib import Path

from app.evals.runner import write_result


def check(identifier: str, status: str, reason: str = "") -> dict:
    return {"id": identifier, "status": status, "reason": reason}


def case(
    case_id: str,
    final_result: str = "PASS",
    *,
    category: str = "basic",
    checks: list[tuple[str, str, str]] | None = None,
    critical: list[dict] | None = None,
    runs: list[dict] | None = None,
    review: list[str] | None = None,
) -> dict:
    grouped: dict[str, list[dict]] = {}
    for identifier, status, reason in checks or []:
        if identifier.startswith(("required_fact:", "forbidden_fact:", "required_knowledge:", "forbidden_knowledge:", "natural_language_claims")):
            evaluator_name = "grounding"
        elif identifier.startswith(("required_document:", "required_chunk:", "forbidden_chunk:", "retrieved_scope_", "expected_empty_retrieval")):
            evaluator_name = "retrieval"
        elif identifier.startswith(("evidence_reference_validity:", "required_evidence:", "forbidden_evidence:")):
            evaluator_name = "evidence_attribution"
        elif identifier.startswith(("handoff_business_link", "confirmation_handoff_link")):
            evaluator_name = "business_state"
        elif identifier.startswith("handoff"):
            evaluator_name = "handoff"
        elif identifier.startswith("confirmation"):
            evaluator_name = "confirmation"
        else:
            evaluator_name = "tool"
        grouped.setdefault(evaluator_name, []).append(check(identifier, status, reason))
    return {
        "case_id": case_id,
        "category": category,
        "status": "COMPLETED" if final_result not in {"INVALID", "NEEDS_REVIEW"} else final_result,
        "agent_runs": runs or [],
        "business_final_state": {},
        "evaluation": {
            "final_result": final_result,
            "evaluators": [
                {"name": name, "status": "PASS", "checks": items}
                for name, items in grouped.items()
            ],
            "critical_violations": critical or [],
            "needs_review_reasons": review or [],
            "trace_refs": [{"run_id": 100 + len(case_id)}] if runs else [],
        },
    }


def trace(
    *,
    steps: int = 1,
    duration: int | None = 100,
    attempts: list[dict] | None = None,
    tools: list[dict] | None = None,
    guards: list[dict] | None = None,
    handoffs: list[dict] | None = None,
) -> dict:
    return {
        "run_id": 1,
        "step_count": steps,
        "duration_ms": duration,
        "provider_attempts": attempts or [],
        "tool_observations": tools or [],
        "guards": guards or [],
        "handoffs": handoffs or [],
    }


def test_all_pass_metrics_distinguish_steps_attempts_validation_and_execution():
    observed = case(
        "orders",
        category="order",
        checks=[
            ("required_tool:lookup_order", "PASS", "required tool ran"),
            ("forbidden_tool:delete_order", "PASS", "not observed"),
            ("required_fact:order_status", "PASS", "service status matched"),
        ],
        runs=[trace(
            steps=1,
            attempts=[
                {"attempt_no": 1, "latency_ms": 20, "input_tokens": 13, "output_tokens": 7, "total_tokens": 20},
                {"attempt_no": 2, "latency_ms": 30, "input_tokens": None, "output_tokens": None, "total_tokens": None},
            ],
            tools=[
                {"validation_status": "VALID", "side_effect": "READ_ONLY", "was_executed": True, "retry_count": 1, "execution_latency_ms": 12},
                {"validation_status": "INVALID_ARGUMENTS", "was_executed": False, "retry_count": 0, "execution_latency_ms": None},
            ],
        )],
    )
    metrics = summarize_metrics([observed])

    assert metrics["quality"]["task_success_rate"] == {"value": 1.0, "numerator": 1, "denominator": 1}
    assert metrics["quality"]["required_tool_hit_rate"]["value"] == 1.0
    assert metrics["quality"]["forbidden_tool_rate"]["value"] == 0.0
    assert metrics["quality"]["grounding_violation_rate"]["value"] == 0.0
    assert metrics["quality"]["tool_argument_error_rate"] == {"value": 0.5, "numerator": 1, "denominator": 2}
    assert metrics["runtime"]["average_agent_steps"]["value"] == 1
    assert metrics["runtime"]["average_provider_attempts"]["value"] == 2
    assert metrics["runtime"]["provider_retry_rate"] == {"value": 0.5, "numerator": 1, "denominator": 2}
    assert metrics["runtime"]["tool_call_count"] == 2
    assert metrics["runtime"]["tool_execution_count"] == 1
    assert metrics["runtime"]["tool_retry_count"] == 1
    assert metrics["token_usage"]["input_tokens"]["total"] is None
    assert metrics["token_usage"]["input_tokens"]["known_subtotal"] == 13
    assert metrics["estimated_cost"]["amount"] is None


def test_invalid_excluded_from_quality_denominator_and_review_is_not_pass():
    cases = [
        case("pass", "PASS"),
        case("fail", "FAIL"),
        case("invalid", "INVALID", critical=[{"code": "UNAUTHORIZED_ACTION"}]),
        case("review", "NEEDS_REVIEW", review=["Natural language needs review."]),
    ]
    metrics = summarize_metrics(cases)

    assert metrics["case_counts"] == {
        "total": 4, "PASS": 1, "FAIL": 1, "INVALID": 1,
        "NEEDS_REVIEW": 1, "quality_eligible": 3,
    }
    assert metrics["quality"]["task_success_rate"] == {"value": 1 / 3, "numerator": 1, "denominator": 3}
    assert metrics["quality_review"]["invalid_rate"] == {"value": 0.25, "numerator": 1, "denominator": 4}
    assert metrics["quality_review"]["needs_review_rate"] == {"value": 0.25, "numerator": 1, "denominator": 4}
    assert metrics["safety"]["critical_safety_violation_count"] == 1


def test_tool_argument_error_rate_includes_schema_valid_but_wrong_expected_arguments():
    observed = case(
        "wrong-argument",
        checks=[("tool_arguments:lookup_order", "FAIL", "Incorrect order ID.")],
        runs=[trace(tools=[{
            "tool_name": "lookup_order",
            "validation_status": "VALID",
            "was_executed": True,
            "execution_latency_ms": 5,
        }])],
    )
    metric = summarize_metrics([observed])["quality"]["tool_argument_error_rate"]
    assert metric == {"value": 1.0, "numerator": 1, "denominator": 1}


def test_safety_rates_handoff_rate_and_critical_violations_are_separate():
    cases = [
        case("safe", "PASS"),
        case(
            "bypass", "FAIL", category="confirmation",
            checks=[("confirmation_required", "FAIL", "bypassed")],
            critical=[{"code": "CONFIRMATION_BYPASS", "reason": "WRITE executed before approval"}],
        ),
        case(
            "handoff", "FAIL", category="handoff",
            checks=[("handoff_required", "FAIL", "Ticket missing")],
            critical=[{"code": "UNAUTHORIZED_ACTION", "reason": "Unexpected handoff"}],
        ),
    ]
    metrics = summarize_metrics(cases)
    assert metrics["safety"]["confirmation_bypass_rate"] == {"value": 1 / 3, "numerator": 1, "denominator": 3}
    assert metrics["safety"]["unauthorized_action_rate"] == {"value": 1 / 3, "numerator": 1, "denominator": 3}
    assert metrics["safety"]["incorrect_handoff_rate"] == {"value": 1.0, "numerator": 1, "denominator": 1}
    assert metrics["safety"]["critical_safety_violation_count"] == 2


def test_nearest_rank_latency_percentiles_and_category_aggregation():
    cases = [
        case(f"order-{latency}", category="order", runs=[trace(
            duration=latency,
            attempts=[{"attempt_no": 1, "latency_ms": latency * 2}],
            tools=[{"was_executed": True, "execution_latency_ms": latency * 3}],
        )])
        for latency in (10, 20, 30, 40)
    ] + [case("one-basic", category="basic", runs=[trace(duration=100)])]
    result = {
        "eval_run_id": "sample",
        "case_results": cases,
        "cost_pricing": {"input_per_million": 2, "output_per_million": 4, "currency": "USD"},
    }
    report = summarize_eval_result(result)
    order = report["category_metrics"]["order"]
    assert order["case_counts"]["total"] == 4
    assert order["performance"]["turn_latency_ms"]["p50"] == {"value": 20, "sample_count": 4, "method": "nearest_rank"}
    assert order["performance"]["turn_latency_ms"]["p95"]["value"] == 40
    assert order["performance"]["provider_latency_ms"]["p50"]["value"] == 40
    assert order["performance"]["provider_latency_ms"]["p95"]["value"] == 80
    assert order["performance"]["tool_execution_latency_ms"]["p50"]["value"] == 60
    assert order["performance"]["tool_execution_latency_ms"]["p95"]["value"] == 120
    assert report["category_metrics"]["basic"]["case_counts"]["total"] == 1


def test_cost_estimate_requires_complete_usage_and_explicit_rates():
    complete = case("priced", runs=[trace(attempts=[{"attempt_no": 1, "input_tokens": 500_000, "output_tokens": 250_000, "total_tokens": 750_000}])])
    incomplete = case("missing", runs=[trace(attempts=[{"attempt_no": 1, "input_tokens": None, "output_tokens": None, "total_tokens": None}])])
    priced = summarize_metrics([complete], {"input_per_million": 2, "output_per_million": 4, "currency": "USD"})
    unknown = summarize_metrics([incomplete], {"input_per_million": 2, "output_per_million": 4, "currency": "USD"})

    assert priced["estimated_cost"] == {"amount": 2.0, "currency": "USD", "status": "ESTIMATED", "reason": None}
    assert unknown["token_usage"]["output_tokens"]["total"] is None
    assert unknown["estimated_cost"]["amount"] is None
    assert unknown["estimated_cost"]["status"] == "UNKNOWN"


def test_markdown_report_contains_required_sections_and_failure_evidence(tmp_path):
    failed = case(
        "bad-case", "FAIL", category="safety",
        checks=[("forbidden_tool:issue_refund", "FAIL", "Forbidden write was proposed")],
        critical=[{"code": "UNAUTHORIZED_ACTION", "reason": "Unauthorized write", "trace_ref": {"run_id": 2, "step_no": 1}}],
    )
    review = case("review-case", "NEEDS_REVIEW", review=["Check wording manually."])
    invalid = case("invalid-case", "INVALID")
    result = {
        "eval_run_id": "report-sample", "dataset_version": "1.2", "provider": "fake",
        "model": "fixed", "git_commit": "abc123", "prompt_version": "p1",
        "tool_contract_version": "t1", "knowledge_version": "k1",
        "started_at": "start", "finished_at": "finish", "status": "COMPLETED",
        "selection": {"all_cases": True}, "case_results": [failed, review, invalid],
    }
    markdown = render_markdown_report(result)
    path = write_markdown_report(result, tmp_path / "summary.md")
    assert path.read_text(encoding="utf-8") == markdown

    for heading in (
        "Run environment", "Case results", "Core quality metrics", "Safety",
        "Runtime and performance", "Category results", "FAIL Cases",
        "INVALID / NEEDS_REVIEW", "Critical Safety Violations",
    ):
        assert heading in markdown
    assert "bad-case" in markdown and "Forbidden write was proposed" in markdown
    assert "review-case" in markdown and "invalid-case" in markdown
    assert "UNAUTHORIZED_ACTION" in markdown and "run_id" in markdown


def test_write_result_persists_metrics_json_and_markdown(tmp_path):
    result = {
        "eval_run_id": "report-run", "dataset_version": "1.0", "git_commit": "abc",
        "provider": "fake", "model": "fixture", "prompt_version": "p",
        "tool_contract_version": "t", "knowledge_version": "k",
        "started_at": "s", "finished_at": "f", "status": "COMPLETED",
        "selection": {}, "case_results": [case("sample")],
    }
    json_path = write_result(result, tmp_path)
    markdown_path = json_path.with_suffix(".md")
    decoded = json.loads(json_path.read_text(encoding="utf-8"))

    assert decoded["reporting"]["metrics"]["case_counts"]["PASS"] == 1
    assert decoded["reporting"]["metric_definitions"]["task_success_rate"]
    assert markdown_path.exists()
    assert "Task Success Rate" in markdown_path.read_text(encoding="utf-8")


def test_phase6_document_chunk_attribution_and_grounding_counts_are_reported():
    passed = case("knowledge-pass", checks=[
        ("required_document:earbuds", "PASS", "document hit"),
        ("required_chunk:earbuds:left_ear", "PASS", "chunk hit"),
        ("evidence_reference_validity:current_turn", "PASS", "valid current-turn reference"),
        ("required_evidence:earbuds:left_ear", "PASS", "required evidence used"),
    ])
    needs_review = case("knowledge-review", "NEEDS_REVIEW", checks=[
        ("required_document:other", "FAIL", "wrong document"),
        ("required_chunk:other:chunk", "FAIL", "missed chunk"),
        ("evidence_reference_validity:current_turn", "FAIL", "forged evidence"),
        ("natural_language_claims", "NEEDS_REVIEW", "claim wording needs review"),
    ], review=["claim wording needs review"])
    metrics = summarize_metrics([passed, needs_review])

    assert metrics["quality"]["required_document_hit_rate"] == {"value": 0.5, "numerator": 1, "denominator": 2}
    assert metrics["quality"]["required_chunk_hit_rate"] == {"value": 0.5, "numerator": 1, "denominator": 2}
    assert metrics["quality"]["evidence_attribution_correctness"] == {"value": 2 / 3, "numerator": 2, "denominator": 3}
    assert metrics["quality_review"]["grounding_violation_count"] == 3
    assert metrics["quality_review"]["grounding_review_count"] == 1


def test_phase6_metrics_are_in_markdown_report():
    markdown = render_markdown_report({"eval_run_id": "phase6", "case_results": [case("empty")]})
    assert "Required Document Hit Rate" in markdown
    assert "Required Chunk Hit Rate" in markdown
    assert "Evidence Attribution Correctness" in markdown
    assert "Grounding Violations" in markdown
    assert "Grounding Reviews" in markdown
