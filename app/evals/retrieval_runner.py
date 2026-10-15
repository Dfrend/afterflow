from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import SessionLocal, engine
from app.evals.retrieval_eval import (
    evaluate_dataset,
    load_retrieval_dataset,
    validate_dataset_chunk_references,
    write_report,
)
from app.repositories.knowledge_index import KnowledgeIndexRepository
from app.services.knowledge import KnowledgeService
from app.services.knowledge_embeddings import create_embedding_provider
from app.services.knowledge_retrieval import KnowledgeRetrievalService


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATASET = PROJECT_ROOT / "evals" / "retrieval_dataset.json"
DEFAULT_OUTPUT = PROJECT_ROOT / "eval-results" / "retrieval"


def _knowledge_fingerprint(root: Path) -> tuple[str, int, int, set[str]]:
    service = KnowledgeService(root)
    chunks = service.list_chunks()
    identities = {chunk.evidence_id for chunk in chunks}
    if len(identities) != len(chunks):
        raise ValueError("Knowledge source contains duplicate document_id:chunk_id identities")
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*.md")):
        relative = path.relative_to(root).as_posix()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest(), len(service.load_documents()), len(chunks), identities


def _retrieval_code_fingerprint(root: Path) -> str:
    paths = (
        root / "app" / "evals" / "retrieval_eval.py",
        root / "app" / "evals" / "retrieval_runner.py",
        root / "app" / "services" / "knowledge_retrieval.py",
    )
    digest = hashlib.sha256()
    for path in paths:
        relative = path.relative_to(root).as_posix()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _git_metadata(root: Path) -> dict[str, str | bool | None]:
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True, stderr=subprocess.DEVNULL
        ).strip()
        dirty = bool(subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=root, text=True, stderr=subprocess.DEVNULL
        ).strip())
    except (OSError, subprocess.CalledProcessError):
        return {"git_commit": None, "working_tree_dirty": None}
    return {"git_commit": commit, "working_tree_dirty": dirty}


def _database_metadata() -> dict[str, str]:
    if engine.dialect.name != "postgresql":
        raise RuntimeError(
            f"Retrieval Eval requires PostgreSQL, got {engine.dialect.name!r}"
        )
    with engine.connect() as connection:
        database_version = str(connection.scalar(text("select version()"))).split(",")[0]
        vector_version = connection.scalar(
            text("select extversion from pg_extension where extname = 'vector'")
        )
        if vector_version is None:
            raise RuntimeError("PostgreSQL extension pgvector is not installed")
    return {
        "database_dialect": engine.dialect.name,
        "database_version": database_version,
        "pgvector_version": str(vector_version),
    }


def run(args: argparse.Namespace) -> tuple[dict, Path, Path]:
    settings = get_settings()
    if settings.knowledge_embedding_provider != "http" and not args.allow_deterministic:
        raise RuntimeError(
            "This explicit Retrieval Eval defaults to real embeddings. Configure "
            "KNOWLEDGE_EMBEDDING_PROVIDER=http, or pass --allow-deterministic for "
            "an offline diagnostic run."
        )

    dataset = load_retrieval_dataset(args.dataset)
    knowledge_root = PROJECT_ROOT / "knowledge"
    knowledge_sha, document_count, chunk_count, known_ids = _knowledge_fingerprint(
        knowledge_root
    )
    validate_dataset_chunk_references(dataset, known_ids)

    repository = KnowledgeIndexRepository(SessionLocal)
    indexed_ids = {f"{entry.document_id}:{entry.chunk_id}" for entry in repository.list_all()}
    if indexed_ids != known_ids:
        missing = sorted(known_ids - indexed_ids)
        stale = sorted(indexed_ids - known_ids)
        raise RuntimeError(
            "PostgreSQL Knowledge Index does not match current Markdown source. "
            "Run python -m app.scripts.rebuild_knowledge_index first. "
            f"Missing identities: {missing}; stale identities: {stale}"
        )

    provider = create_embedding_provider(settings)
    lexical = KnowledgeRetrievalService(
        repository,
        provider,
        lexical_weight=1.0,
        vector_weight=0.0,
        minimum_vector_similarity=args.vector_threshold,
    )
    vector = KnowledgeRetrievalService(
        repository,
        provider,
        lexical_weight=0.0,
        vector_weight=1.0,
        minimum_vector_similarity=args.vector_threshold,
    )
    hybrid = KnowledgeRetrievalService(
        repository,
        provider,
        lexical_weight=args.lexical_weight,
        vector_weight=args.vector_weight,
        minimum_vector_similarity=args.vector_threshold,
    )
    # Diagnostic only: expose nearest-vector scores hidden below the configured cutoff.
    vector_raw = KnowledgeRetrievalService(
        repository,
        provider,
        lexical_weight=0.0,
        vector_weight=1.0,
        minimum_vector_similarity=-1.0,
    )
    report = evaluate_dataset(
        dataset,
        {
            "lexical_only": lexical,
            "vector_only": vector,
            "hybrid": hybrid,
            "vector_unthresholded_diagnostic": vector_raw,
        },
    )

    database = _database_metadata()
    timestamp = datetime.now(timezone.utc)
    report.update({
        "generated_at": timestamp.isoformat(),
        "dataset": {
            **report["dataset"],
            "path": str(Path(args.dataset).resolve().relative_to(PROJECT_ROOT))
            if Path(args.dataset).resolve().is_relative_to(PROJECT_ROOT)
            else str(Path(args.dataset).resolve()),
        },
        "embedding": {
            "provider": settings.knowledge_embedding_provider,
            "model": (
                settings.knowledge_embedding_model
                if settings.knowledge_embedding_provider == "http"
                else "deterministic"
            ),
            "dimension": provider.dimensions,
            "base_url": settings.knowledge_embedding_base_url
            if settings.knowledge_embedding_provider == "http"
            else None,
        },
        "knowledge": {
            "sha256": knowledge_sha,
            "document_count": document_count,
            "chunk_count": chunk_count,
        },
        "source": {
            **_git_metadata(PROJECT_ROOT),
            "retrieval_code_sha256": _retrieval_code_fingerprint(PROJECT_ROOT),
        },
        "environment": database,
        "retrieval_config": {
            "vector_threshold": args.vector_threshold,
            "hybrid_lexical_weight": hybrid.lexical_weight,
            "hybrid_vector_weight": hybrid.vector_weight,
            "candidate_multiplier": hybrid.candidate_multiplier,
            "max_candidates": hybrid.max_candidates,
            "vector_unthresholded_diagnostic": True,
        },
    })
    output_dir = Path(args.output_dir)
    if not output_dir.is_absolute():
        output_dir = PROJECT_ROOT / output_dir
    prefix = output_dir / f"retrieval-eval-{timestamp.strftime('%Y%m%dT%H%M%SZ')}"
    json_path, markdown_path = write_report(report, prefix)
    return report, json_path, markdown_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the explicit PostgreSQL Knowledge Retrieval Eval."
    )
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--vector-threshold", type=float, default=0.28)
    parser.add_argument("--lexical-weight", type=float, default=0.5)
    parser.add_argument("--vector-weight", type=float, default=0.5)
    parser.add_argument(
        "--allow-deterministic",
        action="store_true",
        help="Allow deterministic embeddings for an offline diagnostic run.",
    )
    args = parser.parse_args()
    if args.lexical_weight < 0 or args.vector_weight < 0:
        parser.error("hybrid weights must be non-negative")
    if args.lexical_weight + args.vector_weight <= 0:
        parser.error("at least one hybrid weight must be positive")
    if not -1 <= args.vector_threshold <= 1:
        parser.error("--vector-threshold must be between -1 and 1")

    try:
        report, json_path, markdown_path = run(args)
    except Exception as exc:
        print(f"Retrieval Eval failed: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc

    print(f"Dataset {report['dataset']['version']}: {report['dataset']['case_count']} cases")
    print(
        f"Embedding {report['embedding']['provider']} / {report['embedding']['model']} / "
        f"{report['embedding']['dimension']} dimensions"
    )
    for mode, data in report["modes"].items():
        metrics = data["metrics"]
        print(
            f"{mode}: Hit@K={metrics['Hit@K']}, Recall@K={metrics['Recall@K']}, "
            f"MRR={metrics['MRR']}, pass={metrics['pass_count']}/{metrics['case_count']}, "
            f"mean_latency_ms={metrics['latency_ms']['mean']}"
        )
    print(f"JSON report: {json_path}")
    print(f"Markdown report: {markdown_path}")


if __name__ == "__main__":
    main()
