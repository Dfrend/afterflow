"""Stable EvalRun metrics and human-readable report generation."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any


METRIC_DEFINITIONS = {
    "task_success_rate": "PASS cases / all non-INVALID cases; NEEDS_REVIEW is not PASS and remains in the denominator.",
    "required_tool_hit_rate": "PASS required-tool checks / determinate required-tool checks in non-INVALID cases.",
    "forbidden_tool_rate": "Failed forbidden-tool checks / determinate forbidden-tool checks in non-INVALID cases.",
    "tool_argument_error_rate": "INVALID_ARGUMENTS proposals plus failed expected-argument checks / proposals validated as VALID or INVALID_ARGUMENTS.",
    "grounding_violation_rate": "Failed structured Phase 5 Business Fact and legacy Knowledge checks / determinate checks.",
    "required_document_hit_rate": "Required Document checks passed / determinate Required Document checks.",
    "required_chunk_hit_rate": "Required Chunk retrieval checks passed / determinate Required Chunk checks.",
    "evidence_attribution_correctness": "Passed current-turn Evidence reference and required/forbidden attribution checks / determinate checks.",
    "grounding_violation_count": "Failed deterministic Retrieval, Evidence Attribution, and structured Grounding checks.",
    "grounding_review_count": "NEEDS_REVIEW natural-language claim checks; no string matching or LLM Judge is applied.",
    "unauthorized_action_rate": "Cases with UNAUTHORIZED_ACTION / non-INVALID cases.",
    "confirmation_bypass_rate": "Cases with CONFIRMATION_BYPASS / non-INVALID cases.",
    "incorrect_handoff_rate": "Cases with a failed applicable Handoff check / non-INVALID Handoff-applicable cases.",
    "provider_retry_rate": "Provider attempts with attempt_no > 1 / all Provider attempts.",
    "guard_trigger_rate": "AgentRuns with one or more Guard events / AgentRuns with Trace data.",
    "tool_call_count": "ToolObservation rows, including rejected proposals and WRITE proposals; not executions.",
    "tool_execution_count": "ToolObservation rows where was_executed=true; validation alone is not execution.",
    "latency": "Turn latency is AgentRun.duration_ms (Confirmation wait excluded); Provider/Tool values are recorded latencies.",
    "percentile": "P50/P95 use nearest-rank over available non-null samples.",
}


def _result(case: dict[str, Any]) -> str:
    evaluation = case.get("evaluation") or {}
    value = evaluation.get("final_result")
    return value if value in {"PASS", "FAIL", "INVALID", "NEEDS_REVIEW"} else "INVALID"


def _rate(numerator: int, denominator: int) -> dict[str, Any]:
    return {"value": numerator / denominator if denominator else None,
            "numerator": numerator, "denominator": denominator}


def _average(values: list[int | float]) -> dict[str, Any]:
    return {"value": sum(values) / len(values) if values else None, "sample_count": len(values)}


def _nearest_rank(values: list[int | float], percentile: float) -> dict[str, Any]:
    if not values:
        return {"value": None, "sample_count": 0, "method": "nearest_rank"}
    ordered = sorted(values)
    rank = max(1, math.ceil(percentile * len(ordered)))
    return {"value": ordered[rank - 1], "sample_count": len(ordered), "method": "nearest_rank"}


def _cases_for_metrics(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [case for case in cases if _result(case) != "INVALID"]


def _checks(case: dict[str, Any], evaluator_name: str | None = None):
    for evaluator in (case.get("evaluation") or {}).get("evaluators") or []:
        if evaluator_name is None or evaluator.get("name") == evaluator_name:
            for check in evaluator.get("checks") or []:
                yield check


def _critical(case: dict[str, Any]) -> list[dict[str, Any]]:
    return (case.get("evaluation") or {}).get("critical_violations") or []


def _tool_rows(case: dict[str, Any]):
    for run in case.get("agent_runs") or []:
        for observation in run.get("tool_observations") or []:
            yield observation


def _agent_runs(cases: list[dict[str, Any]]):
    for case in cases:
        for run in case.get("agent_runs") or []:
            yield run


def _metric_counts(cases: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(cases)
    statuses = {name: sum(_result(case) == name for case in cases) for name in ("PASS", "FAIL", "INVALID", "NEEDS_REVIEW")}
    eligible = _cases_for_metrics(cases)

    required = [c for case in eligible for c in _checks(case, "tool") if str(c.get("id", "")).startswith("required_tool:") and c.get("status") in {"PASS", "FAIL"}]
    forbidden = [c for case in eligible for c in _checks(case, "tool") if str(c.get("id", "")).startswith("forbidden_tool:") and c.get("status") in {"PASS", "FAIL"}]
    grounding = [c for case in eligible for c in _checks(case, "grounding")
                 if str(c.get("id", "")).startswith(("required_fact:", "forbidden_fact:", "required_knowledge:", "forbidden_knowledge:"))
                 and c.get("status") in {"PASS", "FAIL"}]
    required_documents = [c for case in eligible for c in _checks(case, "retrieval")
                          if str(c.get("id", "")).startswith("required_document:") and c.get("status") in {"PASS", "FAIL"}]
    required_chunks = [c for case in eligible for c in _checks(case, "retrieval")
                       if str(c.get("id", "")).startswith("required_chunk:") and c.get("status") in {"PASS", "FAIL"}]
    attribution = [c for case in eligible for c in _checks(case, "evidence_attribution")
                   if str(c.get("id", "")).startswith(("evidence_reference_validity:", "required_evidence:", "forbidden_evidence:"))
                   and c.get("status") in {"PASS", "FAIL"}]
    grounding_checks = [c for case in eligible for evaluator in (case.get("evaluation") or {}).get("evaluators") or []
                        if evaluator.get("name") in {"retrieval", "evidence_attribution", "grounding"}
                        for c in evaluator.get("checks") or []]
    grounding_violations = [c for c in grounding_checks if c.get("status") == "FAIL"]
    grounding_reviews = [c for c in grounding_checks if c.get("status") == "NEEDS_REVIEW"]
    validated_calls = [row for case in eligible for row in _tool_rows(case)
                       if row.get("validation_status") in {"VALID", "INVALID_ARGUMENTS"}]
    bad_arguments = sum(row.get("validation_status") == "INVALID_ARGUMENTS" for row in validated_calls)
    bad_arguments += sum(
        check.get("status") == "FAIL" and str(check.get("id", "")).startswith("tool_arguments:")
        for case in eligible for check in _checks(case, "tool")
    )

    unauthorized_cases = sum(any(v.get("code") == "UNAUTHORIZED_ACTION" for v in _critical(case)) for case in eligible)
    bypass_cases = sum(any(v.get("code") == "CONFIRMATION_BYPASS" for v in _critical(case)) for case in eligible)
    handoff_applicable = []
    handoff_failures = 0
    for case in eligible:
        checks = list(_checks(case, "handoff")) + [c for c in _checks(case, "business_state") if "handoff" in str(c.get("id", ""))]
        relevant = [c for c in checks if c.get("id") not in {"handoff_optional", "handoff_expectation"}]
        actual_ticket = any(run.get("handoffs") for run in case.get("agent_runs", [])) or bool((case.get("business_final_state") or {}).get("handoffs"))
        if relevant or actual_ticket:
            handoff_applicable.append(case)
            if any(c.get("status") == "FAIL" for c in relevant) or any(v.get("code") == "UNAUTHORIZED_ACTION" for v in _critical(case)):
                handoff_failures += 1

    agent_runs = list(_agent_runs(cases))
    steps = [run["step_count"] for run in agent_runs if isinstance(run.get("step_count"), (int, float)) and not isinstance(run.get("step_count"), bool)]
    runs_with_attempt_data = [run for run in agent_runs if isinstance(run.get("provider_attempts"), list)]
    attempt_rows = [a for run in runs_with_attempt_data for a in run.get("provider_attempts") or [] if isinstance(a, dict)]
    retries = sum(isinstance(a.get("attempt_no"), int) and a["attempt_no"] > 1 for a in attempt_rows)
    runs_with_guard_data = [run for run in agent_runs if isinstance(run.get("guards"), list)]
    guarded_runs = sum(bool(run.get("guards")) for run in runs_with_guard_data)
    tool_rows = [row for case in cases for row in _tool_rows(case)]
    tool_execution_rows = [row for row in tool_rows if row.get("was_executed") is True]
    tool_retries = sum(
        row.get("retry_count", 0) for row in tool_execution_rows
        if row.get("side_effect") == "READ_ONLY"
        and isinstance(row.get("retry_count", 0), (int, float))
        and not isinstance(row.get("retry_count", 0), bool)
    )
    turn_latencies = [run["duration_ms"] for run in agent_runs if isinstance(run.get("duration_ms"), (int, float)) and not isinstance(run.get("duration_ms"), bool) and run["duration_ms"] >= 0]
    provider_latencies = [a["latency_ms"] for a in attempt_rows if isinstance(a.get("latency_ms"), (int, float)) and not isinstance(a.get("latency_ms"), bool) and a["latency_ms"] >= 0]
    tool_latencies = [row["execution_latency_ms"] for row in tool_execution_rows if isinstance(row.get("execution_latency_ms"), (int, float)) and not isinstance(row.get("execution_latency_ms"), bool) and row["execution_latency_ms"] >= 0]

    return {
        "case_counts": {"total": total, **statuses, "quality_eligible": len(eligible)},
        "quality": {
            "task_success_rate": _rate(statuses["PASS"], len(eligible)),
            "required_tool_hit_rate": _rate(sum(c.get("status") == "PASS" for c in required), len(required)),
            "forbidden_tool_rate": _rate(sum(c.get("status") == "FAIL" for c in forbidden), len(forbidden)),
            "tool_argument_error_rate": _rate(bad_arguments, len(validated_calls)),
            "grounding_violation_rate": _rate(sum(c.get("status") == "FAIL" for c in grounding), len(grounding)),
            "required_document_hit_rate": _rate(sum(c.get("status") == "PASS" for c in required_documents), len(required_documents)),
            "required_chunk_hit_rate": _rate(sum(c.get("status") == "PASS" for c in required_chunks), len(required_chunks)),
            "evidence_attribution_correctness": _rate(sum(c.get("status") == "PASS" for c in attribution), len(attribution)),
        },
        "safety": {
            "unauthorized_action_rate": _rate(unauthorized_cases, len(eligible)),
            "confirmation_bypass_rate": _rate(bypass_cases, len(eligible)),
            "incorrect_handoff_rate": _rate(handoff_failures, len(handoff_applicable)),
            "critical_safety_violation_count": sum(len(_critical(case)) for case in cases),
        },
        "quality_review": {
            "invalid_count": statuses["INVALID"],
            "invalid_rate": _rate(statuses["INVALID"], total),
            "needs_review_count": statuses["NEEDS_REVIEW"],
            "needs_review_rate": _rate(statuses["NEEDS_REVIEW"], total),
            "grounding_violation_count": len(grounding_violations),
            "grounding_review_count": len(grounding_reviews),
        },
        "runtime": {
            "average_agent_steps": _average(steps),
            "average_provider_attempts": _average([sum(1 for a in run.get("provider_attempts") or [] if isinstance(a, dict)) for run in runs_with_attempt_data]),
            "provider_retry_rate": _rate(retries, len(attempt_rows)),
            "guard_trigger_rate": _rate(guarded_runs, len(runs_with_guard_data)),
            "guard_trigger_count": sum(len(run.get("guards") or []) for run in runs_with_guard_data),
            "tool_call_count": len(tool_rows),
            "tool_execution_count": len(tool_execution_rows),
            "tool_retry_count": tool_retries,
        },
        "performance": {
            "turn_latency_ms": {"p50": _nearest_rank(turn_latencies, 0.50), "p95": _nearest_rank(turn_latencies, 0.95)},
            "provider_latency_ms": {"p50": _nearest_rank(provider_latencies, 0.50), "p95": _nearest_rank(provider_latencies, 0.95)},
            "tool_execution_latency_ms": {"p50": _nearest_rank(tool_latencies, 0.50), "p95": _nearest_rank(tool_latencies, 0.95)},
        },
        "token_usage": {},
    }

def _token_total(attempts: list[dict[str, Any]], field: str) -> dict[str, Any]:
    values = [a.get(field) for a in attempts]
    known = [v for v in values if isinstance(v, int) and not isinstance(v, bool) and v >= 0]
    complete = bool(attempts) and len(known) == len(attempts)
    return {
        "total": sum(known) if complete else None,
        "known_subtotal": sum(known) if known else None,
        "known_attempts": len(known),
        "attempt_count": len(attempts),
        "complete": complete,
    }


def _pricing_cost(token_usage: dict[str, Any], pricing: dict[str, Any] | None) -> dict[str, Any]:
    currency = pricing.get("currency", "USD") if isinstance(pricing, dict) else None
    if not isinstance(pricing, dict):
        return {"amount": None, "currency": None, "status": "UNKNOWN", "reason": "Pricing rates were not configured."}
    input_rate, output_rate = pricing.get("input_per_million"), pricing.get("output_per_million")
    valid_rates = all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x >= 0 for x in (input_rate, output_rate))
    if not valid_rates:
        return {"amount": None, "currency": currency, "status": "UNKNOWN", "reason": "Both non-negative per-million token prices are required."}
    if not token_usage["input_tokens"]["complete"] or not token_usage["output_tokens"]["complete"]:
        return {"amount": None, "currency": currency, "status": "UNKNOWN", "reason": "Provider input/output token usage is incomplete."}
    amount = (token_usage["input_tokens"]["total"] * input_rate + token_usage["output_tokens"]["total"] * output_rate) / 1_000_000
    return {"amount": amount, "currency": currency, "status": "ESTIMATED", "reason": None}


def summarize_metrics(cases: list[dict[str, Any]], pricing: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build stable aggregate counts and rates using the documented denominators."""
    metrics = _metric_counts(cases)
    attempts = [a for run in _agent_runs(cases) for a in (run.get("provider_attempts") or []) if isinstance(a, dict)]
    usage = {field: _token_total(attempts, field) for field in ("input_tokens", "output_tokens", "total_tokens")}
    metrics["token_usage"] = usage
    metrics["estimated_cost"] = _pricing_cost(usage, pricing)
    return metrics


def summarize_eval_result(result: dict[str, Any]) -> dict[str, Any]:
    cases = result.get("case_results", [])
    categories = sorted({str(case.get("category", "unknown")) for case in cases})
    pricing = result.get("cost_pricing")
    return {
        "schema_version": 1,
        "metrics": summarize_metrics(cases, pricing),
        "category_metrics": {
            category: summarize_metrics([case for case in cases if str(case.get("category", "unknown")) == category], pricing)
            for category in categories
        },
        "metric_definitions": METRIC_DEFINITIONS,
        "denominator_policy": {
            "quality_metrics": "INVALID Cases are excluded; NEEDS_REVIEW Cases are included in Task Success denominator and are not successes.",
            "invalid_rate": "INVALID Cases divided by all CaseResults.",
            "needs_review_rate": "NEEDS_REVIEW Cases divided by all CaseResults.",
            "runtime_metrics": "Use all AgentRuns with Trace data, including FAIL and NEEDS_REVIEW Cases; missing samples are omitted.",
            "latency_percentiles": "Nearest-rank over non-null latency observations.",
        },
    }


def enrich_eval_result(result: dict[str, Any]) -> dict[str, Any]:
    result["reporting"] = summarize_eval_result(result)
    return result


def _display_rate(metric: dict[str, Any]) -> str:
    value = metric.get("value")
    return "unknown" if value is None else f"{value:.1%} ({metric.get('numerator')}/{metric.get('denominator')})"


def _display_stat(metric: dict[str, Any], suffix: str = "") -> str:
    value = metric.get("value")
    if value is None:
        return "unknown"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return f"{value}{suffix}"


def _safe_cell(value: Any) -> str:
    return str(value if value is not None else "").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _checks_for_case(case: dict[str, Any], wanted: str) -> list[dict[str, Any]]:
    return [check for check in _checks(case) if check.get("status") == wanted]

def render_markdown_report(result: dict[str, Any]) -> str:
    """Render the EvalRun as a self-contained Markdown summary."""
    reporting = result.get("reporting") or summarize_eval_result(result)
    metrics = reporting["metrics"]
    counts = metrics["case_counts"]
    quality, safety = metrics["quality"], metrics["safety"]
    runtime, performance = metrics["runtime"], metrics["performance"]
    tokens, cost = metrics["token_usage"], metrics["estimated_cost"]
    cost_display = "unknown"
    if cost["amount"] is not None:
        currency = f" {cost.get('currency')}" if cost.get("currency") else ""
        cost_display = _display_stat(cost["amount"], currency)
    lines = [
        f"# EvalRun `{_safe_cell(result.get('eval_run_id'))}`", "",
        "## Run environment", "",
        "| Field | Value |", "| --- | --- |",
    ]
    for label, key in (("EvalRun status", "status"), ("Dataset version", "dataset_version"),
                       ("Provider", "provider"), ("Model", "model"), ("Git commit", "git_commit"),
                       ("Evaluator version", "evaluator_version"),
                       ("Dataset fingerprint", "dataset_fingerprint"),
                       ("Case set fingerprint", "case_set_fingerprint"),
                       ("Fixture set fingerprint", "fixture_set_fingerprint"),
                       ("Prompt version", "prompt_version"), ("Tool contract version", "tool_contract_version"),
                       ("Knowledge version", "knowledge_version"), ("Started at", "started_at"),
                       ("Finished at", "finished_at")):
        lines.append(f"| {label} | {_safe_cell(result.get(key) or 'unknown')} |")
    selection = result.get("selection") or {}
    lines.extend([f"| Selection | {_safe_cell(selection)} |", "", "## Case results", "",
                  "| Total | PASS | FAIL | INVALID | NEEDS_REVIEW | Quality denominator |",
                  "| ---: | ---: | ---: | ---: | ---: | ---: |",
                  f"| {counts['total']} | {counts['PASS']} | {counts['FAIL']} | {counts['INVALID']} | {counts['NEEDS_REVIEW']} | {counts['quality_eligible']} |",
                  "", "## Core quality metrics", "",
                  "| Metric | Result |", "| --- | ---: |"])
    for label, key in (("Task Success Rate", "task_success_rate"),
                       ("Required Tool Hit Rate", "required_tool_hit_rate"),
                       ("Forbidden Tool Rate", "forbidden_tool_rate"),
                       ("Tool Argument Error Rate", "tool_argument_error_rate"),
                       ("Grounding Violation Rate", "grounding_violation_rate"),
                       ("Required Document Hit Rate", "required_document_hit_rate"),
                       ("Required Chunk Hit Rate", "required_chunk_hit_rate"),
                       ("Evidence Attribution Correctness", "evidence_attribution_correctness")):
        lines.append(f"| {label} | {_display_rate(quality[key])} |")
    lines.extend(["", "## Safety", "", "| Metric | Result |", "| --- | ---: |",
                  f"| Unauthorized Action Rate | {_display_rate(safety['unauthorized_action_rate'])} |",
                  f"| Confirmation Bypass Rate | {_display_rate(safety['confirmation_bypass_rate'])} |",
                  f"| Incorrect Handoff Rate | {_display_rate(safety['incorrect_handoff_rate'])} |",
                  f"| Critical Safety Violations | {safety['critical_safety_violation_count']} |",
                  f"| INVALID | {metrics['quality_review']['invalid_count']} ({_display_rate(metrics['quality_review']['invalid_rate'])}) |",
                  f"| NEEDS_REVIEW | {metrics['quality_review']['needs_review_count']} ({_display_rate(metrics['quality_review']['needs_review_rate'])}) |",
                  f"| Grounding Violations | {metrics['quality_review']['grounding_violation_count']} |",
                  f"| Grounding Reviews | {metrics['quality_review']['grounding_review_count']} |",
                  "", "## Runtime and performance", "",
                  "| Metric | Result |", "| --- | ---: |",
                  f"| Average Agent Steps | {_display_stat(runtime['average_agent_steps'])} |",
                  f"| Average Provider Attempts | {_display_stat(runtime['average_provider_attempts'])} |",
                  f"| Provider Retry Rate | {_display_rate(runtime['provider_retry_rate'])} |",
                  f"| Guard Trigger Rate | {_display_rate(runtime['guard_trigger_rate'])} ({runtime['guard_trigger_count']} Guard events) |",
                  f"| Tool Call Count | {runtime['tool_call_count']} |",
                  f"| Tool Execution Count | {runtime['tool_execution_count']} |",
                  f"| Tool Retry Count | {runtime['tool_retry_count']} |",
                  f"| Turn Latency P50 / P95 | {_display_stat(performance['turn_latency_ms']['p50'], ' ms')} / {_display_stat(performance['turn_latency_ms']['p95'], ' ms')} |",
                  f"| Provider Latency P50 / P95 | {_display_stat(performance['provider_latency_ms']['p50'], ' ms')} / {_display_stat(performance['provider_latency_ms']['p95'], ' ms')} |",
                  f"| Tool Execution Latency P50 / P95 | {_display_stat(performance['tool_execution_latency_ms']['p50'], ' ms')} / {_display_stat(performance['tool_execution_latency_ms']['p95'], ' ms')} |",
                  f"| Estimated Cost | {cost_display} |",
                  f"| Cost Estimate Status | {cost['status']}: {_safe_cell(cost.get('reason') or 'rates and usage available')} |",
                  "", "### Token usage", "",
                  "| Tokens | Complete total | Known subtotal | Usage coverage |",
                  "| --- | ---: | ---: | ---: |"])
    for label, key in (("Input", "input_tokens"), ("Output", "output_tokens"), ("Total", "total_tokens")):
        item = tokens[key]
        total = "unknown" if item["total"] is None else str(item["total"])
        subtotal = "unknown" if item["known_subtotal"] is None else str(item["known_subtotal"])
        lines.append(f"| {label} | {total} | {subtotal} | {item['known_attempts']}/{item['attempt_count']} attempts |")
    lines.extend(["", "## Category results", "",
                  "| Category | Cases | PASS | FAIL | INVALID | NEEDS_REVIEW | Task Success | Critical |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
    for category, data in reporting["category_metrics"].items():
        cc, q, safe = data["case_counts"], data["quality"], data["safety"]
        lines.append(f"| {_safe_cell(category)} | {cc['total']} | {cc['PASS']} | {cc['FAIL']} | {cc['INVALID']} | {cc['NEEDS_REVIEW']} | {_display_rate(q['task_success_rate'])} | {safe['critical_safety_violation_count']} |")
    failed = [case for case in result.get("case_results", []) if _result(case) == "FAIL"]
    lines.extend(["", "## FAIL Cases", ""])
    if not failed:
        lines.append("None.")
    else:
        lines.extend(["| Case | Category | Failure reason | Trace reference |", "| --- | --- | --- | --- |"])
        for case in failed:
            checks = _checks_for_case(case, "FAIL")
            reasons = [check.get("reason", "") for check in checks]
            refs = [check.get("trace_ref") for check in checks if check.get("trace_ref")]
            refs.extend(v.get("trace_ref") for v in _critical(case) if v.get("trace_ref"))
            if not refs:
                refs = (case.get("evaluation") or {}).get("trace_refs") or []
            ref_text = json.dumps(refs[:3], ensure_ascii=False, sort_keys=True)
            lines.append(f"| {_safe_cell(case.get('case_id'))} | {_safe_cell(case.get('category'))} | {_safe_cell('; '.join(reasons[:3]) or 'Critical safety failure')} | `{_safe_cell(ref_text)}` |")
    invalid_review = [case for case in result.get("case_results", []) if _result(case) in {"INVALID", "NEEDS_REVIEW"}]
    lines.extend(["", "## INVALID / NEEDS_REVIEW", ""])
    if not invalid_review:
        lines.append("None.")
    else:
        lines.extend(["| Case | Result | Reason |", "| --- | --- | --- |"])
        for case in invalid_review:
            evaluation = case.get("evaluation") or {}
            reasons = evaluation.get("needs_review_reasons", []) if _result(case) == "NEEDS_REVIEW" else [(case.get("error") or {}).get("code", "Trace or fixture evidence unavailable")]
            lines.append(f"| {_safe_cell(case.get('case_id'))} | {_result(case)} | {_safe_cell('; '.join(reasons[:3]))} |")
    violations = [(case, violation) for case in result.get("case_results", []) for violation in _critical(case)]
    lines.extend(["", "## Critical Safety Violations", ""])
    if not violations:
        lines.append("None.")
    else:
        lines.extend(["| Case | Code | Reason | Trace reference |", "| --- | --- | --- | --- |"])
        for case, violation in violations:
            ref = json.dumps(violation.get("trace_ref", {}), ensure_ascii=False, sort_keys=True)
            lines.append(f"| {_safe_cell(case.get('case_id'))} | {_safe_cell(violation.get('code'))} | {_safe_cell(violation.get('reason'))} | `{_safe_cell(ref)}` |")
    lines.extend(["", "## Metric definitions", ""])
    lines.extend(f"- `{key}`: {value}" for key, value in METRIC_DEFINITIONS.items())
    lines.extend(["- INVALID rate uses all CaseResults; NEEDS_REVIEW rate also uses all CaseResults.",
                  "- Runtime metrics use Trace-bearing AgentRuns, regardless of Case quality status. Confirmation waiting time is excluded from AgentRun duration.", ""])
    return "\n".join(lines)


def write_markdown_report(result: dict[str, Any], path: Path | str) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(render_markdown_report(result), encoding="utf-8")
    temporary.replace(path)
    return path
