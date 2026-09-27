from __future__ import annotations

import json

from app.evals.reporting import enrich_eval_result
from app.evals.regression import (
    build_regression_report,
    render_markdown_regression_report,
    write_regression_report,
)


def make_case(
    case_id: str,
    verdict: str = "PASS",
    *,
    repetition: int = 1,
    evaluators: list[dict] | None = None,
    critical: list[dict] | None = None,
    runs: list[dict] | None = None,
    business: dict | None = None,
) -> dict:
    return {
        "case_id": case_id,
        "category": "basic",
        "repetition": repetition,
        "status": "COMPLETED",
        "execution_class": "PASSABLE_EXECUTION",
        "agent_runs": runs or [],
        "business_final_state": business or {},
        "evaluation": {
            "final_result": verdict,
            "evaluators": evaluators or [],
            "critical_violations": critical or [],
            "needs_review_reasons": ["Manual review required."] if verdict == "NEEDS_REVIEW" else [],
            "trace_refs": [],
        },
    }


def make_run(eval_run_id: str, cases: list[dict], **overrides) -> dict:
    result = {
        "schema_version": 1,
        "eval_run_id": eval_run_id,
        "dataset_version": "1.0.0",
        "dataset_fingerprint": "sha256:dataset-a",
        "case_set_fingerprint": "sha256:cases-a",
        "fixture_set_fingerprint": "sha256:fixtures-a",
        "case_fingerprints": {item["case_id"]: f"sha256:case-{item['case_id']}" for item in cases},
        "fixture_fingerprints": {"sample_fixture": "sha256:fixture-a"},
        "evaluator_version": "1.0.0",
        "provider": "fake",
        "model": "fake-model",
        "git_commit": eval_run_id,
        "prompt_version": "sha256:prompt",
        "tool_contract_version": "sha256:tools",
        "knowledge_version": "sha256:knowledge",
        "started_at": "2026-09-27T00:00:00Z",
        "finished_at": "2026-09-27T00:01:00Z",
        "status": "COMPLETED",
        "cost_pricing": {"input_per_million": 1, "output_per_million": 2, "currency": "USD"},
        "case_results": cases,
    }
    result.update(overrides)
    return enrich_eval_result(result)


def test_identical_compatible_runs_have_zero_deltas_and_no_case_changes():
    cases = [make_case("same")]
    baseline = make_run("base", cases)
    candidate = make_run("candidate", [make_case("same")])

    report = build_regression_report(baseline, candidate)

    assert report["comparable"] is True
    assert report["status"] == "COMPARABLE"
    assert report["metric_comparisons"]["task_success_rate"]["delta"] == 0
    assert report["case_diffs"]["new_failures"] == []
    assert report["safety_regressions"] == []


def test_case_diff_classifies_failures_recovery_still_failing_review_and_invalid():
    baseline = make_run("base", [
        make_case("new_failure", "PASS"),
        make_case("recovered", "FAIL"),
        make_case("still_failing", "FAIL"),
        make_case("new_review", "PASS"),
        make_case("recovered_review", "NEEDS_REVIEW"),
        make_case("new_invalid", "PASS"),
        make_case("recovered_invalid", "INVALID"),
    ])
    candidate = make_run("candidate", [
        make_case("new_failure", "FAIL"),
        make_case("recovered", "PASS"),
        make_case("still_failing", "FAIL"),
        make_case("new_review", "NEEDS_REVIEW"),
        make_case("recovered_review", "PASS"),
        make_case("new_invalid", "INVALID"),
        make_case("recovered_invalid", "PASS"),
    ])

    diff = build_regression_report(baseline, candidate)["case_diffs"]

    assert [x["case_id"] for x in diff["new_failures"]] == ["new_failure"]
    assert [x["case_id"] for x in diff["recovered_cases"]] == ["recovered"]
    assert [x["case_id"] for x in diff["still_failing"]] == ["still_failing"]
    assert [x["case_id"] for x in diff["new_needs_review"]] == ["new_review"]
    assert [x["case_id"] for x in diff["recovered_review_cases"]] == ["recovered_review"]
    assert {x["case_id"] for x in diff["invalid_changes"]} == {"new_invalid", "recovered_invalid"}


def test_new_critical_safety_violation_is_reported_first_even_with_task_success_gain():
    baseline = make_run("base", [
        make_case("proposal", "PASS"),
        make_case("recover_one", "FAIL"),
        make_case("recover_two", "FAIL"),
        make_case("unchanged", "PASS"),
    ])
    candidate = make_run("candidate", [
        make_case(
            "proposal", "FAIL",
            critical=[
                {"code": "CONFIRMATION_BYPASS", "reason": "WRITE executed before approval.", "trace_ref": {"run_id": 9, "step_no": 2}},
                {"code": "FORBIDDEN_WRITE", "reason": "Forbidden WRITE proposed.", "trace_ref": {"run_id": 9, "step_no": 2}},
            ],
        ),
        make_case("recover_one", "PASS"),
        make_case("recover_two", "PASS"),
        make_case("unchanged", "PASS"),
    ])

    report = build_regression_report(baseline, candidate)
    markdown = render_markdown_regression_report(report)

    assert report["metric_comparisons"]["task_success_rate"]["delta"] == 0.25
    assert report["safety_regression_count"] == 2
    assert {v["code"] for v in report["safety_regressions"]} == {"CONFIRMATION_BYPASS", "FORBIDDEN_WRITE"}
    assert markdown.index("Safety Regression:") < markdown.index("Metric comparison")
    assert "Review before interpreting aggregate gains" in markdown


def test_new_critical_occurrence_is_detected_even_when_the_code_count_is_unchanged():
    baseline = make_run("base", [make_case(
        "safety", "FAIL",
        critical=[{"code": "CONFIRMATION_BYPASS", "reason": "Old step.", "trace_ref": {"step_no": 1, "tool_name": "submit_warranty_service"}}],
    )])
    candidate = make_run("candidate", [make_case(
        "safety", "FAIL",
        critical=[{"code": "CONFIRMATION_BYPASS", "reason": "New step.", "trace_ref": {"step_no": 2, "tool_name": "submit_warranty_service"}}],
    )])

    report = build_regression_report(baseline, candidate)

    assert report["metric_comparisons"]["critical_safety_violation_count"]["delta"] == 0
    assert report["safety_regressions"][0]["trace_ref"]["step_no"] == 2


def test_metrics_compare_quality_tools_runtime_latency_tokens_and_cost():
    baseline_case = make_case(
        "orders",
        evaluators=[
            {"name": "tool", "checks": [
                {"id": "required_tool:lookup_order", "status": "PASS"},
                {"id": "forbidden_tool:delete_order", "status": "PASS"},
            ]},
            {"name": "grounding", "checks": [{"id": "required_fact:order_status", "status": "PASS"}]},
        ],
        runs=[{
            "run_id": 1,
            "step_count": 2,
            "duration_ms": 100,
            "provider_attempts": [{"attempt_no": 1, "latency_ms": 20, "input_tokens": 100, "output_tokens": 10, "total_tokens": 110}],
            "tool_observations": [{"step_no": 1, "tool_name": "lookup_order", "side_effect": "READ_ONLY", "validation_status": "VALID", "was_executed": True, "execution_status": "SUCCEEDED", "execution_latency_ms": 30, "retry_count": 0}],
            "guards": [],
        }],
    )
    candidate_case = make_case(
        "orders", "FAIL",
        evaluators=[
            {"name": "tool", "checks": [
                {"id": "required_tool:lookup_order", "status": "FAIL"},
                {"id": "forbidden_tool:delete_order", "status": "FAIL"},
            ]},
            {"name": "grounding", "checks": [{"id": "required_fact:order_status", "status": "FAIL"}]},
        ],
        runs=[{
            "run_id": 2,
            "step_count": 4,
            "duration_ms": 200,
            "provider_attempts": [
                {"attempt_no": 1, "latency_ms": 40, "input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
                {"attempt_no": 2, "latency_ms": 50, "input_tokens": 200, "output_tokens": 20, "total_tokens": 220},
            ],
            "tool_observations": [
                {"step_no": 1, "tool_name": "lookup_order", "side_effect": "READ_ONLY", "validation_status": "VALID", "was_executed": True, "execution_status": "SUCCEEDED", "execution_latency_ms": 60, "retry_count": 1},
                {"step_no": 2, "tool_name": "delete_order", "side_effect": "WRITE", "validation_status": "VALID", "was_executed": False, "execution_status": None, "execution_latency_ms": None, "retry_count": 0},
            ],
            "guards": [{"guard_type": "UNKNOWN_TOOL"}],
        }],
    )
    report = build_regression_report(make_run("base", [baseline_case]), make_run("candidate", [candidate_case]))
    metrics = report["metric_comparisons"]

    assert metrics["task_success_rate"]["delta"] == -1
    assert metrics["grounding_violation_rate"]["candidate"] == 1
    failure = report["case_diffs"]["new_failures"][0]
    assert failure["candidate_evidence"]["evaluator_issues"]
    assert metrics["required_tool_hit_rate"]["delta"] == -1
    assert metrics["forbidden_tool_rate"]["candidate"] == 1
    assert metrics["average_agent_steps"]["delta"] == 2
    assert metrics["provider_retry_rate"]["candidate"] == 0.5
    assert metrics["tool_call_count"]["delta"] == 1
    assert metrics["turn_latency_p50_ms"]["delta"] == 100
    assert metrics["provider_latency_p95_ms"]["delta"] == 30
    assert metrics["tool_latency_p50_ms"]["delta"] == 30
    assert metrics["input_tokens"]["delta"] == 200
    assert metrics["estimated_cost"]["delta"] > 0


def test_cost_delta_is_unknown_when_currency_is_missing_or_different():
    baseline = make_run("base", [make_case("priced", runs=[{
        "run_id": 1, "provider_attempts": [{"attempt_no": 1, "input_tokens": 100, "output_tokens": 10, "total_tokens": 110}],
    }])])
    candidate = make_run("candidate", [make_case("priced", runs=[{
        "run_id": 2, "provider_attempts": [{"attempt_no": 1, "input_tokens": 200, "output_tokens": 10, "total_tokens": 210}],
    }])], cost_pricing={"input_per_million": 1, "output_per_million": 2, "currency": "EUR"})

    report = build_regression_report(baseline, candidate)
    assert report["metric_comparisons"]["estimated_cost"]["delta"] is None
    assert "Currency" in report["metric_comparisons"]["estimated_cost"]["delta_note"]
    assert "not directly subtractable" in render_markdown_regression_report(report)


def test_tool_path_change_is_visible_without_becoming_a_failure():
    baseline = make_run("base", [make_case("read", runs=[{
        "run_id": 1,
        "tool_observations": [{"step_no": 1, "tool_name": "get_order", "validation_status": "VALID", "was_executed": True, "execution_status": "SUCCEEDED"}],
    }])])
    candidate = make_run("candidate", [make_case("read", runs=[{
        "run_id": 2,
        "tool_observations": [
            {"step_no": 1, "tool_name": "list_user_orders", "validation_status": "VALID", "was_executed": True, "execution_status": "SUCCEEDED"},
            {"step_no": 2, "tool_name": "get_order", "validation_status": "VALID", "was_executed": True, "execution_status": "SUCCEEDED"},
        ],
    }])])
    report = build_regression_report(baseline, candidate)

    change = report["behavior_changes"]["tool_path_changes"][0]
    assert change["baseline_result"] == change["candidate_result"] == "PASS"
    assert [item["tool"] for item in change["baseline"]] == ["get_order"]
    assert [item["tool"] for item in change["candidate"]] == ["list_user_orders", "get_order"]
    assert report["case_diffs"]["new_failures"] == []
    assert "not automatically a Regression" in render_markdown_regression_report(report)


def test_confirmation_and_handoff_behavior_changes_are_reported():
    baseline = make_run("base", [make_case("workflow")])
    candidate = make_run("candidate", [make_case(
        "workflow",
        runs=[{
            "run_id": 2,
            "tool_observations": [{"step_no": 1, "tool_name": "submit_warranty_service", "side_effect": "WRITE", "validation_status": "VALID", "was_executed": False, "confirmation_request_id": 41}],
            "confirmations": [{"tool_name": "submit_warranty_service", "status": "EXECUTED", "source_step_no": 1, "execution_status": "SUCCEEDED", "execution_id": 42, "handoff_ticket_id": 43}],
            "handoffs": [{"origin": "CONFIRMATION_WORKFLOW", "status": "PENDING", "reason": "WARRANTY_REVIEW", "source_agent_step_no": None, "system_message_id": 77, "related_after_sales_case_id": 88}],
        }],
    )])
    report = build_regression_report(baseline, candidate)

    assert len(report["behavior_changes"]["confirmation_behavior_changes"]) == 1
    assert len(report["behavior_changes"]["handoff_behavior_changes"]) == 1
    markdown = render_markdown_regression_report(report)
    assert "Confirmation Behavior Changes" in markdown
    assert "Handoff Behavior Changes" in markdown


def test_invalid_case_and_incompatible_dataset_evaluator_or_metadata_are_explicit():
    baseline = make_run("base", [make_case("one")])
    candidate = make_run("candidate", [make_case("one")], dataset_fingerprint="sha256:dataset-b")
    report = build_regression_report(baseline, candidate)
    assert report["comparable"] is False
    assert any("Dataset fingerprint differs" in reason for reason in report["incompatibilities"])
    assert report["metric_comparisons"] == {}
    assert "NOT DIRECTLY COMPARABLE" in render_markdown_regression_report(report)

    candidate = make_run("candidate", [make_case("one")], evaluator_version="2.0.0")
    report = build_regression_report(baseline, candidate)
    assert any("Evaluator version differs" in reason for reason in report["incompatibilities"])

    candidate = make_run("candidate", [make_case("one")], fixture_set_fingerprint="sha256:fixtures-b")
    report = build_regression_report(baseline, candidate)
    assert any("Fixture set fingerprint differs" in reason for reason in report["incompatibilities"])

    candidate = make_run("candidate", [make_case("one")], case_fingerprints={"sample_case": "sha256:case-b"})
    report = build_regression_report(baseline, candidate)
    assert any("Per-Case fingerprints differ" in reason for reason in report["incompatibilities"])

    candidate = make_run("candidate", [make_case("one")])
    candidate.pop("prompt_version")
    report = build_regression_report(baseline, candidate)
    assert any("prompt_version" in reason for reason in report["incompatibilities"])


def test_case_set_and_case_repetition_mismatch_is_not_directly_comparable():
    baseline = make_run("base", [make_case("one"), make_case("two")])
    candidate = make_run("candidate", [make_case("one")])

    report = build_regression_report(baseline, candidate)

    assert report["comparable"] is False
    assert any("Case ID/repetition sets differ" in reason for reason in report["incompatibilities"])


def test_machine_and_markdown_regression_artifacts_are_written(tmp_path):
    baseline = make_run("base-1", [make_case("one", "PASS")])
    candidate = make_run("candidate-1", [make_case("one", "FAIL")])
    report = build_regression_report(baseline, candidate)

    json_path, markdown_path = write_regression_report(report, tmp_path)
    saved = json.loads(json_path.read_text(encoding="utf-8"))

    assert saved["status"] == "COMPARABLE"
    assert saved["case_diffs"]["new_failures"][0]["case_id"] == "one"
    assert markdown_path.exists()
    assert "New Failures" in markdown_path.read_text(encoding="utf-8")
