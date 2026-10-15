"""Retry setup only: original Seed handoff attempt stopped before calling LLM."""
import sys
from pathlib import Path
PROJECT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(PROJECT))
from unittest.mock import patch
from app.db.session import SessionLocal,engine
from app.evals.dataset import load_dataset
from app.evals.fixture_service import EvalFixtureService
from app.services.retrieval_lab import RetrievalLabService
from app.services.conversations import ConversationService
from app.services.dev_identities import DevIdentityService
from app.repositories.users import UserRepository
from app.repositories.support_agents import SupportAgentRepository
from app.evals.t50_5 import dump
from app.scripts.agent_smoke_test import run_handoff_scenario

output=Path(__file__).resolve().parent
data=load_dataset()
case=next(c for c in data.cases if c.id=='agent_user_request_handoff')
fixtures=EvalFixtureService(SessionLocal)
before=RetrievalLabService.snapshot_public(engine)
prepared=None
original=ConversationService.create_conversation
result=False
try:
    prepared=fixtures.prepare(data.fixtures[case.fixture],case,'t51-handoff-smoke-isolated',1)
    with SessionLocal() as session:
        _,support=DevIdentityService(UserRepository(session),SupportAgentRepository(session)).list_identities()
        support_id=next(a.id for a in support if a.name=='Seed Support Agent Maya')
    def record(service,user_id):
        conversation=original(service,user_id)
        assert user_id==prepared.user_id
        prepared.conversation_id=conversation.id
        return conversation
    with patch.object(ConversationService,'create_conversation',record):
        result=run_handoff_scenario(prepared.user_id,support_id)
finally:
    if prepared is not None:
        fixtures.cleanup(prepared)
    after=RetrievalLabService.snapshot_public(engine)
    dump(output/'handoff-isolated-smoke.json',{'status':'PASS' if result else 'FAIL',
        'setup':'Existing disposable EvalFixtureService recipe, actual DeepSeek and HTTP APIs',
        'first_attempt':'Preserved real-e2e-smokes.json; Seed active Conversation stopped preflight before model call',
        'public_unchanged_after_cleanup':before==after})
    assert before==after
assert result
