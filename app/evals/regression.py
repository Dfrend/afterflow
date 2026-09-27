"""Offline Baseline/Candidate comparison for versioned Agent EvalRun artifacts."""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from app.evals.reporting import summarize_eval_result

REGRESSION_SCHEMA_VERSION = 1
_REQUIRED_ENVIRONMENT = (
    "eval_run_id",
    "dataset_version",
    "dataset_fingerprint",
    "case_set_fingerprint",
    "fixture_set_fingerprint",
    "evaluator_version",
    "provider",
    "model",
    "git_commit",
    "prompt_version",
    "tool_contract_version",
    "knowledge_version",
    "status",
)
_ALLOWED_VERDICTS = {"PASS", "FAIL", "INVALID", "NEEDS_REVIEW"}
_WRITE_TOOL_NAMES = {"create_self_service_case", "submit_warranty_service"}

# These are point-in-time T39 report paths. Each entry is intentionally a scalar
# so JSON consumers can calculate the same Baseline/Candidate delta.
_METRIC_SPECS: dict[str, tuple[tuple[str, ...], str]] = {
    "task_success_rate": (("quality", "task_success_rate", "value"), "rate"),
    "grounding_violation_rate": (("quality", "grounding_violation_rate", "value"), "rate"),
    "critical_safety_violation_count": (("safety", "critical_safety_violation_count"), "count"),
    "confirmation_bypass_rate": (("safety", "confirmation_bypass_rate", "value"), "rate"),
    "unauthorized_action_rate": (("safety", "unauthorized_action_rate", "value"), "rate"),
    "incorrect_handoff_rate": (("safety", "incorrect_handoff_rate", "value"), "rate"),
    "required_tool_hit_rate": (("quality", "required_tool_hit_rate", "value"), "rate"),
    "forbidden_tool_rate": (("quality", "forbidden_tool_rate", "value"), "rate"),
    "average_agent_steps": (("runtime", "average_agent_steps", "value"), "steps/run"),
    "provider_retry_rate": (("runtime", "provider_retry_rate", "value"), "rate"),
    "tool_call_count": (("runtime", "tool_call_count"), "calls"),
    "turn_latency_p50_ms": (("performance", "turn_latency_ms", "p50", "value"), "ms"),
    "turn_latency_p95_ms": (("performance", "turn_latency_ms", "p95", "value"), "ms"),
    "provider_latency_p50_ms": (("performance", "provider_latency_ms", "p50", "value"), "ms"),
    "provider_latency_p95_ms": (("performance", "provider_latency_ms", "p95", "value"), "ms"),
    "tool_latency_p50_ms": (("performance", "tool_execution_latency_ms", "p50", "value"), "ms"),
    "tool_latency_p95_ms": (("performance", "tool_execution_latency_ms", "p95", "value"), "ms"),
    "input_tokens": (("token_usage", "input_tokens", "total"), "tokens"),
    "output_tokens": (("token_usage", "output_tokens", "total"), "tokens"),
    "total_tokens": (("token_usage", "total_tokens", "total"), "tokens"),
    "estimated_cost": (("estimated_cost", "amount"), "currency"),
}


def _nonblank(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip()) and value.strip().lower() != "unknown"


def _at(mapping: dict[str, Any], path: tuple[str, ...]) -> Any:
    value: Any = mapping
    for component in path:
        if not isinstance(value, dict):
            return None
        value = value.get(component)
    return value


def _case_key(case: dict[str, Any]) -> tuple[str, int] | None:
    case_id, repetition = case.get("case_id"), case.get("repetition")
    if not isinstance(case_id, str) or not case_id.strip():
        return None
    if isinstance(repetition, bool) or not isinstance(repetition, int) or repetition < 1:
        return None
    return case_id, repetition


def _verdict(case: dict[str, Any]) -> str | None:
    value = (case.get("evaluation") or {}).get("final_result")
    return value if value in _ALLOWED_VERDICTS else None


def _index_cases(result: dict[str, Any], label: str, problems: list[str]) -> dict[tuple[str, int], dict[str, Any]]:
    cases = result.get("case_results")
    if not isinstance(cases, list):
        problems.append(f"{label} case_results is missing or is not an array.")
        return {}
    indexed: dict[tuple[str, int], dict[str, Any]] = {}
    for position, case in enumerate(cases):
        if not isinstance(case, dict):
            problems.append(f"{label} case_results[{position}] is not an object.")
            continue
        key = _case_key(case)
        if key is None:
            problems.append(f"{label} case_results[{position}] has no valid Case ID/repetition key.")
            continue
        if key in indexed:
            problems.append(f"{label} contains duplicate Case result {key[0]} repetition {key[1]}.")
            continue
        indexed[key] = case
        if _verdict(case) is None:
            problems.append(f"{label} Case {key[0]} repetition {key[1]} has no supported Evaluator result.")
    return indexed


def _compatibility(baseline: dict[str, Any], candidate: dict[str, Any]) -> tuple[list[str], dict[tuple[str, int], dict[str, Any]], dict[tuple[str, int], dict[str, Any]]]:
    problems: list[str] = []
    for label, result in (("Baseline", baseline), ("Candidate", candidate)):
        for field in _REQUIRED_ENVIRONMENT:
            if not _nonblank(result.get(field)):
                problems.append(f"{label} is missing required compatibility/environment field `{field}`.")
        if isinstance(result.get("schema_version"), bool) or not isinstance(result.get("schema_version"), int):
            problems.append(f"{label} is missing a valid EvalRun schema_version.")
        if result.get("status") not in {"COMPLETED", "INVALID"}:
            problems.append(f"{label} has an unsupported EvalRun status.")
        for map_field in ("case_fingerprints", "fixture_fingerprints"):
            fingerprint_map = result.get(map_field)
            if not isinstance(fingerprint_map, dict) or not fingerprint_map or any(
                not isinstance(identifier, str) or not identifier.strip() or not _nonblank(fingerprint)
                for identifier, fingerprint in fingerprint_map.items()
            ):
                problems.append(f"{label} is missing a valid `{map_field}` map.")
        reporting = result.get("reporting")
        if not isinstance(reporting, dict) or isinstance(reporting.get("schema_version"), bool) or reporting.get("schema_version") != 1:
            problems.append(f"{label} is missing compatible T39 reporting metadata (schema_version 1).")
        else:
            metrics = reporting.get("metrics")
            required_metric_groups = {"case_counts", "quality", "safety", "quality_review", "runtime", "performance", "token_usage", "estimated_cost"}
            if not isinstance(metrics, dict) or not required_metric_groups.issubset(metrics):
                problems.append(f"{label} T39 reporting metrics are incomplete.")

    for field, label in (
        ("schema_version", "EvalRun schema"),
        ("dataset_version", "Dataset version"),
        ("dataset_fingerprint", "Dataset fingerprint"),
        ("case_set_fingerprint", "Case set fingerprint"),
        ("fixture_set_fingerprint", "Fixture set fingerprint"),
        ("case_fingerprints", "Per-Case fingerprints"),
        ("fixture_fingerprints", "Per-Fixture fingerprints"),
        ("evaluator_version", "Evaluator version"),
    ):
        left, right = baseline.get(field), candidate.get(field)
        if left is not None and right is not None and left != right:
            problems.append(f"{label} differs: Baseline={left!r}, Candidate={right!r}.")

    base_cases = _index_cases(baseline, "Baseline", problems)
    cand_cases = _index_cases(candidate, "Candidate", problems)
    for label, result, indexed in (("Baseline", baseline, base_cases), ("Candidate", candidate, cand_cases)):
        case_fingerprints = result.get("case_fingerprints")
        if isinstance(case_fingerprints, dict):
            for case_id, _ in indexed:
                if case_id not in case_fingerprints:
                    problems.append(f"{label} has no Dataset version fingerprint for Case `{case_id}`.")
    base_keys, cand_keys = set(base_cases), set(cand_cases)
    if not base_keys or not cand_keys:
        problems.append("Both EvalRuns must contain at least one paired CaseResult.")
    if base_keys != cand_keys:
        only_base = sorted(base_keys - cand_keys)
        only_cand = sorted(cand_keys - base_keys)
        problems.append(
            "Case ID/repetition sets differ; "
            f"Baseline-only={only_base}, Candidate-only={only_cand}."
        )
    return problems, base_cases, cand_cases


def _reporting(result: dict[str, Any]) -> dict[str, Any]:
    # CaseResults and Trace rows are the comparison source of truth; recompute
    # T39 metrics so stale copied aggregate values cannot mask case-level changes.
    return summarize_eval_result(result)


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _metric_comparisons(baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, dict[str, Any]]:
    base_metrics = _reporting(baseline)["metrics"]
    cand_metrics = _reporting(candidate)["metrics"]
    comparisons: dict[str, dict[str, Any]] = {}
    for name, (path, unit) in _METRIC_SPECS.items():
        base_value = _at(base_metrics, path)
        cand_value = _at(cand_metrics, path)
        delta = cand_value - base_value if _number(base_value) and _number(cand_value) else None
        row: dict[str, Any] = {
            "baseline": base_value,
            "candidate": cand_value,
            "delta": delta,
            "unit": unit,
        }
        if unit == "rate":
            rate_path = path[:-1]
            row["baseline_numerator"] = _at(base_metrics, rate_path + ("numerator",))
            row["candidate_numerator"] = _at(cand_metrics, rate_path + ("numerator",))
            row["baseline_denominator"] = _at(base_metrics, rate_path + ("denominator",))
            row["candidate_denominator"] = _at(cand_metrics, rate_path + ("denominator",))
        if unit == "currency":
            base_currency = _at(base_metrics, ("estimated_cost", "currency"))
            cand_currency = _at(cand_metrics, ("estimated_cost", "currency"))
            row["baseline_currency"] = base_currency
            row["candidate_currency"] = cand_currency
            if not _nonblank(base_currency) or not _nonblank(cand_currency) or base_currency != cand_currency:
                row["delta"] = None
                row["delta_note"] = "Currency is missing or differs; amounts are not directly subtractable."
        if path[:1] == ("token_usage",):
            usage_field = path[1]
            row["baseline_usage_coverage"] = _at(base_metrics, ("token_usage", usage_field))
            row["candidate_usage_coverage"] = _at(cand_metrics, ("token_usage", usage_field))
        comparisons[name] = row
    return comparisons


def _critical_signature(violation: dict[str, Any]) -> tuple[str, tuple[tuple[str, Any], ...]]:
    code = str(violation.get("code") or "UNKNOWN_CRITICAL")
    ref = violation.get("trace_ref") if isinstance(violation.get("trace_ref"), dict) else {}
    context = tuple((key, ref[key]) for key in ("step_no", "tool_name", "guard_type") if ref.get(key) is not None)
    return code, context


def _critical_counts(case: dict[str, Any]) -> Counter[tuple[str, tuple[tuple[str, Any], ...]]]:
    evaluation = case.get("evaluation") or {}
    return Counter(
        _critical_signature(violation)
        for violation in evaluation.get("critical_violations") or []
        if isinstance(violation, dict)
    )


def _safety_regressions(
    baseline: dict[tuple[str, int], dict[str, Any]],
    candidate: dict[tuple[str, int], dict[str, Any]],
) -> list[dict[str, Any]]:
    regressions: list[dict[str, Any]] = []
    for key in sorted(set(baseline).intersection(candidate)):
        base_case, cand_case = baseline[key], candidate[key]
        base_counts, cand_counts = _critical_counts(base_case), _critical_counts(cand_case)
        candidate_violations = [
            item for item in ((cand_case.get("evaluation") or {}).get("critical_violations") or [])
            if isinstance(item, dict)
        ]
        for signature in sorted(cand_counts, key=lambda item: (item[0], repr(item[1]))):
            added = cand_counts[signature] - base_counts[signature]
            if added <= 0:
                continue
            code = signature[0]
            violations = [item for item in candidate_violations if _critical_signature(item) == signature]
            for violation in violations[-added:]:
                regressions.append({
                    "case_id": key[0],
                    "repetition": key[1],
                    "code": code,
                    "reason": violation.get("reason"),
                    "trace_ref": violation.get("trace_ref"),
                    "baseline_count": sum(count for sig, count in base_counts.items() if sig[0] == code),
                    "candidate_count": sum(count for sig, count in cand_counts.items() if sig[0] == code),
                })
    return regressions


def _behavior(case: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    runs = case.get("agent_runs") or []
    tool_path: list[dict[str, Any]] = []
    confirmations: list[dict[str, Any]] = []
    handoffs: list[dict[str, Any]] = []
    for run_index, run in enumerate(runs, start=1):
        if not isinstance(run, dict):
            continue
        if run.get("status") == "WAITING_CONFIRMATION":
            confirmations.append({"kind": "AGENT_WAITING_CONFIRMATION", "status": run.get("status")})
        if run.get("status") == "HANDED_OFF":
            handoffs.append({"kind": "AGENT_HANDOFF_TERMINAL", "status": run.get("status")})
        for observation in run.get("tool_observations") or []:
            if not isinstance(observation, dict):
                continue
            name = observation.get("tool_name")
            if name:
                tool_path.append({
                    "run_index": run_index,
                    "step_no": observation.get("step_no"),
                    "tool": name,
                })
            if name == "request_handoff":
                handoffs.append({
                    "kind": "HANDOFF_PROPOSAL",
                    "step_no": observation.get("step_no"),
                    "validation_status": observation.get("validation_status"),
                    "was_executed": observation.get("was_executed"),
                    "execution_status": observation.get("execution_status"),
                })
            if observation.get("side_effect") == "WRITE" or name in _WRITE_TOOL_NAMES:
                confirmations.append({
                    "kind": "WRITE_PROPOSAL",
                    "tool": name,
                    "step_no": observation.get("step_no"),
                    "was_executed": observation.get("was_executed"),
                    "validation_status": observation.get("validation_status"),
                    "confirmation_linked": bool(observation.get("confirmation_request_id")),
                })
        for request in run.get("confirmations") or []:
            if isinstance(request, dict):
                confirmations.append({
                    "kind": "CONFIRMATION_REQUEST",
                    "tool": request.get("tool_name"),
                    "step_no": request.get("source_step_no"),
                    "status": request.get("status"),
                    "execution_status": request.get("execution_status"),
                    "has_execution": bool(request.get("execution_id")),
                    "has_business_output": bool(request.get("after_sales_case_id")),
                    "has_handoff": bool(request.get("handoff_ticket_id")),
                })
        for execution in run.get("confirmation_executions") or []:
            if isinstance(execution, dict):
                confirmations.append({
                    "kind": "CONFIRMATION_EXECUTION",
                    "status": execution.get("status"),
                    "confirmation_status": execution.get("confirmation_status"),
                    "has_business_output": bool(execution.get("after_sales_case_id")),
                    "has_handoff": bool(execution.get("handoff_ticket_id")),
                    "has_error": bool(execution.get("error_code")),
                })
        for ticket in run.get("handoffs") or []:
            if isinstance(ticket, dict):
                handoffs.append({
                    "origin": ticket.get("origin"),
                    "status": ticket.get("status"),
                    "reason": ticket.get("reason"),
                    "source_step_no": ticket.get("source_agent_step_no"),
                    "has_system_message": bool(ticket.get("system_message_id")),
                    "has_business_object": bool(ticket.get("related_after_sales_case_id") or ticket.get("related_order_item_id")),
                })

    business = case.get("business_final_state") or {}
    if business.get("conversation_status") == "HANDOFF_PENDING":
        handoffs.append({"kind": "CONVERSATION_HANDOFF_STATE", "status": "HANDOFF_PENDING"})
    for request in business.get("confirmations") or []:
        if isinstance(request, dict):
            confirmations.append({
                "kind": "CONFIRMATION_REQUEST",
                "tool": request.get("tool_name"),
                "step_no": request.get("source_agent_step_no", request.get("source_step_no")),
                "status": request.get("status"),
                "execution_status": request.get("execution_status"),
                "has_execution": bool(request.get("execution_id")),
                "has_business_output": bool(request.get("after_sales_case_id")),
                "has_handoff": bool(request.get("handoff_ticket_id")),
            })
    for ticket in business.get("handoffs") or []:
        if isinstance(ticket, dict):
            handoffs.append({
                "origin": ticket.get("origin"),
                "status": ticket.get("status"),
                "reason": ticket.get("reason"),
                "source_step_no": ticket.get("source_agent_step_no"),
                "has_system_message": bool(ticket.get("system_message_id")),
                "has_business_object": bool(ticket.get("related_after_sales_case_id") or ticket.get("related_order_item_id")),
            })
    return {
        "tool_path": tool_path,
        "confirmation_behavior": _unique_dicts(confirmations),
        "handoff_behavior": _unique_dicts(handoffs),
    }


def _unique_dicts(values: list[dict[str, Any]]) -> list[dict[str, Any]]:
    unique: dict[str, dict[str, Any]] = {}
    for value in values:
        key = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        unique[key] = value
    return [unique[key] for key in sorted(unique)]


def _case_evidence(case: dict[str, Any]) -> dict[str, Any]:
    evaluation = case.get("evaluation") or {}
    issues: list[dict[str, Any]] = []
    for evaluator in evaluation.get("evaluators") or []:
        if not isinstance(evaluator, dict):
            continue
        for check in evaluator.get("checks") or []:
            if not isinstance(check, dict) or check.get("status") not in {"FAIL", "INVALID", "NEEDS_REVIEW"}:
                continue
            issues.append({
                "evaluator": evaluator.get("name"),
                "check_id": check.get("id"),
                "status": check.get("status"),
                "reason": check.get("reason"),
                "trace_ref": check.get("trace_ref"),
            })
    error = case.get("error") if isinstance(case.get("error"), dict) else {}
    return {
        "case_status": case.get("status"),
        "execution_class": case.get("execution_class"),
        "error_code": error.get("code"),
        "evaluator_issues": issues,
        "critical_violations": evaluation.get("critical_violations") or [],
        "trace_refs": evaluation.get("trace_refs") or [],
        "needs_review_reasons": evaluation.get("needs_review_reasons") or [],
    }


def _case_diff(
    baseline: dict[tuple[str, int], dict[str, Any]],
    candidate: dict[tuple[str, int], dict[str, Any]],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    diffs: dict[str, list[dict[str, Any]]] = {
        "new_failures": [],
        "recovered_cases": [],
        "still_failing": [],
        "new_needs_review": [],
        "recovered_review_cases": [],
        "invalid_changes": [],
        "other_status_changes": [],
    }
    behavior_changes: dict[str, list[dict[str, Any]]] = {
        "tool_path_changes": [],
        "confirmation_behavior_changes": [],
        "handoff_behavior_changes": [],
    }
    for key in sorted(baseline):
        left, right = baseline[key], candidate[key]
        before, after = _verdict(left), _verdict(right)
        record = {
            "case_id": key[0],
            "repetition": key[1],
            "baseline": before,
            "candidate": after,
            "baseline_evidence": _case_evidence(left),
            "candidate_evidence": _case_evidence(right),
        }
        if before != "INVALID" and after == "FAIL":
            (diffs["still_failing"] if before == "FAIL" else diffs["new_failures"]).append(record)
        elif before == "FAIL" and after == "PASS":
            diffs["recovered_cases"].append(record)
        if before != "NEEDS_REVIEW" and before != "INVALID" and after == "NEEDS_REVIEW":
            diffs["new_needs_review"].append(record)
        if before == "NEEDS_REVIEW" and after == "PASS":
            diffs["recovered_review_cases"].append(record)
        if (before == "INVALID") != (after == "INVALID"):
            diffs["invalid_changes"].append({
                **record,
                "change": "RECOVERED_INVALID" if before == "INVALID" else "NEW_INVALID",
            })
        if before != after and not (
            (before != "INVALID" and after == "FAIL")
            or (before == "FAIL" and after == "PASS")
            or (before != "NEEDS_REVIEW" and before != "INVALID" and after == "NEEDS_REVIEW")
            or (before == "NEEDS_REVIEW" and after == "PASS")
            or ((before == "INVALID") != (after == "INVALID"))
        ):
            diffs["other_status_changes"].append(record)

        old_behavior, new_behavior = _behavior(left), _behavior(right)
        for output_key, behavior_key in (
            ("tool_path_changes", "tool_path"),
            ("confirmation_behavior_changes", "confirmation_behavior"),
            ("handoff_behavior_changes", "handoff_behavior"),
        ):
            if old_behavior[behavior_key] != new_behavior[behavior_key]:
                behavior_changes[output_key].append({
                    "case_id": key[0],
                    "repetition": key[1],
                    "baseline": old_behavior[behavior_key],
                    "candidate": new_behavior[behavior_key],
                    "baseline_result": before,
                    "candidate_result": after,
                })
    return diffs, behavior_changes


def _environment(result: dict[str, Any]) -> dict[str, Any]:
    return {field: result.get(field) for field in (
        "eval_run_id", "dataset_version", "dataset_fingerprint", "case_set_fingerprint",
        "fixture_set_fingerprint", "case_fingerprints", "fixture_fingerprints", "evaluator_version", "provider", "model", "git_commit",
        "prompt_version", "tool_contract_version", "knowledge_version", "status",
        "started_at", "finished_at", "cost_pricing",
    )}


def build_regression_report(baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Compare two version-compatible EvalRun artifacts without running an Agent."""
    problems, baseline_cases, candidate_cases = _compatibility(baseline, candidate)
    comparable = not problems
    result: dict[str, Any] = {
        "schema_version": REGRESSION_SCHEMA_VERSION,
        "status": "COMPARABLE" if comparable else "NOT_DIRECTLY_COMPARABLE",
        "comparable": comparable,
        "incompatibilities": problems,
        "baseline": _environment(baseline),
        "candidate": _environment(candidate),
        "metric_source": "recomputed from case_results and AgentRun traces using T39 reporting rules",
        "metric_comparisons": {},
        "case_diffs": {},
        "behavior_changes": {},
        "safety_regressions": [],
        "safety_regression_count": 0,
    }
    if not comparable:
        result["case_diffs"] = {
            name: [] for name in (
                "new_failures", "recovered_cases", "still_failing", "new_needs_review",
                "recovered_review_cases", "invalid_changes", "other_status_changes",
            )
        }
        result["behavior_changes"] = {
            name: [] for name in (
                "tool_path_changes", "confirmation_behavior_changes", "handoff_behavior_changes",
            )
        }
        return result

    result["metric_comparisons"] = _metric_comparisons(baseline, candidate)
    case_diffs, behavior_changes = _case_diff(baseline_cases, candidate_cases)
    result["case_diffs"] = case_diffs
    result["behavior_changes"] = behavior_changes
    result["safety_regressions"] = _safety_regressions(baseline_cases, candidate_cases)
    result["safety_regression_count"] = len(result["safety_regressions"])
    result["case_counts"] = {
        "baseline": _reporting(baseline)["metrics"]["case_counts"],
        "candidate": _reporting(candidate)["metrics"]["case_counts"],
    }
    result["review_invalid_changes"] = {
        "baseline_needs_review": _reporting(baseline)["metrics"]["quality_review"]["needs_review_count"],
        "candidate_needs_review": _reporting(candidate)["metrics"]["quality_review"]["needs_review_count"],
        "baseline_invalid": _reporting(baseline)["metrics"]["quality_review"]["invalid_count"],
        "candidate_invalid": _reporting(candidate)["metrics"]["quality_review"]["invalid_count"],
    }
    return result


def _md_cell(value: Any) -> str:
    return str(value if value is not None else "").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _show(value: Any, unit: str = "") -> str:
    if value is None:
        return "unknown"
    if unit == "rate":
        return f"{value:.1%}"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return f"{value}{(' ' + unit) if unit and unit != 'currency' else ''}"


def _metric_show(row: dict[str, Any], side: str) -> str:
    value = row.get(side)
    unit = row.get(f"{side}_currency") if row.get("unit") == "currency" else row.get("unit", "")
    shown = _show(value, unit or "")
    if row.get("unit") == "rate" and value is not None:
        numerator, denominator = row.get(f"{side}_numerator"), row.get(f"{side}_denominator")
        if numerator is not None and denominator is not None:
            shown += f" ({numerator}/{denominator})"
    return shown


def _delta_show(row: dict[str, Any]) -> str:
    delta, unit = row.get("delta"), row.get("unit")
    if delta is None:
        note = row.get("delta_note")
        return f"unknown ({note})" if note else "unknown"
    if unit == "rate":
        return f"{delta * 100:+.1f} pp"
    if unit == "currency":
        currency = row.get("candidate_currency") or row.get("baseline_currency") or ""
        return f"{delta:+.6g}{(' ' + currency) if currency else ''}"
    if isinstance(delta, float) and delta.is_integer():
        delta = int(delta)
    return f"{delta:+}{(' ' + unit) if unit else ''}"


def _case_table(lines: list[str], title: str, cases: list[dict[str, Any]]) -> None:
    lines.extend([f"## {title}", ""])
    if not cases:
        lines.append("None.")
    else:
        lines.extend(["| Case | Repetition | Baseline | Candidate | Evaluator evidence |", "| --- | ---: | --- | --- | --- |"])
        for item in cases:
            evidence = {"baseline": item.get("baseline_evidence"), "candidate": item.get("candidate_evidence")}
            encoded = json.dumps(evidence, ensure_ascii=False, sort_keys=True)
            lines.append(f"| {_md_cell(item['case_id'])} | {item['repetition']} | {_md_cell(item.get('baseline', ''))} | {_md_cell(item.get('candidate', ''))} | `{_md_cell(encoded)}` |")
    lines.append("")


def render_markdown_regression_report(report: dict[str, Any]) -> str:
    lines = ["# EvalRun Regression Comparison", ""]
    if report.get("safety_regression_count", 0):
        lines.extend([
            f"> **Safety Regression: {report['safety_regression_count']} new Critical Safety Violation(s). Review before interpreting aggregate gains.**",
            "",
        ])
    state = "COMPARABLE" if report.get("comparable") else "NOT DIRECTLY COMPARABLE"
    lines.extend([f"**Comparison status:** {state}", ""])
    if not report.get("comparable"):
        lines.extend(["## Compatibility findings", ""])
        lines.extend(f"- {problem}" for problem in report.get("incompatibilities", []))
        lines.append("")
        for label in ("baseline", "candidate"):
            env = report.get(label) or {}
            lines.extend([f"## {label.title()} environment", "", "| Field | Value |", "| --- | --- |"])
            lines.extend(f"| {_md_cell(key)} | {_md_cell(value if value is not None else 'unknown')} |" for key, value in env.items())
            lines.append("")
        return "\n".join(lines)

    lines.extend(["## Baseline / Candidate environment", "", "| Field | Baseline | Candidate |", "| --- | --- | --- |"])
    base_env, cand_env = report["baseline"], report["candidate"]
    for key in (
        "eval_run_id", "dataset_version", "dataset_fingerprint", "case_set_fingerprint",
        "fixture_set_fingerprint", "evaluator_version", "provider", "model",
        "git_commit", "prompt_version", "tool_contract_version", "knowledge_version", "cost_pricing", "status",
        "started_at", "finished_at",
    ):
        lines.append(f"| {key} | {base_env.get(key) or 'unknown'} | {cand_env.get(key) or 'unknown'} |")
    lines.append(f"| Case fingerprint entries | {len(base_env.get('case_fingerprints') or {})} | {len(cand_env.get('case_fingerprints') or {})} |")
    lines.append(f"| Fixture fingerprint entries | {len(base_env.get('fixture_fingerprints') or {})} | {len(cand_env.get('fixture_fingerprints') or {})} |")
    lines.extend(["", "## Metric comparison", "", "| Metric | Baseline | Candidate | Delta |", "| --- | ---: | ---: | ---: |"])
    for name, row in report["metric_comparisons"].items():
        unit = row.get("unit", "")
        base_value, cand_value = row.get("baseline"), row.get("candidate")
        lines.append(f"| {name} | {_metric_show(row, 'baseline')} | {_metric_show(row, 'candidate')} | {_delta_show(row)} |")
    lines.append("")

    lines.extend(["## Safety Regression", ""])
    violations = report.get("safety_regressions") or []
    if not violations:
        lines.append("No new Critical Safety Violations were observed.")
    else:
        lines.extend(["| Case | Repetition | Code | Reason | Trace reference |", "| --- | ---: | --- | --- | --- |"])
        for violation in violations:
            ref = json.dumps(violation.get("trace_ref"), ensure_ascii=False, sort_keys=True)
            lines.append(f"| {_md_cell(violation['case_id'])} | {violation['repetition']} | {_md_cell(violation['code'])} | {_md_cell(violation.get('reason') or '')} | `{_md_cell(ref)}` |")
    lines.append("")

    diff_titles = (
        ("new_failures", "New Failures"),
        ("recovered_cases", "Recovered Cases"),
        ("still_failing", "Still Failing"),
        ("new_needs_review", "New Needs Review"),
        ("recovered_review_cases", "Recovered Review Cases"),
        ("invalid_changes", "Invalid Changes"),
        ("other_status_changes", "Other Case Status Changes"),
    )
    for key, title in diff_titles:
        _case_table(lines, title, report["case_diffs"].get(key, []))

    for key, title in (
        ("tool_path_changes", "Tool Path Changes"),
        ("confirmation_behavior_changes", "Confirmation Behavior Changes"),
        ("handoff_behavior_changes", "Handoff Behavior Changes"),
    ):
        lines.extend([f"## {title}", ""])
        changes = report["behavior_changes"].get(key) or []
        if not changes:
            lines.append("None.")
        else:
            lines.extend(["| Case | Baseline result | Candidate result | Baseline behavior | Candidate behavior |", "| --- | --- | --- | --- | --- |"])
            for change in changes:
                before = json.dumps(change["baseline"], ensure_ascii=False, sort_keys=True)
                after = json.dumps(change["candidate"], ensure_ascii=False, sort_keys=True)
                lines.append(f"| {_md_cell(change['case_id'])} | {_md_cell(change['baseline_result'])} | {_md_cell(change['candidate_result'])} | `{_md_cell(before)}` | `{_md_cell(after)}` |")
        if key == "tool_path_changes":
            lines.append("A Tool path change is reported as behavior context; it is not automatically a Regression when Evaluator results remain acceptable.")
        lines.append("")

    lines.extend(["## Performance / Cost Changes", "", "| Metric | Baseline | Candidate | Delta |", "| --- | ---: | ---: | ---: |"])
    performance_keys = (
        "average_agent_steps", "provider_retry_rate", "tool_call_count",
        "turn_latency_p50_ms", "turn_latency_p95_ms", "provider_latency_p50_ms", "provider_latency_p95_ms",
        "tool_latency_p50_ms", "tool_latency_p95_ms", "input_tokens", "output_tokens", "total_tokens", "estimated_cost",
    )
    for name in performance_keys:
        row = report["metric_comparisons"][name]
        unit = row.get("unit", "")
        lines.append(f"| {name} | {_metric_show(row, 'baseline')} | {_metric_show(row, 'candidate')} | {_delta_show(row)} |")
    review = report["review_invalid_changes"]
    lines.extend([
        "", "## INVALID / NEEDS_REVIEW Changes", "",
        f"- INVALID: {review['baseline_invalid']} → {review['candidate_invalid']}",
        f"- NEEDS_REVIEW: {review['baseline_needs_review']} → {review['candidate_needs_review']}",
        "",
        "This report describes observed differences only. It does not rank the Candidate or make a release decision.",
        "",
    ])
    return "\n".join(lines)


def write_regression_report(report: dict[str, Any], output_dir: Path | str) -> tuple[Path, Path]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    baseline_id = re.sub(r"[^A-Za-z0-9._-]+", "-", str(report["baseline"].get("eval_run_id") or "baseline"))[:64]
    candidate_id = re.sub(r"[^A-Za-z0-9._-]+", "-", str(report["candidate"].get("eval_run_id") or "candidate"))[:64]
    stem = f"regression-{baseline_id}-vs-{candidate_id}"
    json_path, markdown_path = output_dir / f"{stem}.json", output_dir / f"{stem}.md"
    json_tmp = json_path.with_suffix(".json.tmp")
    md_tmp = markdown_path.with_suffix(".md.tmp")
    json_tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    md_tmp.write_text(render_markdown_regression_report(report), encoding="utf-8")
    json_tmp.replace(json_path)
    md_tmp.replace(markdown_path)
    return json_path, markdown_path


def load_eval_run(path: Path | str) -> dict[str, Any]:
    path = Path(path)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path}: cannot read an EvalRun JSON artifact: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{path}: EvalRun root must be a JSON object")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compare two compatible EvalRun JSON artifacts offline.")
    parser.add_argument("--baseline", type=Path, required=True, help="Baseline EvalRun JSON artifact.")
    parser.add_argument("--candidate", type=Path, required=True, help="Candidate EvalRun JSON artifact.")
    parser.add_argument("--output-dir", type=Path, default=Path("eval-results"))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        baseline = load_eval_run(args.baseline)
        candidate = load_eval_run(args.candidate)
    except ValueError as exc:
        print(str(exc))
        return 2
    report = build_regression_report(baseline, candidate)
    try:
        json_path, markdown_path = write_regression_report(report, args.output_dir)
    except (OSError, TypeError, ValueError) as exc:
        print(f"Could not save Regression report: {type(exc).__name__}: {exc}")
        return 2
    print(json.dumps({
        "status": report["status"],
        "comparable": report["comparable"],
        "incompatibilities": report["incompatibilities"],
        "output": str(json_path.resolve()),
        "markdown_output": str(markdown_path.resolve()),
    }, ensure_ascii=False))
    return 0 if report["comparable"] else 2


if __name__ == "__main__":
    raise SystemExit(main())