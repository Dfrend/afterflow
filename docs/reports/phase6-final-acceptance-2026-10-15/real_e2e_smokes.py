"""One run each of existing knowledge and handoff smokes; no quality-case reruns."""
import sys
from pathlib import Path
PROJECT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(PROJECT))
from unittest.mock import patch
from app.db.session import SessionLocal, engine
from app.repositories.users import UserRepository
from app.repositories.support_agents import SupportAgentRepository
from app.services.dev_identities import DevIdentityService
from app.services.conversations import ConversationService
from app.services.retrieval_lab import RetrievalLabService
from app.evals.fixture_service import EvalFixtureService, PreparedFixture
from app.evals.t50_5 import dump
from app.scripts.knowledge_evidence_smoke_test import run_scenario
from app.scripts.agent_smoke_test import run_handoff_scenario

output=Path(__file__).resolve().parent
before=RetrievalLabService.snapshot_public(engine)
created=[]
original=ConversationService.create_conversation

def record(service,user_id):
    conversation=original(service,user_id)
    created.append((conversation.id,user_id))
    return conversation

results={}
try:
    print("A: explicit real product-scope knowledge smoke",flush=True)
    results['knowledge_scope_pairing']=run_scenario('scope_pairing')
    with SessionLocal() as session:
        users,support=DevIdentityService(UserRepository(session),SupportAgentRepository(session)).list_identities()
        user_id=next(user.id for user in users if user.name=='Seed User Alice')
        support_id=next(agent.id for agent in support if agent.name=='Seed Support Agent Maya')
    print("E: existing real Agent to support acceptance and close smoke",flush=True)
    with patch.object(ConversationService,'create_conversation',record):
        results['handoff_to_human']=run_handoff_scenario(user_id,support_id)
finally:
    fixtures=EvalFixtureService(SessionLocal)
    for cid,uid in created:
        fixtures.cleanup(PreparedFixture(fixture_id='t51_handoff_smoke',user_id=uid,owns_user=False,
            product_ids={},product_knowledge_keys={},order_ids={},order_item_ids={},conversation_id=cid))
    after=RetrievalLabService.snapshot_public(engine)
    dump(output/'real-e2e-smokes.json',{'results':results,'created_conversation_ids':[cid for cid,uid in created],
        'public_unchanged_after_cleanup':before==after})
    assert before==after
assert results and all(results.values())
