"""T50.5 frozen corpus validation and explicit real retrieval evaluation.

No network/database access occurs in validate_bundle or default pytest.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sys

from app.evals.retrieval_eval import (
    RetrievalEvalDataset, evaluate_dataset, load_retrieval_dataset,
    validate_dataset_chunk_references,
)
from app.services.knowledge import KnowledgeService
from app.services.knowledge_index import KnowledgeIndexPipeline

PROJECT = Path(__file__).resolve().parents[2]
BUNDLE = PROJECT / "evals" / "t50_5"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_split(path):
    raw = json.loads(path.read_text(encoding="utf-8"))
    normalized = []
    for row in raw["cases"]:
        row = dict(row)
        row["scope_context"] = row.pop("allowed_scopes")
        row["expect_empty"] = row.pop("expected_empty")
        normalized.append(row)
    return RetrievalEvalDataset.model_validate({"version": raw["version"], "cases": normalized})


def validate_ground_truth(dataset, chunks, reviews):
    validate_dataset_chunk_references(dataset, set(chunks))
    for case in dataset.cases:
        review = reviews[case.case_id]
        allowed = {(s.scope, s.scope_key) for s in case.scope_context}
        if not allowed:
            raise ValueError(f"{case.case_id}: lab cases require explicit allowed_scopes")
        if case.expect_empty:
            if not review.get("absence_review"):
                raise ValueError(f"{case.case_id}: missing corpus-wide absence review")
        for identity in case.required_chunks:
            chunk = chunks[identity]
            if ((chunk.scope, chunk.scope_key) not in allowed
                    or case.knowledge_type is not None and chunk.knowledge_type != case.knowledge_type
                    or case.topic is not None and chunk.topic != case.topic):
                raise ValueError(f"{case.case_id}: required chunk contradicts filters: {identity}")
            quote = review["required_source_quotes"].get(identity)
            if not quote or quote not in chunk.content:
                raise ValueError(f"{case.case_id}: reviewed source quote is stale: {identity}")


def validate_bundle(root=BUNDLE):
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    actual = {p.relative_to(root).as_posix() for p in (root / "knowledge").rglob("*.md")}
    declared = {name for name in manifest["files"] if name.startswith("knowledge/")}
    if actual != declared:
        raise ValueError("Frozen corpus file set changed")
    for name, expected in manifest["files"].items():
        path = (root / name).resolve()
        if not path.is_relative_to(root.resolve()) or sha(path) != expected:
            raise ValueError(f"Frozen bundle checksum mismatch: {name}")
    service = KnowledgeService(root / "knowledge")
    chunks = service.list_chunks()
    KnowledgeIndexPipeline._validate_chunks(chunks)
    by_id = {c.evidence_id: c for c in chunks}
    docs = service.load_documents()
    reviews = json.loads((root / "ground_truth_review.json").read_text(encoding="utf-8"))["cases"]
    splits = {s: load_split(root / f"{s}.json") for s in ["development", "holdout"]}
    seen_ids, seen_queries = set(), set()
    for split, dataset in splits.items():
        validate_ground_truth(dataset, by_id, reviews)
        for case in dataset.cases:
            if case.case_id in seen_ids or case.query in seen_queries:
                raise ValueError("Cross-split duplicate case or query")
            if reviews[case.case_id]["split"] != split:
                raise ValueError("Review split mismatch")
            seen_ids.add(case.case_id)
            seen_queries.add(case.query)
    if set(reviews) != seen_ids:
        raise ValueError("Review case coverage mismatch")
    lengths = sorted(len(c.content) for c in chunks)
    percentile = lambda p: lengths[max(0, math.ceil(p * len(lengths)) - 1)]
    inventory = {
        "version": manifest["version"], "manifest_sha256": sha(root / "manifest.json"),
        "document_count": len(docs), "chunk_count": len(chunks),
        "scope_documents": dict(Counter(d.scope.value for d in docs)),
        "type_documents": dict(Counter(d.knowledge_type.value for d in docs)),
        "length_unit": "Python Unicode characters in chunk content; not tokens",
        "lengths": {"min": min(lengths), "p50": percentile(.5), "p90": percentile(.9),
                    "p95": percentile(.95), "max": max(lengths), "mean": sum(lengths) / len(lengths)},
        "length_buckets": {"1_100": sum(n <= 100 for n in lengths),
                           "101_500": sum(100 < n <= 500 for n in lengths),
                           "501_2000": sum(500 < n <= 2000 for n in lengths),
                           "over_2000": sum(n > 2000 for n in lengths)},
        "oversized_chunks": [{"evidence_id": c.evidence_id, "characters": len(c.content)}
                              for c in chunks if len(c.content) > 2000],
        "documents": [{"id": d.document_id, "characters": len(d.content),
                       "chunks": sum(c.document_id == d.document_id for c in chunks)} for d in docs],
        "case_categories": dict(Counter(r["category"] for r in reviews.values())),
        "split_counts": {s: len(d.cases) for s, d in splits.items()},
        "all_identities": sorted(by_id),
    }
    return inventory, splits, reviews


def enrich(report, reviews=None):
    for data in report["modes"].values():
        metrics = data["metrics"]
        empty_count = metrics["expected_empty_case_count"]
        metrics["no_answer_false_recall_rate"] = (1 - metrics["empty_result_accuracy"]) if empty_count else None
        metrics["scope_isolation_errors"] = sum(not c["checks"]["scope_filter_pass"] for c in data["case_results"])
        metrics["type_isolation_errors"] = sum(not c["checks"]["knowledge_type_filter_pass"] for c in data["case_results"])
        metrics["topic_isolation_errors"] = sum(not c["checks"]["topic_filter_pass"] for c in data["case_results"])
        for c in data["case_results"]:
            if reviews:
                c["category"] = reviews[c["case_id"]]["category"]
            if c["status"] == "FAIL":
                c["cause_category"] = (
                    "filter_leak" if not all(c["checks"][k] for k in ["scope_filter_pass", "knowledge_type_filter_pass", "topic_filter_pass"])
                    else "no_answer_false_recall" if c["expected"]["expect_empty"]
                    else "similar_document_contamination" if c["forbidden_chunks_found"]
                    else "relevant_chunk_rank_or_threshold_miss")
    return report


def scope_probes(lab):
    from app.agent.tools.base import ToolContext
    from app.agent.tools.builtin.knowledge import SearchKnowledgeTool, SearchKnowledgeArguments
    from app.schemas.knowledge_retrieval import KnowledgeScopeFilter, KnowledgeRetrievalRequest
    service = lab.retrieval_modes()["hybrid"]
    query = "我的 Redmi Buds 5 Pro 说明书里如何配对？"
    args = SearchKnowledgeArguments(query=query, knowledge_type="USER_GUIDE", top_k=5)
    probes = []
    filters = [[], [("PLATFORM", "afterflow"), ("CATEGORY", "electronics"),
                    ("BRAND", "xiaomi"), ("PRODUCT", "seed_wireless_earbuds")],
               [("PRODUCT", "furniture")]]
    for scopes in filters:
        trusted = tuple(KnowledgeScopeFilter(scope=s, scope_key=k) for s, k in scopes)
        if not trusted:
            from app.services.knowledge_retrieval import KnowledgeScopeRequiredError
            try:
                service.search(KnowledgeRetrievalRequest(query=query, knowledge_type="USER_GUIDE"))
            except KnowledgeScopeRequiredError:
                tool = SearchKnowledgeTool(service).execute(ToolContext(user_id=1, conversation_id=1,
                                                           trusted_knowledge_scopes=()), args)
                assert not tool.success and tool.error.code == "KNOWLEDGE_SCOPE_REQUIRED"
                probes.append({"scope_filters": [], "core_rejected_empty_scope": True,
                               "tool_error": tool.error.model_dump(), "top_k": []})
                continue
            raise AssertionError("Core accepted empty scopes")
        response = service.search(KnowledgeRetrievalRequest(query=query, scope_filters=list(trusted),
                                  knowledge_type="USER_GUIDE", top_k=5))
        tool = SearchKnowledgeTool(service).execute(ToolContext(user_id=1, conversation_id=1,
                                                   trusted_knowledge_scopes=trusted), args)
        assert tool.success
        assert [r.evidence_id for r in response.results] == [r["evidence_id"] for r in tool.data]
        probes.append({"scope_filters": [s.model_dump(mode="json") for s in trusted],
                       "tool_matches_core": True, "top_k": [r.model_dump(mode="json", exclude={"content"}) for r in response.results],
                       "observation": response.observation.model_dump(mode="json")})
    return {"query": query, "note": "Controlled replay, not a new stochastic Agent evaluation. Historical trace omitted trusted scope inputs.", "probes": probes}


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run(output):
    from sqlalchemy import create_engine
    from app.core.config import get_settings
    from app.services.knowledge_embeddings import create_embedding_provider
    from app.services.retrieval_lab import RetrievalLabService
    from app.evals.retrieval_runner import _git_metadata
    inventory, splits, reviews = validate_bundle()
    settings = get_settings()
    if (settings.knowledge_embedding_provider != "http"
            or settings.knowledge_embedding_model != "text-embedding-qwen3-embedding-0.6b"
            or settings.afterflow_embedding_dimension != 1024):
        raise ValueError("Explicit lab requires HTTP Qwen3-Embedding-0.6B / 1024d")
    engine = create_engine(settings.sqlalchemy_database_url, connect_args={"connect_timeout": 5})
    provider = create_embedding_provider(settings)
    before = RetrievalLabService.snapshot_public(engine)
    production_files = {p.relative_to(PROJECT).as_posix(): sha(p) for p in (PROJECT / "knowledge").rglob("*.md")}
    output.mkdir(parents=True, exist_ok=True)
    dump(output / "inventory.json", inventory)
    dump(output / "public_before.json", before)
    metadata = {"started_at": datetime.now(timezone.utc).isoformat(),
                "source": _git_metadata(PROJECT), "manifest_sha256": inventory["manifest_sha256"],
                "embedding": {"provider": "http", "model": settings.knowledge_embedding_model,
                              "dimensions": provider.dimensions, "base_url": settings.knowledge_embedding_base_url},
                "protocol": json.loads((BUNDLE / "manifest.json").read_text(encoding="utf-8"))["predeclared_protocol"],
                "code_sha256": {p.relative_to(PROJECT).as_posix(): sha(p) for pattern in
                    ["app/services/knowledge*.py", "app/repositories/*knowledge*.py", "app/repositories/retrieval_lab.py",
                     "app/services/retrieval_lab.py", "app/evals/*retrieval*.py", "app/evals/t50_5.py", "app/db/vector_type.py"]
                    for p in PROJECT.glob(pattern)}}
    try:
        print("Rebuilding isolated synthetic corpus twice with real embeddings...", flush=True)
        lab = RetrievalLabService(engine, BUNDLE / "knowledge", provider, "t50_5_corpus")
        acceptance = lab.rebuild_acceptance()
        dump(output / "corpus_acceptance.json", {**acceptance, **lab.metadata()})
        for threshold in [.28, .25, .45]:
            print(f"Development: threshold={threshold}", flush=True)
            report = enrich(evaluate_dataset(splits["development"], lab.retrieval_modes(threshold)), reviews)
            dump(output / f"development_{threshold:.2f}.json", report)
        print("Holdout: frozen current threshold=0.28", flush=True)
        report = enrich(evaluate_dataset(splits["holdout"], lab.retrieval_modes(.28)), reviews)
        dump(output / "holdout_0.28.json", report)
        print("Regression: isolated production-source copy, original 11 cases", flush=True)
        regression = RetrievalLabService(engine, PROJECT / "knowledge", provider, "t50_5_regression")
        dump(output / "regression_acceptance.json", {**regression.rebuild_acceptance(), **regression.metadata()})
        dataset = load_retrieval_dataset(PROJECT / "evals" / "retrieval_dataset.json")
        validate_dataset_chunk_references(dataset, {c.evidence_id for c in regression.knowledge.list_chunks()})
        report = enrich(evaluate_dataset(dataset, regression.retrieval_modes(.28)))
        dump(output / "regression_0.28.json", report)
        dump(output / "scope_probes.json", scope_probes(regression))
        metadata["status"] = "COMPLETED"
    except Exception as exc:
        metadata["status"] = "FAILED"
        metadata["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        after = RetrievalLabService.snapshot_public(engine)
        final_files = {p.relative_to(PROJECT).as_posix(): sha(p) for p in (PROJECT / "knowledge").rglob("*.md")}
        isolation = {"public_before": before, "public_after": after,
                     "public_unchanged": before == after,
                     "production_knowledge_before": production_files,
                     "production_knowledge_after": final_files,
                     "production_knowledge_unchanged": production_files == final_files}
        dump(output / "isolation.json", isolation)
        metadata["finished_at"] = datetime.now(timezone.utc).isoformat()
        dump(output / "run.json", metadata)
        engine.dispose()
        if not isolation["public_unchanged"] or not isolation["production_knowledge_unchanged"]:
            raise RuntimeError("Isolation verification failed")
    print(f"Completed: {output}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--real", action="store_true", help="Explicitly rebuild isolated PostgreSQL indexes and call LM Studio")
    parser.add_argument("--output-dir", type=Path, default=PROJECT / "docs/reports/t50_5_results")
    args = parser.parse_args()
    if args.real:
        run(args.output_dir)
    else:
        inventory, _, _ = validate_bundle()
        print(json.dumps(inventory, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
