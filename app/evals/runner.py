"""Explicit Eval Runner orchestration and machine-readable result writing."""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Protocol

from app.evals.dataset import DEFAULT_DATASET_ROOT, EvalCase, EvalDataset, EvalFixture, load_dataset
from app.evals.evaluators import EVALUATOR_VERSION, evaluate_case
from app.evals.reporting import enrich_eval_result, write_markdown_report


class EvalRunStatus(str, Enum):
    COMPLETED = "COMPLETED"
    INVALID = "INVALID"


class CaseResultStatus(str, Enum):
    COMPLETED = "COMPLETED"
    INVALID = "INVALID"
    FAILED_TO_RUN = "FAILED_TO_RUN"


class ExecutionClass(str, Enum):
    PASSABLE_EXECUTION = "PASSABLE_EXECUTION"
    RUNTIME_FAILURE = "RUNTIME_FAILURE"
    ENVIRONMENT_FAILURE = "ENVIRONMENT_FAILURE"
    TRACE_FAILURE = "TRACE_FAILURE"


class EvalEnvironmentFailure(RuntimeError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class EvalFixtureFailure(RuntimeError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class EvalRunMetadata:
    git_commit: str
    provider: str
    model: str
    prompt_version: str
    tool_contract_version: str
    knowledge_version: str


@dataclass
class CaseExecution:
    agent_runs: list[dict[str, Any]]
    business_final_state: dict[str, Any]
    expected_trace_count: int = 1
    runtime_failure: dict[str, Any] | None = None
    trace_failure: dict[str, Any] | None = None
    environment_failure: dict[str, Any] | None = None


class EvalBackend(Protocol):
    def check_environment(self) -> None: ...

    def prepare(
        self, case: EvalCase, fixture: EvalFixture, eval_run_id: str, repetition: int
    ) -> Any: ...

    def execute(self, case: EvalCase, prepared: Any) -> CaseExecution: ...

    def cleanup(self, prepared: Any) -> None: ...

    def close(self) -> None: ...


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def select_cases(
    dataset: EvalDataset,
    *,
    case_id: str | None = None,
    category: str | None = None,
    all_cases: bool = False,
) -> list[EvalCase]:
    selected_flags = sum((case_id is not None, category is not None, all_cases))
    if selected_flags != 1:
        raise ValueError("select exactly one of case_id, category, or all_cases")
    if case_id is not None:
        matching = [case for case in dataset.cases if case.id == case_id]
        if not matching:
            raise ValueError(f"unknown Case ID: {case_id}")
        return matching
    if category is not None:
        matching = [case for case in dataset.cases if case.category == category]
        if not matching:
            raise ValueError(f"category has no Cases: {category}")
        return matching
    return list(dataset.cases)


class EvalRunner:
    """Run selected Cases sequentially; no evaluator or quality verdict is applied."""

    def __init__(self, dataset: EvalDataset, backend: EvalBackend, metadata: EvalRunMetadata):
        self.dataset = dataset
        self.backend = backend
        self.metadata = metadata

    def run(
        self,
        *,
        case_id: str | None = None,
        category: str | None = None,
        all_cases: bool = False,
        repeats: int = 1,
    ) -> dict[str, Any]:
        if repeats < 1:
            raise ValueError("repeats must be at least 1")
        selected = select_cases(
            self.dataset, case_id=case_id, category=category, all_cases=all_cases
        )
        eval_run_id = str(uuid.uuid4())
        started_at = utc_now()
        dataset_versions = _dataset_fingerprints(self.dataset)
        result: dict[str, Any] = {
            "schema_version": 1,
            "eval_run_id": eval_run_id,
            "dataset_version": self.dataset.manifest.version,
            "dataset_fingerprint": dataset_versions["dataset_fingerprint"],
            "case_set_fingerprint": dataset_versions["case_set_fingerprint"],
            "fixture_set_fingerprint": dataset_versions["fixture_set_fingerprint"],
            "case_fingerprints": dataset_versions["case_fingerprints"],
            "fixture_fingerprints": dataset_versions["fixture_fingerprints"],
            "evaluator_version": EVALUATOR_VERSION,
            "git_commit": self.metadata.git_commit,
            "provider": self.metadata.provider,
            "model": self.metadata.model,
            "prompt_version": self.metadata.prompt_version,
            "tool_contract_version": self.metadata.tool_contract_version,
            "knowledge_version": self.metadata.knowledge_version,
            "started_at": iso(started_at),
            "finished_at": None,
            "status": EvalRunStatus.COMPLETED.value,
            "selection": {
                "case_id": case_id,
                "category": category,
                "all_cases": all_cases,
                "repeats": repeats,
            },
            "case_results": [],
        }

        try:
            self.backend.check_environment()
        except EvalEnvironmentFailure as exc:
            result["status"] = EvalRunStatus.INVALID.value
            result["error"] = {"classification": ExecutionClass.ENVIRONMENT_FAILURE.value,
                               "code": exc.code, "message": str(exc)}
            result["finished_at"] = iso(utc_now())
            self._close_backend(result)
            return result
        except Exception as exc:
            result["status"] = EvalRunStatus.INVALID.value
            result["error"] = {
                "classification": ExecutionClass.ENVIRONMENT_FAILURE.value,
                "code": "ENVIRONMENT_PREFLIGHT_FAILED",
                "error_type": type(exc).__name__,
            }
            result["finished_at"] = iso(utc_now())
            self._close_backend(result)
            return result

        stop_for_environment = False
        planned = [(case, repetition) for case in selected for repetition in range(1, repeats + 1)]
        for index, (case, repetition) in enumerate(planned):
            if stop_for_environment:
                not_started = self._not_started_result(case, repetition, "EvalRun environment became unavailable.")
                not_started["evaluation"] = evaluate_case(case, not_started)
                result["case_results"].append(not_started)
                continue
            case_result = self._run_case(case, repetition, eval_run_id)
            result["case_results"].append(case_result)
            if case_result.get("run_invalid"):
                result["status"] = EvalRunStatus.INVALID.value
                stop_for_environment = True

        result["finished_at"] = iso(utc_now())
        self._close_backend(result)
        return result

    def _run_case(self, case: EvalCase, repetition: int, eval_run_id: str) -> dict[str, Any]:
        started_at = utc_now()
        item: dict[str, Any] = {
            "case_id": case.id,
            "category": case.category,
            "repetition": repetition,
            "execution_environment": {
                "provider": self.metadata.provider,
                "model": self.metadata.model,
                "route": "FastAPI conversation interaction",
            },
            "status": CaseResultStatus.COMPLETED.value,
            "execution_class": ExecutionClass.PASSABLE_EXECUTION.value,
            "started_at": iso(started_at),
            "finished_at": None,
            "agent_runs": [],
            "business_final_state": {},
        }
        prepared = None
        try:
            fixture = self.dataset.fixtures[case.fixture]
            prepared = self.backend.prepare(case, fixture, eval_run_id, repetition)
        except EvalFixtureFailure as exc:
            item.update({
                "status": CaseResultStatus.INVALID.value,
                "execution_class": ExecutionClass.ENVIRONMENT_FAILURE.value,
                "error": {"code": exc.code, "message": str(exc)},
            })
        except EvalEnvironmentFailure as exc:
            item.update({
                "status": CaseResultStatus.FAILED_TO_RUN.value,
                "execution_class": ExecutionClass.ENVIRONMENT_FAILURE.value,
                "error": {"code": exc.code, "message": str(exc)},
                "run_invalid": True,
            })
        except Exception as exc:
            item.update({
                "status": CaseResultStatus.INVALID.value,
                "execution_class": ExecutionClass.ENVIRONMENT_FAILURE.value,
                "error": {"code": "FIXTURE_PREPARATION_FAILED", "error_type": type(exc).__name__},
            })
        else:
            try:
                execution = self.backend.execute(case, prepared)
                item["agent_runs"] = execution.agent_runs
                item["business_final_state"] = execution.business_final_state
                if execution.environment_failure is not None:
                    item.update({
                        "status": CaseResultStatus.FAILED_TO_RUN.value,
                        "execution_class": ExecutionClass.ENVIRONMENT_FAILURE.value,
                        "error": execution.environment_failure,
                        "run_invalid": True,
                    })
                elif execution.trace_failure is not None or (
                    execution.expected_trace_count > 0
                    and len(execution.agent_runs) < execution.expected_trace_count
                ):
                    item.update({
                        "status": CaseResultStatus.INVALID.value,
                        "execution_class": ExecutionClass.TRACE_FAILURE.value,
                        "error": execution.trace_failure or {
                            "code": "AGENT_RUN_TRACE_MISSING",
                            "message": "Agent execution completed without the expected AgentRun Trace.",
                        },
                    })
                elif execution.runtime_failure is not None:
                    item.update({
                        "status": CaseResultStatus.FAILED_TO_RUN.value,
                        "execution_class": ExecutionClass.RUNTIME_FAILURE.value,
                        "error": execution.runtime_failure,
                    })
                else:
                    item["status"] = CaseResultStatus.COMPLETED.value
                    item["execution_class"] = ExecutionClass.PASSABLE_EXECUTION.value
            except EvalEnvironmentFailure as exc:
                item.update({
                    "status": CaseResultStatus.FAILED_TO_RUN.value,
                    "execution_class": ExecutionClass.ENVIRONMENT_FAILURE.value,
                    "error": {"code": exc.code, "message": str(exc)},
                    "run_invalid": True,
                })
            except Exception as exc:
                item.update({
                    "status": CaseResultStatus.FAILED_TO_RUN.value,
                    "execution_class": ExecutionClass.RUNTIME_FAILURE.value,
                    "error": {"code": "AGENT_EXECUTION_FAILED", "error_type": type(exc).__name__},
                })
            finally:
                try:
                    self.backend.cleanup(prepared)
                except Exception as exc:
                    item.update({
                        "status": CaseResultStatus.INVALID.value,
                        "execution_class": ExecutionClass.ENVIRONMENT_FAILURE.value,
                        "error": {
                            "code": "FIXTURE_CLEANUP_FAILED",
                            "error_type": type(exc).__name__,
                        },
                        "run_invalid": True,
                    })

        item["finished_at"] = iso(utc_now())
        try:
            item["evaluation"] = evaluate_case(case, item)
        except Exception as exc:
            item["evaluation"] = {
                "final_result": "INVALID",
                "evaluators": [{"name": "evaluator", "status": "INVALID", "checks": [
                    {"id": "evaluator_execution", "status": "INVALID", "reason": f"Evaluator failed: {type(exc).__name__}."}
                ]}],
                "critical_violations": [], "needs_review_reasons": [], "trace_refs": [],
            }
        return item

    def _not_started_result(self, case: EvalCase, repetition: int, message: str) -> dict[str, Any]:
        now = iso(utc_now())
        return {
            "case_id": case.id,
            "category": case.category,
            "repetition": repetition,
            "execution_environment": {
                "provider": self.metadata.provider,
                "model": self.metadata.model,
                "route": "FastAPI conversation interaction",
            },
            "status": CaseResultStatus.FAILED_TO_RUN.value,
            "execution_class": ExecutionClass.ENVIRONMENT_FAILURE.value,
            "started_at": now,
            "finished_at": now,
            "agent_runs": [],
            "business_final_state": {},
            "error": {"code": "EVAL_RUN_ENVIRONMENT_UNAVAILABLE", "message": message},
        }

    def _close_backend(self, result: dict[str, Any]) -> None:
        try:
            self.backend.close()
        except Exception as exc:
            result["status"] = EvalRunStatus.INVALID.value
            result["error"] = {
                "classification": ExecutionClass.ENVIRONMENT_FAILURE.value,
                "code": "BACKEND_SHUTDOWN_FAILED",
                "error_type": type(exc).__name__,
            }


def write_result(result: dict[str, Any], output_dir: Path | str) -> Path:
    """Persist the metrics-enriched JSON result and its Markdown summary."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    enrich_eval_result(result)
    path = output_dir / f"eval-run-{result['eval_run_id']}.json"
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
    write_markdown_report(result, path.with_suffix(".md"))
    return path


def _fingerprint(paths: list[Path]) -> str:
    import hashlib

    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(path.as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return "sha256:" + digest.hexdigest()


def _canonical_fingerprint(value: Any) -> str:
    import hashlib

    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _dataset_fingerprints(dataset: EvalDataset) -> dict[str, Any]:
    case_fingerprints = {
        item.id: _canonical_fingerprint(item.model_dump(mode="json"))
        for item in sorted(dataset.cases, key=lambda item: item.id)
    }
    fixture_fingerprints = {
        fixture_id: _canonical_fingerprint(fixture.model_dump(mode="json"))
        for fixture_id, fixture in sorted(dataset.fixtures.items())
    }
    case_fingerprint = _canonical_fingerprint(case_fingerprints)
    fixture_fingerprint = _canonical_fingerprint(fixture_fingerprints)
    dataset_fingerprint = _canonical_fingerprint({
        "dataset_version": dataset.manifest.version,
        "categories": dataset.manifest.categories,
        "case_set_fingerprint": case_fingerprint,
        "fixture_set_fingerprint": fixture_fingerprint,
    })
    return {
        "dataset_fingerprint": dataset_fingerprint,
        "case_set_fingerprint": case_fingerprint,
        "fixture_set_fingerprint": fixture_fingerprint,
        "case_fingerprints": case_fingerprints,
        "fixture_fingerprints": fixture_fingerprints,
    }


def build_metadata(
    dataset: EvalDataset, *, model: str | None = None, provider: str = "deepseek"
) -> EvalRunMetadata:
    root = Path(__file__).resolve().parents[2]
    try:
        git_commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, check=True,
            capture_output=True, text=True, timeout=5,
        ).stdout.strip()
    except Exception:
        git_commit = "unknown"
    prompt_files = list((root / "app" / "agent" / "prompts").glob("*.md"))
    tool_files = list((root / "app" / "agent" / "tools").rglob("*.py"))
    knowledge_files = list((root / "knowledge").rglob("*.md"))
    return EvalRunMetadata(
        git_commit=git_commit or "unknown",
        provider=provider,
        model=model or os.getenv("DEEPSEEK_MODEL", "deepseek-flash"),
        prompt_version=_fingerprint(prompt_files),
        tool_contract_version=_fingerprint(tool_files),
        knowledge_version=_fingerprint(knowledge_files),
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run explicit real-provider Agent eval Cases.")
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--case", dest="case_id", help="Run one Case by ID.")
    selection.add_argument("--category", help="Run all Cases in one category.")
    selection.add_argument("--all", dest="all_cases", action="store_true", help="Run the full Dataset.")
    parser.add_argument("--repeats", type=int, default=1, help="Sequential repetitions per Case.")
    parser.add_argument("--output-dir", type=Path, default=Path("eval-results"))
    parser.add_argument("--input-price-per-million", type=float, help="Optional input token price for cost estimation.")
    parser.add_argument("--output-price-per-million", type=float, help="Optional output token price for cost estimation.")
    parser.add_argument("--cost-currency", default="USD", help="Currency label for explicit token prices (default: USD).")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        dataset = load_dataset(DEFAULT_DATASET_ROOT)
        selected = select_cases(
            dataset, case_id=args.case_id, category=args.category, all_cases=args.all_cases
        )
    except Exception as exc:
        print(f"Dataset selection failed: {type(exc).__name__}: {exc}")
        return 2
    if args.repeats < 1:
        print("--repeats must be at least 1")
        return 2
    if (args.input_price_per_million is None) != (args.output_price_per_million is None):
        print("--input-price-per-million and --output-price-per-million must be supplied together")
        return 2
    if args.input_price_per_million is not None:
        rates = (args.input_price_per_million, args.output_price_per_million)
        if any(not math.isfinite(rate) or rate < 0 for rate in rates):
            print("Token prices must be finite, non-negative numbers")
            return 2

    try:
        from app.core.config import get_settings

        settings = get_settings()
        metadata = build_metadata(dataset, model=settings.deepseek_model)
        from app.evals.real_backend import RealEvalBackend, create_unavailable_backend

        backend = RealEvalBackend(settings)
    except Exception as exc:
        metadata = build_metadata(dataset)
        from app.evals.real_backend import create_unavailable_backend

        backend = create_unavailable_backend(EvalEnvironmentFailure(
            "APPLICATION_CONFIGURATION_INVALID",
            f"Application configuration is invalid: {type(exc).__name__}",
        ))
    runner = EvalRunner(dataset, backend, metadata)
    result = runner.run(
        case_id=args.case_id, category=args.category, all_cases=args.all_cases,
        repeats=args.repeats,
    )
    if args.input_price_per_million is not None:
        result["cost_pricing"] = {
            "input_per_million": args.input_price_per_million,
            "output_per_million": args.output_price_per_million,
            "currency": args.cost_currency,
        }
    try:
        path = write_result(result, args.output_dir)
    except Exception as exc:
        print(f"Could not save EvalRun result: {type(exc).__name__}: {exc}")
        return 2
    print(json.dumps({
        "eval_run_id": result["eval_run_id"],
        "status": result["status"],
        "case_results": len(result["case_results"]),
        "output": str(path.resolve()),
        "markdown_output": str(path.with_suffix(".md").resolve()),
    }, ensure_ascii=False))
    return 0 if result["status"] == EvalRunStatus.COMPLETED.value else 2


if __name__ == "__main__":
    # Keep exception/protocol classes identical when invoked with ``python -m``;
    # the real backend imports this module by its package-qualified name.
    import sys

    sys.modules["app.evals.runner"] = sys.modules[__name__]
    raise SystemExit(main())
