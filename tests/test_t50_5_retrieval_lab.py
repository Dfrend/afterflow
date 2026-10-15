"""Offline checks for corpus sealing, reviewed labels and lab boundaries."""
from pathlib import Path
import shutil
import tempfile
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.evals.t50_5 import BUNDLE, validate_bundle, validate_ground_truth
from app.models.knowledge_chunk_index import KnowledgeChunkIndex
from app.repositories.knowledge_index import KnowledgeIndexRepository
from app.repositories.retrieval_lab import isolated_index_repository
from app.services.knowledge import KnowledgeService
from app.services.knowledge_embeddings import DeterministicEmbeddingProvider
from app.services.retrieval_lab import RetrievalLabService
from app.schemas.knowledge_retrieval import KnowledgeRetrievalRequest, KnowledgeScopeFilter


def test_frozen_bundle_has_reviewed_ground_truth_and_required_coverage():
    inventory, splits, reviews = validate_bundle()
    assert (inventory['document_count'], inventory['chunk_count']) == (30, 160)
    assert inventory['split_counts'] == {'development': 30, 'holdout': 20}
    assert set(inventory['scope_documents']) == {'PLATFORM', 'CATEGORY', 'BRAND', 'STORE', 'PRODUCT'}
    assert len(inventory['oversized_chunks']) == 5
    assert len([d for d in inventory['documents'] if d['chunks'] == 11]) == 5
    assert sum(c.expect_empty for d in splits.values() for c in d.cases) == 12
    assert len(reviews) == 50


@pytest.mark.parametrize('mutation', ['content', 'new_file', 'holdout', 'review'])
def test_freeze_seal_rejects_changed_sources_labels_and_new_files(mutation):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / 'bundle'
        shutil.copytree(BUNDLE, root)
        target = {'content': root / 'knowledge/product/syn_aero100_manual.md',
                  'new_file': root / 'knowledge/stray.md',
                  'holdout': root / 'holdout.json',
                  'review': root / 'ground_truth_review.json'}[mutation]
        with target.open('a', encoding='utf-8') as f:
            f.write('\nchanged')
        with pytest.raises(ValueError, match='Frozen'):
            validate_bundle(root)


def test_reference_validator_rejects_required_chunk_outside_scope_and_stale_quote():
    _, splits, reviews = validate_bundle()
    chunks = {c.evidence_id: c for c in KnowledgeService(BUNDLE / 'knowledge').list_chunks()}
    case = splits['development'].cases[0]
    wrong = case.model_copy(update={'scope_context': [KnowledgeScopeFilter(scope='PRODUCT', scope_key='aero100p')]})
    dataset = splits['development'].model_copy(update={'cases': [wrong]})
    with pytest.raises(ValueError, match='contradicts filters'):
        validate_ground_truth(dataset, chunks, reviews)
    dataset = splits['development'].model_copy(update={'cases': [case]})
    changed = {**reviews, case.case_id: {**reviews[case.case_id], 'required_source_quotes': {}}}
    with pytest.raises(ValueError, match='stale'):
        validate_ground_truth(dataset, chunks, changed)
    negative = next(c for c in splits['development'].cases if c.expect_empty)
    with pytest.raises(ValueError, match='absence review'):
        validate_ground_truth(dataset.model_copy(update={'cases': [negative]}), chunks,
                              {negative.case_id: {}})


@pytest.mark.parametrize('schema', ['public', 't50_5_corpus;DROP SCHEMA public', '', 't50_5_other'])
def test_isolation_refuses_unreserved_schema_before_accessing_engine(schema):
    with pytest.raises(ValueError, match='reserved'):
        isolated_index_repository(None, schema)


def test_lab_refuses_sqlite_as_real_postgres_acceptance():
    engine = create_engine('sqlite+pysqlite:///:memory:')
    try:
        with pytest.raises(ValueError, match='PostgreSQL'):
            isolated_index_repository(engine, 't50_5_corpus')
    finally:
        engine.dispose()


def test_offline_full_corpus_rebuild_removes_stale_identity_and_scope_distractors():
    engine = create_engine('sqlite+pysqlite:///:memory:')
    KnowledgeChunkIndex.__table__.create(engine)
    repository = KnowledgeIndexRepository(sessionmaker(bind=engine, expire_on_commit=False))
    try:
        with patch('app.services.retrieval_lab.isolated_index_repository', return_value=repository):
            lab = RetrievalLabService(engine, BUNDLE / 'knowledge', DeterministicEmbeddingProvider(), 't50_5_corpus')
        acceptance = lab.rebuild_acceptance()
        assert acceptance['chunk_count'] == 160
        assert acceptance['stale_sentinel_removed']
        for mode in lab.retrieval_modes().values():
            response = mode.search(KnowledgeRetrievalRequest(query='耳机配对 升降椅 安装',
                scope_filters=[KnowledgeScopeFilter(scope='PRODUCT', scope_key='aero100')],
                knowledge_type='USER_GUIDE', topic='MANUAL', top_k=100))
            assert all((r.scope.value, r.scope_key, r.knowledge_type.value, r.topic) ==
                       ('PRODUCT', 'aero100', 'USER_GUIDE', 'MANUAL') for r in response.results)
            # Pairing Scope with a key in another Scope must never match.
            mismatch = mode.search(KnowledgeRetrievalRequest(query='家具配对扶手',
                scope_filters=[KnowledgeScopeFilter(scope='PRODUCT', scope_key='furniture')]))
            assert not mismatch.results
    finally:
        engine.dispose()
