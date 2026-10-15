from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.knowledge import KnowledgeType
from app.schemas.knowledge_retrieval import (
    KnowledgeRetrievalRequest,
    KnowledgeRetrievalResponse,
    KnowledgeScopeFilter,
)
from app.services.knowledge_retrieval import KnowledgeRetrievalService


RETRIEVAL_EVALUATOR_VERSION = "1.0.0"


class RetrievalEvalCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str = Field(pattern=r"^[a-z0-9]+(?:_[a-z0-9]+)*$", min_length=1)
    query: str = Field(min_length=1, max_length=2000)
    scope_context: list[KnowledgeScopeFilter] = Field(default_factory=list)
    knowledge_type: KnowledgeType | None = None
    topic: str | None = Field(default=None, min_length=1, max_length=100)
    required_chunks: list[str]
    forbidden_chunks: list[str] = Field(default_factory=list)
    expected_order: list[str] = Field(default_factory=list)
    top_k: int = Field(default=5, ge=1, le=100)
    expect_empty: bool = False

    @field_validator("scope_context", mode="before")
    @classmethod
    def strict_scope_filters(cls, values):
        if not isinstance(values, list):
            return values
        allowed_fields = {"scope", "scope_key"}
        for index, item in enumerate(values):
            if isinstance(item, dict):
                unexpected = set(item) - allowed_fields
                if unexpected:
                    raise ValueError(
                        f"scope_context[{index}] has unsupported fields: {sorted(unexpected)}"
                    )
        return values

    @field_validator("query")
    @classmethod
    def trim_query(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("query must not be blank")
        return value

    @field_validator("topic")
    @classmethod
    def trim_topic(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("topic must not be blank")
        return value

    @field_validator("required_chunks", "forbidden_chunks", "expected_order")
    @classmethod
    def stable_chunk_ids(cls, values: list[str]) -> list[str]:
        for identity in values:
            if (
                identity != identity.strip()
                or identity.count(":") != 1
                or any(part.strip() == "" for part in identity.split(":"))
            ):
                raise ValueError(
                    "chunk identities must use the stable document_id:chunk_id form"
                )
        if len(values) != len(set(values)):
            raise ValueError("chunk identities must be unique within a list")
        return values

    @model_validator(mode="after")
    def validate_expectations(self) -> "RetrievalEvalCase":
        overlap = set(self.required_chunks) & set(self.forbidden_chunks)
        if overlap:
            raise ValueError(
                f"required_chunks also appear in forbidden_chunks: {sorted(overlap)}"
            )
        if self.expect_empty and self.required_chunks:
            raise ValueError("expect_empty cases must have no required_chunks")
        if not self.expect_empty and not self.required_chunks:
            raise ValueError("non-empty cases must declare at least one required_chunk")
        if not set(self.expected_order) <= set(self.required_chunks):
            raise ValueError("expected_order must be a subset of required_chunks")
        scope_pairs = [(item.scope, item.scope_key) for item in self.scope_context]
        if len(scope_pairs) != len(set(scope_pairs)):
            raise ValueError("scope_context must not contain duplicate scope filters")
        return self


class RetrievalEvalDataset(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    cases: list[RetrievalEvalCase] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_cases(self) -> "RetrievalEvalDataset":
        case_ids = [case.case_id for case in self.cases]
        if len(case_ids) != len(set(case_ids)):
            raise ValueError("case_id values must be unique")
        return self


def load_retrieval_dataset(path: Path | str) -> RetrievalEvalDataset:
    dataset_path = Path(path)
    try:
        raw = json.loads(dataset_path.read_text(encoding="utf-8"))
        return RetrievalEvalDataset.model_validate(raw)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"invalid Retrieval Eval dataset {dataset_path}: {exc}") from exc


def validate_dataset_chunk_references(
    dataset: RetrievalEvalDataset, known_chunk_ids: set[str]
) -> None:
    for case in dataset.cases:
        referenced = set(case.required_chunks) | set(case.forbidden_chunks)
        missing = sorted(referenced - known_chunk_ids)
        if missing:
            raise ValueError(
                f"case {case.case_id!r} references unknown Knowledge Chunk(s): {missing}"
            )


def dataset_fingerprint(dataset: RetrievalEvalDataset) -> str:
    canonical = json.dumps(
        dataset.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def evaluate_case(
    case: RetrievalEvalCase, response: KnowledgeRetrievalResponse
) -> dict[str, Any]:
    actual_ids = [result.evidence_id for result in response.results]
    ranks = {identity: index for index, identity in enumerate(actual_ids, start=1)}
    required_hits = [identity for identity in case.required_chunks if identity in ranks]
    missing_required = [identity for identity in case.required_chunks if identity not in ranks]
    forbidden_found = [identity for identity in case.forbidden_chunks if identity in ranks]
    rank_values = [ranks[identity] for identity in required_hits]
    reciprocal_rank = 1.0 / min(rank_values) if rank_values else 0.0
    hit_at_k = (1.0 if required_hits else 0.0) if case.required_chunks else None
    recall_at_k = (
        len(required_hits) / len(case.required_chunks) if case.required_chunks else None
    )

    if case.expected_order:
        observed_order = [identity for identity in actual_ids if identity in case.expected_order]
        expected_present_order = [
            identity for identity in case.expected_order if identity in ranks
        ]
        ordering_pass = observed_order == expected_present_order
    else:
        ordering_pass = True

    duplicate_identity = len(actual_ids) != len(set(actual_ids))
    allowed_scopes = {(item.scope, item.scope_key) for item in case.scope_context}
    wrong_scope = [
        result.evidence_id for result in response.results
        if allowed_scopes and (result.scope, result.scope_key) not in allowed_scopes
    ]
    wrong_type = [
        result.evidence_id for result in response.results
        if case.knowledge_type is not None and result.knowledge_type != case.knowledge_type
    ]
    wrong_topic = [
        result.evidence_id for result in response.results
        if case.topic is not None and result.topic != case.topic
    ]
    over_top_k = len(response.results) > case.top_k
    empty_pass = (not response.results) if case.expect_empty else True

    failure_reasons: list[str] = []
    if missing_required:
        failure_reasons.append("required_chunks_missed")
    if forbidden_found:
        failure_reasons.append("forbidden_chunks_returned")
    if case.expect_empty and not empty_pass:
        failure_reasons.append("expected_empty_result")
    if not ordering_pass:
        failure_reasons.append("expected_order_mismatch")
    if duplicate_identity:
        failure_reasons.append("duplicate_result_identity")
    if wrong_scope:
        failure_reasons.append("scope_filter_leak")
    if wrong_type:
        failure_reasons.append("knowledge_type_filter_leak")
    if wrong_topic:
        failure_reasons.append("topic_filter_leak")
    if over_top_k:
        failure_reasons.append("top_k_limit_exceeded")

    return {
        "case_id": case.case_id,
        "query": case.query,
        "filters": {
            "scope_context": [item.model_dump(mode="json") for item in case.scope_context],
            "knowledge_type": case.knowledge_type.value if case.knowledge_type else None,
            "topic": case.topic,
            "top_k": case.top_k,
        },
        "expected": {
            "required_chunks": case.required_chunks,
            "forbidden_chunks": case.forbidden_chunks,
            "expected_order": case.expected_order,
            "expect_empty": case.expect_empty,
        },
        "actual_top_k": [
            {
                "rank": rank,
                "evidence_id": result.evidence_id,
                "title": result.title,
                "heading": result.heading,
                "scope": result.scope.value,
                "scope_key": result.scope_key,
                "knowledge_type": result.knowledge_type.value,
                "topic": result.topic,
                "lexical_score": result.lexical_score,
                "vector_score": result.vector_score,
                "final_score": result.final_score,
                "retrieval_method": result.retrieval_method.value,
            }
            for rank, result in enumerate(response.results, start=1)
        ],
        "required_hits": required_hits,
        "missing_required_chunks": missing_required,
        "forbidden_chunks_found": forbidden_found,
        "required_ranks": {identity: ranks[identity] for identity in required_hits},
        "metrics": {
            "hit_at_k": hit_at_k,
            "recall_at_k": recall_at_k,
            "mrr": reciprocal_rank if case.required_chunks else None,
        },
        "checks": {
            "empty_result_pass": empty_pass,
            "ordering_pass": ordering_pass,
            "scope_filter_pass": not wrong_scope,
            "knowledge_type_filter_pass": not wrong_type,
            "topic_filter_pass": not wrong_topic,
            "unique_result_identity_pass": not duplicate_identity,
            "top_k_limit_pass": not over_top_k,
        },
        "failure_reasons": failure_reasons,
        "status": "PASS" if not failure_reasons else "FAIL",
        "observation": {
            "candidate_count": response.observation.candidate_count,
            "retrieval_method": [
                method.value for method in response.observation.retrieval_method
            ],
            "latency_ms": response.observation.latency_ms,
        },
    }


def summarize_mode(case_results: list[dict[str, Any]]) -> dict[str, Any]:
    judged = [
        case for case in case_results
        if case["metrics"]["recall_at_k"] is not None
    ]
    denominator = len(judged)
    if denominator:
        hit = sum(case["metrics"]["hit_at_k"] for case in judged) / denominator
        recall = sum(case["metrics"]["recall_at_k"] for case in judged) / denominator
        mrr = sum(case["metrics"]["mrr"] for case in judged) / denominator
    else:
        hit = recall = mrr = None

    expected_empty = [
        case for case in case_results if case["expected"]["expect_empty"]
    ]
    empty_pass_count = sum(
        case["checks"]["empty_result_pass"] for case in expected_empty
    )
    latencies = sorted(
        case["observation"]["latency_ms"]
        for case in case_results
        if isinstance(case["observation"]["latency_ms"], (int, float))
        and math.isfinite(case["observation"]["latency_ms"])
    )
    mean_latency = sum(latencies) / len(latencies) if latencies else None

    def nearest_rank(percentile: float) -> float | None:
        if not latencies:
            return None
        index = max(0, math.ceil(percentile * len(latencies)) - 1)
        return latencies[index]

    return {
        "case_count": len(case_results),
        "pass_count": sum(case["status"] == "PASS" for case in case_results),
        "fail_count": sum(case["status"] == "FAIL" for case in case_results),
        "relevant_case_count": denominator,
        "Hit@K": hit,
        "Recall@K": recall,
        "MRR": mrr,
        "expected_empty_case_count": len(expected_empty),
        "empty_result_pass_count": empty_pass_count,
        "empty_result_accuracy": (
            empty_pass_count / len(expected_empty) if expected_empty else None
        ),
        "latency_ms": {
            "mean": mean_latency,
            "p50": nearest_rank(0.50),
            "p95": nearest_rank(0.95),
            "sample_count": len(latencies),
        },
        "failed_cases": [
            {"case_id": case["case_id"], "failure_reasons": case["failure_reasons"]}
            for case in case_results if case["status"] == "FAIL"
        ],
    }


def evaluate_dataset(
    dataset: RetrievalEvalDataset,
    services: Mapping[str, KnowledgeRetrievalService],
) -> dict[str, Any]:
    modes: dict[str, Any] = {}
    for mode, service in services.items():
        case_results = []
        for case in dataset.cases:
            request = KnowledgeRetrievalRequest(
                query=case.query,
                scope_filters=case.scope_context,
                knowledge_type=case.knowledge_type,
                topic=case.topic,
                top_k=case.top_k,
            )
            try:
                response = service.search(request)
            except Exception as exc:
                raise RuntimeError(
                    f"Retrieval Eval failed in mode {mode!r}, "
                    f"case {case.case_id!r}: {exc}"
                ) from exc
            case_results.append(evaluate_case(case, response))
        modes[mode] = {
            "configuration": {
                "lexical_weight": service.lexical_weight,
                "vector_weight": service.vector_weight,
                "minimum_vector_similarity": service.minimum_vector_similarity,
                "candidate_multiplier": service.candidate_multiplier,
                "max_candidates": service.max_candidates,
            },
            "metrics": summarize_mode(case_results),
            "case_results": case_results,
        }
    return {
        "evaluator_version": RETRIEVAL_EVALUATOR_VERSION,
        "dataset": {
            "version": dataset.version,
            "case_count": len(dataset.cases),
            "sha256": dataset_fingerprint(dataset),
        },
        "modes": modes,
    }


def render_markdown_report(report: Mapping[str, Any]) -> str:
    lines = [
        "# Retrieval Evaluation",
        "",
        f"- Dataset version: {report['dataset']['version']} "
        f"({report['dataset']['case_count']} cases)",
        f"- Dataset SHA-256: {report['dataset']['sha256']}",
        f"- Evaluator version: {report['evaluator_version']}",
    ]
    embedding = report.get("embedding", {})
    if embedding:
        lines.extend([
            f"- Embedding: {embedding.get('provider')} / {embedding.get('model')} / "
            f"{embedding.get('dimension')} dimensions",
            f"- Knowledge SHA-256: {report.get('knowledge', {}).get('sha256', 'unknown')}",
            f"- Git commit: {report.get('source', {}).get('git_commit', 'unknown')}",
            f"- Retrieval code SHA-256: {report.get('source', {}).get('retrieval_code_sha256', 'unknown')}",
            f"- Database: {report.get('environment', {}).get('database_dialect', 'unknown')} / "
            f"{report.get('environment', {}).get('database_version', 'unknown')}",
            "",
        ])
    lines.extend([
        "## Baselines",
        "",
        "| Mode | Lexical weight | Vector weight | Vector threshold | Hit@K | Recall@K | MRR | PASS / Cases | Empty accuracy | Mean latency (ms) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for mode, data in report["modes"].items():
        config, metrics = data["configuration"], data["metrics"]
        lines.append(
            f"| {mode} | {config['lexical_weight']:.2f} | "
            f"{config['vector_weight']:.2f} | "
            f"{config['minimum_vector_similarity']:.2f} | "
            f"{_metric(metrics['Hit@K'])} | {_metric(metrics['Recall@K'])} | "
            f"{_metric(metrics['MRR'])} | {metrics['pass_count']} / "
            f"{metrics['case_count']} | "
            f"{_metric(metrics['empty_result_accuracy'])} | "
            f"{_metric(metrics['latency_ms']['mean'])} |"
        )

    for mode, data in report["modes"].items():
        lines.extend(["", f"## {mode}", ""])
        for case in data["case_results"]:
            expected = case["expected"]
            lines.extend([
                f"### {case['status']} — {case['case_id']}",
                "",
                f"Query: {case['query']}",
                f"Required: {', '.join(expected['required_chunks']) or '(none)'}",
                f"Forbidden: {', '.join(expected['forbidden_chunks']) or '(none)'}",
                f"Metrics: Hit@K {_metric(case['metrics']['hit_at_k'])}, "
                f"Recall@K {_metric(case['metrics']['recall_at_k'])}, "
                f"MRR {_metric(case['metrics']['mrr'])}; "
                f"latency {case['observation']['latency_ms']:.2f} ms",
            ])
            if case["failure_reasons"]:
                lines.append(f"Failure: {', '.join(case['failure_reasons'])}")
            lines.extend([
                "",
                "| Rank | Evidence ID | Lexical | Vector | Final | Method |",
                "| ---: | --- | ---: | ---: | ---: | --- |",
            ])
            for result in case["actual_top_k"]:
                lines.append(
                    f"| {result['rank']} | {result['evidence_id']} | "
                    f"{_metric(result['lexical_score'])} | "
                    f"{_metric(result['vector_score'])} | "
                    f"{_metric(result['final_score'])} | "
                    f"{result['retrieval_method']} |"
                )
            if not case["actual_top_k"]:
                lines.append("| — | (empty) | — | — | — | — |")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_report(
    report: Mapping[str, Any], output_prefix: Path | str
) -> tuple[Path, Path]:
    prefix = Path(output_prefix)
    prefix.parent.mkdir(parents=True, exist_ok=True)
    json_path = prefix.with_suffix(".json")
    markdown_path = prefix.with_suffix(".md")
    json_temporary = json_path.with_suffix(json_path.suffix + ".tmp")
    markdown_temporary = markdown_path.with_suffix(markdown_path.suffix + ".tmp")
    json_temporary.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    markdown_temporary.write_text(render_markdown_report(report), encoding="utf-8")
    json_temporary.replace(json_path)
    markdown_temporary.replace(markdown_path)
    return json_path, markdown_path


def _metric(value: float | int | None) -> str:
    if value is None:
        return "—"
    return f"{value:.3f}" if isinstance(value, float) else str(value)
