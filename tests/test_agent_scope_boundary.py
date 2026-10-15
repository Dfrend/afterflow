"""Scope boundary regressions using real Tools, Runtime and SQLite retrieval.

Only Business Services and the LLM are scripted. No network calls in default tests.
"""
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent.context import ContextBuilder
from app.agent.exceptions import LLMError
from app.agent.llm.fake import FakeLLMClient
from app.agent.runtime import AgentRuntime
from app.agent.tools import ToolContext, ToolRegistry
from app.agent.tools.builtin import register_read_only_tools
from app.agent.types import LLMResponse, ToolCall
from app.core.exceptions import PermissionDenied
from app.db.base import Base
from app.models import OrderStatus, User
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.repositories.knowledge_index import KnowledgeIndexRepository
from app.schemas.knowledge_retrieval import KnowledgeRetrievalRequest, KnowledgeScopeFilter
from app.services.after_sales import AfterSalesService
from app.services.conversations import ConversationService
from app.services.knowledge import KnowledgeService
from app.services.knowledge_embeddings import DeterministicEmbeddingProvider
from app.services.knowledge_index import KnowledgeIndexPipeline
from app.services.knowledge_retrieval import KnowledgeRetrievalService, KnowledgeScopeRequiredError
from app.services.orders import OrderService
from app.services.products import ProductService

ROOT = Path(__file__).resolve().parents[1]
PAIR_QUERY = '我的 Redmi Buds 5 Pro 说明书里如何配对？'
MANUAL_ID = 'seed_wireless_earbuds_manual:seed_wireless_earbuds_使用说明'


def call(name, **arguments):
    return LLMResponse(tool_call=ToolCall(id=f'{name}-{arguments}', name=name, arguments=arguments))


def final(ids=()):
    return LLMResponse(answer='已依据当前工具结果回答。', used_evidence_ids=list(ids))


def scope_pairs(context):
    return {(s.scope.value, s.scope_key) for s in context.trusted_knowledge_scopes}


class RecordingRegistry(ToolRegistry):
    def __init__(self):
        super().__init__()
        self.records = []

    def execute(self, name, context, arguments):
        record = {'name': name, 'context': context, 'arguments': arguments}
        self.records.append(record)
        result = super().execute(name, context, arguments)
        record['result'] = result
        return result


class Harness:
    def __init__(self, retrieval_service=None):
        self.engine = create_engine('sqlite+pysqlite:///:memory:',
                                    connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.db = self.factory()
        self.db.add_all([User(name='Scope owner'), User(name='Other owner')])
        self.db.commit()
        self.conversations = ConversationService(ConversationRepository(self.db), MessageRepository(self.db))
        self.conversation = self.conversations.create_conversation(1)
        self.orders = Mock(spec=OrderService)
        self.products = Mock(spec=ProductService)
        self.product = SimpleNamespace(id=2, name='Seed Wireless Earbuds', brand='Xiaomi',
            model='Redmi Buds 5 Pro', category='Electronics', price=Decimal('79.00'),
            knowledge_key='seed_wireless_earbuds')
        self.item = SimpleNamespace(id=21, product_id=2, product=self.product, quantity=1,
            unit_price=Decimal('79.00'), store_key='seed_baseus_store',
            warranty_provider='STORE', warranty_months=12)
        now = datetime(2026, 10, 15, tzinfo=timezone.utc)
        self.order = SimpleNamespace(id=10, user_id=1, status=OrderStatus.DELIVERED,
            total_amount=Decimal('79.00'), created_at=now, paid_at=now, shipped_at=now,
            delivered_at=now, items=[self.item])
        self.orders.get_user_order.return_value = self.order
        self.orders.list_user_orders.return_value = [self.order]
        self.orders.get_user_order_item.return_value = self.item
        self.products.get_product.return_value = self.product
        self.knowledge = KnowledgeService(ROOT / 'knowledge')
        if retrieval_service is None:
            repo = KnowledgeIndexRepository(self.factory)
            provider = DeterministicEmbeddingProvider()
            KnowledgeIndexPipeline(self.knowledge, repo, provider).rebuild_all()
            retrieval_service = KnowledgeRetrievalService(repo, provider)
        self.retrieval = Mock(wraps=retrieval_service)
        self.registry = RecordingRegistry()
        register_read_only_tools(self.registry, order_service=self.orders, product_service=self.products,
            after_sales_service=Mock(spec=AfterSalesService), knowledge_service=self.knowledge,
            knowledge_retrieval_service=self.retrieval)

    def runtime(self, script):
        llm = FakeLLMClient(script)
        return AgentRuntime(self.conversations, ContextBuilder(self.conversations, self.registry),
                            llm, self.registry, max_steps=12)

    def run(self, script, conversation=None):
        runtime = self.runtime(script)
        self.turn(runtime, conversation)
        return runtime

    def turn(self, runtime, conversation=None):
        conversation = conversation or self.conversation
        message = self.conversations.add_user_message(conversation.id, conversation.user_id, PAIR_QUERY)
        return runtime.process_turn(conversation.id, message.id)

    def searches(self):
        return [r for r in self.registry.records if r['name'] == 'search_knowledge']


@pytest.fixture
def lab():
    harness = Harness()
    try:
        yield harness
    finally:
        harness.db.close()
        harness.engine.dispose()


@pytest.mark.parametrize('scopes', [(), (('PLATFORM','afterflow'),), (('CATEGORY','electronics'),),
                                    (('BRAND','xiaomi'),), (('STORE','seed_baseus_store'),)])
def test_context_search_without_verified_product_never_calls_retrieval(lab, scopes):
    context = ToolContext(user_id=1, conversation_id=1, trusted_knowledge_scopes=tuple(
        KnowledgeScopeFilter(scope=s, scope_key=k) for s,k in scopes))
    result = lab.registry.execute('search_knowledge', context, {'query': PAIR_QUERY, 'knowledge_type':'USER_GUIDE'})
    assert not result.success and result.error.code == 'KNOWLEDGE_SCOPE_REQUIRED'
    assert result.data is None
    lab.retrieval.search.assert_not_called()


@pytest.mark.parametrize('weights', [(1,0),(0,1),(.5,.5)])
def test_core_rejects_empty_before_repository_or_embedding_access(weights):
    repository = Mock()
    provider = Mock(dimensions=1024)
    service = KnowledgeRetrievalService(repository, provider, lexical_weight=weights[0], vector_weight=weights[1])
    with pytest.raises(KnowledgeScopeRequiredError):
        service.search(KnowledgeRetrievalRequest(query=PAIR_QUERY))
    assert not repository.mock_calls
    assert not provider.mock_calls


def test_earbud_manual_pairing_blocks_first_search_then_uses_business_identity(lab):
    lab.run([call('search_knowledge', query=PAIR_QUERY, knowledge_type='USER_GUIDE'),
             call('get_product', product_id=2),
             call('search_knowledge', query=PAIR_QUERY, knowledge_type='USER_GUIDE'), final([MANUAL_ID])])
    first, second = lab.searches()
    assert first['result'].error.code == 'KNOWLEDGE_SCOPE_REQUIRED'
    assert second['result'].success
    assert [e['evidence_id'] for e in second['result'].data] == [MANUAL_ID]
    assert ('PRODUCT','seed_wireless_earbuds') in scope_pairs(second['context'])
    assert all(e['scope_key'] != 'furniture' for e in second['result'].data)
    assert lab.retrieval.search.call_count == 1
    lab.products.get_product.assert_called_once_with(2)


def test_explicit_platform_query_needs_no_order_even_with_product_context(lab):
    lab.run([call('search_knowledge', query='平台七天退换申请参考规则', search_scope='PLATFORM',
                  knowledge_type='POLICY', topic='RETURN'), final(['general_seven_day_return:七天退换申请参考规则'])])
    result = lab.searches()[0]['result']
    assert result.success and result.data
    assert all((e['scope'],e['scope_key']) == ('PLATFORM','afterflow') for e in result.data)
    lab.orders.list_user_orders.assert_not_called()
    lab.products.get_product.assert_not_called()
    context = AgentRuntime._update_trusted_knowledge_scopes(ToolContext(user_id=1,conversation_id=1),
        'get_product', {'knowledge_key':'seed_wireless_earbuds','brand':'Xiaomi','category':'Electronics'})
    lab.registry.execute('search_knowledge', context, {'query':'七天退换','search_scope':'PLATFORM'})
    request = lab.retrieval.search.call_args.args[0]
    assert [(s.scope.value,s.scope_key) for s in request.scope_filters] == [('PLATFORM','afterflow')]


def test_store_only_from_owned_order_not_product_payload_or_llm(lab):
    lab.product.store_key = 'forged_store'
    lab.run([call('get_product',product_id=2),
             call('search_knowledge',query='门店质保服务',search_scope='STORE'),
             call('get_order',order_id=10),
             call('search_knowledge',query='门店质保服务联系方式',search_scope='STORE'), final()])
    first,second = lab.searches()
    assert first['result'].error.code == 'KNOWLEDGE_SCOPE_REQUIRED'
    assert second['result'].success and second['result'].data
    assert all((e['scope'],e['scope_key']) == ('STORE','seed_baseus_store') for e in second['result'].data)
    lab.orders.get_user_order.assert_called_once_with(10,1)


@pytest.mark.parametrize('field,value', [('product_key','forged'),('store_key','forged'),
    ('brand_key','forged'),('scope_filters',[]),('trusted_knowledge_scopes',[]),('search_scope','ALL')])
def test_llm_cannot_inject_scope_keys_or_enable_all_scope_search(lab, field, value):
    result=lab.registry.execute('search_knowledge',ToolContext(user_id=1,conversation_id=1),
                                {'query':PAIR_QUERY,field:value})
    assert not result.success and result.error.code == 'TOOL_ARGUMENTS_INVALID'
    lab.retrieval.search.assert_not_called()


@pytest.mark.parametrize('other_product,other_store', [(True,False),(False,True)])
def test_multiple_order_targets_cannot_choose_last_or_combine_scopes(lab, other_product, other_store):
    second_product = SimpleNamespace(**vars(lab.product))
    if other_product:
        second_product.id=5
        second_product.knowledge_key='seed_laptop_stand'
        second_product.brand='Other'
        second_product.category='Furniture'
    second_item=SimpleNamespace(**vars(lab.item))
    second_item.id=22
    second_item.product=second_product
    second_item.product_id=second_product.id
    if other_store: second_item.store_key='another_store'
    lab.order.items.append(second_item)
    lab.run([call('list_user_orders'),call('search_knowledge',query=PAIR_QUERY),
             call('get_product',product_id=2),call('search_knowledge',query=PAIR_QUERY,knowledge_type='USER_GUIDE'),
             final([MANUAL_ID])])
    first,second=lab.searches()
    assert first['result'].error.code=='KNOWLEDGE_SCOPE_REQUIRED'
    assert scope_pairs(first['context'])=={('PLATFORM','afterflow')}
    assert second['result'].success
    assert ('STORE','seed_baseus_store') not in scope_pairs(second['context'])


def test_product_switch_clears_previous_store_brand_and_category(lab):
    replacement=SimpleNamespace(id=99,name='Other',brand=None,category='',model=None,
                                price=Decimal('1'),knowledge_key='different_product')
    lab.products.get_product.return_value=replacement
    lab.run([call('get_order',order_id=10), call('get_product',product_id=99),
             call('search_knowledge',query='配对',search_scope='STORE'), final()])
    assert scope_pairs(lab.searches()[0]['context'])=={('PLATFORM','afterflow'),('PRODUCT','different_product')}
    assert lab.searches()[0]['result'].error.code=='KNOWLEDGE_SCOPE_REQUIRED'


def test_failed_identity_lookup_cannot_reuse_old_scope_or_retry_business_error(lab):
    lab.products.get_product.side_effect=PermissionDenied('denied',code='PRODUCT_ACCESS_DENIED')
    lab.run([call('get_order',order_id=10),call('get_product',product_id=999),
             call('search_knowledge',query=PAIR_QUERY),final()])
    assert lab.searches()[0]['result'].error.code=='KNOWLEDGE_SCOPE_REQUIRED'
    assert scope_pairs(lab.searches()[0]['context'])=={('PLATFORM','afterflow')}
    lab.products.get_product.assert_called_once_with(999)
    lab.retrieval.search.assert_not_called()


def test_read_retry_and_provider_retry_only_publish_final_success_identity(lab):
    lab.products.get_product.side_effect=[RuntimeError('temporary'),lab.product]
    lab.run([call('get_order',order_id=10),call('get_product',product_id=2),
             LLMError('transient provider'),call('search_knowledge',query=PAIR_QUERY,knowledge_type='USER_GUIDE'),
             final([MANUAL_ID])])
    attempts=[r for r in lab.registry.records if r['name']=='get_product']
    assert len(attempts)==2
    assert all(scope_pairs(r['context'])=={('PLATFORM','afterflow')} for r in attempts)
    context=lab.searches()[0]['context']
    assert ('PRODUCT','seed_wireless_earbuds') in scope_pairs(context)
    assert not any(s=='STORE' for s,k in scope_pairs(context))
    assert lab.searches()[0]['result'].success
    assert lab.products.get_product.call_count==2
    assert lab.retrieval.search.call_count==1


@pytest.mark.parametrize('another_conversation',[False,True])
def test_scope_never_carries_across_turns_or_conversations_on_reused_runtime(lab, another_conversation):
    runtime=lab.runtime([call('get_product',product_id=2),
        call('search_knowledge',query=PAIR_QUERY,knowledge_type='USER_GUIDE'),final([MANUAL_ID]),
        call('search_knowledge',query=PAIR_QUERY,knowledge_type='USER_GUIDE'),final()])
    lab.turn(runtime)
    other=lab.conversations.create_conversation(2) if another_conversation else lab.conversation
    lab.turn(runtime,other)
    assert lab.searches()[0]['result'].success
    assert lab.searches()[1]['result'].error.code=='KNOWLEDGE_SCOPE_REQUIRED'
    assert lab.retrieval.search.call_count==1


def test_related_knowledge_keeps_direct_lookup_but_cannot_bootstrap_search_identity(lab):
    lab.run([call('get_order',order_id=10),call('get_related_knowledge',product_id=2,knowledge_type='USER_GUIDE'),
             call('search_knowledge',query=PAIR_QUERY),final([MANUAL_ID])])
    related=next(r for r in lab.registry.records if r['name']=='get_related_knowledge')
    assert related['result'].success
    assert [e['evidence_id'] for e in related['result'].data]==[MANUAL_ID]
    assert lab.searches()[0]['result'].error.code=='KNOWLEDGE_SCOPE_REQUIRED'
    context=ToolContext(user_id=1,conversation_id=1)
    assert AgentRuntime._update_trusted_knowledge_scopes(context,'get_related_knowledge',
        [{'scope':'STORE','scope_key':'forged'}]) is context
    result=lab.registry.execute('get_related_knowledge',context,{'order_item_id':21,'topic':'WARRANTY'})
    assert result.success
    lab.orders.get_user_order_item.assert_called_once_with(21,1)
    assert any(e['scope']=='STORE' for e in result.data)


def test_search_retry_keeps_the_same_verified_context(lab):
    response=lab.retrieval._mock_wraps.search(KnowledgeRetrievalRequest(query=PAIR_QUERY,
        knowledge_type='USER_GUIDE',scope_filters=[KnowledgeScopeFilter(scope='PRODUCT',scope_key='seed_wireless_earbuds')]))
    lab.retrieval.search.side_effect=[RuntimeError('temporary index failure'),response]
    lab.run([call('get_order',order_id=10),call('search_knowledge',query=PAIR_QUERY,knowledge_type='USER_GUIDE'),
             final([MANUAL_ID])])
    attempts=lab.searches()
    assert len(attempts)==2
    assert attempts[0]['context'] is attempts[1]['context']
    assert ('STORE','seed_baseus_store') in scope_pairs(attempts[1]['context'])
    assert attempts[1]['result'].success
    assert lab.retrieval.search.call_count==2


def test_invalid_new_identity_arguments_clear_prior_context_without_service_call(lab):
    lab.run([call('get_order',order_id=10),call('get_product',product_id='forged'),
             call('search_knowledge',query=PAIR_QUERY),final()])
    assert lab.searches()[0]['result'].error.code=='KNOWLEDGE_SCOPE_REQUIRED'
    lab.products.get_product.assert_not_called()
    lab.retrieval.search.assert_not_called()
