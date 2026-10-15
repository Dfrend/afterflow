"""Run from repository root after other DB writers stop; current fixed config only.
python docs/reports/phase6-final-acceptance-2026-10-15/replay_retrieval.py
"""
import json
import sys
from pathlib import Path
from datetime import datetime, timezone
PROJECT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT))
from sqlalchemy import create_engine
from app.core.config import get_settings
from app.services.knowledge_embeddings import create_embedding_provider
from app.services.retrieval_lab import RetrievalLabService
from app.evals.t50_5 import BUNDLE, validate_bundle, enrich, scope_probes, dump
from app.evals.retrieval_eval import evaluate_dataset, load_retrieval_dataset

output = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parent / "retrieval"
inventory, splits, reviews = validate_bundle()
settings = get_settings()
assert settings.knowledge_embedding_provider == "http"
assert settings.knowledge_embedding_model == "text-embedding-qwen3-embedding-0.6b"
assert settings.afterflow_embedding_dimension == 1024
engine = create_engine(settings.sqlalchemy_database_url)
provider = create_embedding_provider(settings)
before = RetrievalLabService.snapshot_public(engine)
started = datetime.now(timezone.utc).isoformat()
try:
    dump(output / "inventory.json", inventory)
    lab = RetrievalLabService(engine, BUNDLE / "knowledge", provider, "t50_5_corpus")
    print("Synthetic corpus: two real rebuilds", flush=True)
    dump(output / "corpus_acceptance.json", {**lab.rebuild_acceptance(), **lab.metadata()})
    for split, dataset in splits.items():
        print(f"Frozen {split}: fixed threshold 0.28, three modes", flush=True)
        report = enrich(evaluate_dataset(dataset, lab.retrieval_modes(.28)), reviews)
        dump(output / f"{split}.json", report)
    regression = RetrievalLabService(engine, PROJECT / "knowledge", provider, "t50_5_regression")
    dump(output / "regression_acceptance.json", {**regression.rebuild_acceptance(), **regression.metadata()})
    dataset = load_retrieval_dataset(PROJECT / "evals/retrieval_dataset.json")
    dump(output / "regression.json", enrich(evaluate_dataset(dataset, regression.retrieval_modes(.28))))
    dump(output / "scope_probes.json", scope_probes(regression))
finally:
    after = RetrievalLabService.snapshot_public(engine)
    dump(output / "isolation.json", {"before": before, "after": after, "public_unchanged": before == after})
    dump(output / "run.json", {"started_at": started, "finished_at": datetime.now(timezone.utc).isoformat(),
        "manifest_sha256": inventory["manifest_sha256"], "threshold": .28, "hybrid_weights": [.5,.5],
        "model": settings.knowledge_embedding_model, "dimensions": 1024})
    engine.dispose()
    assert before == after
print("Retrieval replay completed", flush=True)
