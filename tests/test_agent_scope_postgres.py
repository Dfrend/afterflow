"""Explicit PostgreSQL/Qwen3 scope acceptance; skipped by default.

AFTERFLOW_RUN_SCOPE_ACCEPTANCE=1 python -m pytest tests/test_agent_scope_postgres.py -q
Business Services/LLM in the Runtime test are scripted; retrieval/index are real.
"""
import json
import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine

from app.core.config import get_settings
from app.evals.retrieval_eval import evaluate_dataset, load_retrieval_dataset
from app.evals.t50_5 import scope_probes, validate_bundle
from app.services.knowledge_embeddings import create_embedding_provider
from app.services.retrieval_lab import RetrievalLabService
from test_agent_scope_boundary import Harness, call, final, PAIR_QUERY, MANUAL_ID

pytestmark = pytest.mark.skipif(os.getenv('AFTERFLOW_RUN_SCOPE_ACCEPTANCE') != '1',
    reason='set AFTERFLOW_RUN_SCOPE_ACCEPTANCE=1 for real PostgreSQL/Qwen3 acceptance')
PROJECT=Path(__file__).resolve().parents[1]
OUTPUT=PROJECT/'docs/reports/t50_6_results'


def dump(name, data):
    OUTPUT.mkdir(exist_ok=True)
    (OUTPUT/name).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


@pytest.fixture(scope='module')
def pg_lab():
    settings=get_settings()
    assert settings.knowledge_embedding_provider=='http'
    assert settings.knowledge_embedding_model=='text-embedding-qwen3-embedding-0.6b'
    assert settings.afterflow_embedding_dimension==1024
    engine=create_engine(settings.sqlalchemy_database_url,connect_args={'connect_timeout':5})
    before=RetrievalLabService.snapshot_public(engine)
    try:
        lab=RetrievalLabService(engine,PROJECT/'knowledge',create_embedding_provider(settings),'t50_5_regression')
        acceptance=lab.rebuild_acceptance()
        assert acceptance['chunk_count']==14
        metadata=lab.metadata()
        assert metadata['embedding_type']=='vector(1024)'
        assert {'ix_kci_lexical_gin','ix_kci_embedding_hnsw'}.issubset(metadata['indexes'])
        dump('postgres_acceptance.json',{**acceptance,**metadata})
        yield lab
    finally:
        after=RetrievalLabService.snapshot_public(engine)
        dump('isolation.json',{'before':before,'after':after,'public_unchanged':before==after})
        engine.dispose()
        assert before==after


def test_original_eleven_retrieval_cases_match_t50_5(pg_lab):
    dataset=load_retrieval_dataset(PROJECT/'evals/retrieval_dataset.json')
    report=evaluate_dataset(dataset,pg_lab.retrieval_modes())
    previous=json.loads((PROJECT/'docs/reports/t50_5_results/regression_0.28.json').read_text(encoding='utf-8'))
    for mode,data in report['modes'].items():
        assert data['metrics']['pass_count']==11
        for current,baseline in zip(data['case_results'],previous['modes'][mode]['case_results'],strict=True):
            assert current['case_id']==baseline['case_id']
            assert [r['evidence_id'] for r in current['actual_top_k']]==[r['evidence_id'] for r in baseline['actual_top_k']]
    dump('retrieval_regression.json',report)


def test_runtime_earbud_pairing_with_real_pg_retrieval(pg_lab):
    harness=Harness(retrieval_service=pg_lab.retrieval_modes()['hybrid'])
    try:
        harness.run([call('search_knowledge',query=PAIR_QUERY,knowledge_type='USER_GUIDE'),
                     call('get_product',product_id=2),
                     call('search_knowledge',query=PAIR_QUERY,knowledge_type='USER_GUIDE'),final([MANUAL_ID])])
        first,second=harness.searches()
        assert first['result'].error.code=='KNOWLEDGE_SCOPE_REQUIRED'
        assert [r['evidence_id'] for r in second['result'].data]==[MANUAL_ID]
        dump('runtime_pg_pairing.json',{'llm':'FakeLLM; scripted Business Services; real PostgreSQL/Qwen3 retrieval',
            'query':PAIR_QUERY,'calls':[{'tool':r['name'],'context':r['context'].model_dump(mode='json'),
                                       'result':r['result'].model_dump(mode='json')} for r in harness.registry.records]})
    finally:
        harness.db.close()
        harness.engine.dispose()


def test_scope_boundary_probes_and_frozen_t50_5_bundle(pg_lab):
    inventory,_,_=validate_bundle()
    result=scope_probes(pg_lab)
    assert result['probes'][0]['core_rejected_empty_scope']
    assert result['probes'][0]['tool_error']['code']=='KNOWLEDGE_SCOPE_REQUIRED'
    assert [r['document_id'] for r in result['probes'][1]['top_k']]==['seed_wireless_earbuds_manual']
    assert result['probes'][2]['top_k']==[]
    dump('scope_probes.json',{'manifest_sha256':inventory['manifest_sha256'],**result})
