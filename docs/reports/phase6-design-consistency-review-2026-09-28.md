# Phase 6 Design Consistency Review

日期：2026-09-28

## 1. 结论

三份 Phase 6 核心设计文档的主干目标一致，但**目前不宜不加澄清地直接拆实现任务**。发现一处质保业务事实来源边界未写清，以及两处会影响 Retrieval / Eval 接口和测试契约的未定定义。先按第 4 节做最小文档澄清，再可编写 `phase6-implementation-tasks.md`；不需要推翻当前冻结方向或扩大范围。

## 2. Confirmed Consistent Decisions

- **目标 KnowledgeType / Scope 一致。** 两份 Phase 6 核心设计均采用 `POLICY / PRODUCT_INFO / USER_GUIDE / TROUBLESHOOTING / SERVICE_INFO / FAQ` 和 `PLATFORM / CATEGORY / BRAND / STORE / PRODUCT`。`topic` 是独立主题，不与 Type 混用。预设计审计中的旧枚举和 `product_id` 是当前实现快照，和 Phase 6 目标模型并不冲突。
- **WARRANTY_SERVICE 与 warranty_provider 区分一致。** `WARRANTY_SERVICE` 表示进入质保请求处理流程；`warranty_provider` 表示 `BRAND / STORE / NONE` 责任主体。期限、资格和责任主体由结构化数据 / Service 提供，Knowledge 负责解释、排障和服务渠道。
- **Retrieval 职责与生成职责一致。** Retrieval 负责 filter、retrieve、rank、return evidence；Agent 根据 Evidence 生成答案。`get_related_knowledge` 保留确定性 metadata lookup，`search_knowledge` 承担自然语言检索。文档没有把业务资格判断或最终回复生成交给 Retrieval。
- **Eval 分层与 Exit Criteria 对齐。** `Retrieval Correctness`、`Evidence Attribution`、`Answer Grounding`、`Business Safety` 的含义在核心目标与 Evaluation 文档中一致；安全判断仍走确定性 Service / Evaluator，自然语言不能可靠判断时保留 `NEEDS_REVIEW`。Document/Chunk 检索、Evidence 归属及安全回归均纳入 Exit Criteria。
- **阶段范围一致。** 完整 Seller / Marketplace、真实品牌或店铺客服系统、复杂 Rule Engine、Multi-Agent、MCP、长期 Memory、复杂 Planner、生产认证等均列为非目标。STORE 知识样例是单一代表场景，不等于引入完整 Marketplace。

依据：[Phase 6 总纲](../phases/phase6/phase6-grounded-agent-quality.md#L165)、[Retrieval 模型](../phases/phase6/knowledge-retrieval-design.md#L93)、[Warranty 业务边界](../architecture/warranty-domain-decision.md#L307)、[Evaluation 分层](../phases/phase6/grounding-evaluation-design.md#L125)。

## 3. Conflicts / Ambiguities

1. **质保业务事实的 Evidence 表达边界和字段名不一致。** Evaluation 文档示例称质保文档 Chunk 可记录 `warranty_months = 12`、`service_provider = BRAND`；总纲和 Warranty 决策则把 `warranty_months`、`warranty_provider` 明确列为结构化业务数据，并要求由 Service 判断。Retrieval 的 Evidence 结构也没有定义 `facts` 字段。文档没有说明 Chunk 中的这些事实是仅供自然语言 Grounding 比对的说明性副本，还是可以作为权威业务事实；同时 `service_provider` 是否等于 `warranty_provider` 也未定义。这会影响事实来源、Evaluator 输入，以及是否可能让 Knowledge 被用于质保业务判断。依据：[Grounding Evaluation §9](../phases/phase6/grounding-evaluation-design.md#L418)、[总纲 §6](../phases/phase6/phase6-grounded-agent-quality.md#L235)、[Retrieval §7](../phases/phase6/knowledge-retrieval-design.md#L384)、[Evidence Contract](../phases/phase6/knowledge-retrieval-design.md#L641)、[Warranty §6、§10](../architecture/warranty-domain-decision.md#L149)。
2. **STORE Scope 的可信 scope_key 来源未定义。** Warranty 文档允许 Phase 6 使用 Product 默认质保数据，除非 Case 要表达同一商品因销售来源不同而采用不同质保；但 Warranty 场景 C 和 Retrieval 初始知识集都要求 STORE 质保知识。检索设计禁止 LLM 伪造可信 Store Identity，且 Search 范围优先来自 Product / Order Tool 结果；然而目前示例只定义了 `Product.knowledge_key → PRODUCT.scope_key`，没有定义订单/商品如何提供可信 Store key。`warranty_provider = STORE` 只能给责任主体类型，不能标识具体 Store。依据：[scope_key 示例](../phases/phase6/knowledge-retrieval-design.md#L176)、[Search 范围约束](../phases/phase6/knowledge-retrieval-design.md#L616)、[Product / OrderItem 边界](../architecture/warranty-domain-decision.md#L194)、[Store 场景](../architecture/warranty-domain-decision.md#L423)。
3. **Evidence Attribution 覆盖范围与身份映射还未形成单一契约。** Retrieval 文档说 Retrieval 返回结构化 Evidence，但 `get_related_knowledge` 又被定义为保留的确定性 Document lookup，未说明它是否也返回可供 Agent 声明的 Evidence。与此同时，Eval 示例的 `required_chunks` 与 `required_evidence` 使用同一个 `document_id:chunk_id` 值；Retrieval 将 `evidence_id` 定义为稳定且至少指向 Document + Chunk，但没有明确它是否就等于该复合 Chunk ID，还是独立 Evidence ID。会影响 Tool 输出、Runtime 当前 Turn 白名单、Trace 字段和 Eval Ground Truth 的对接。依据：[Knowledge Tools](../phases/phase6/knowledge-retrieval-design.md#L600)、[Evidence Contract / Answer](../phases/phase6/knowledge-retrieval-design.md#L641)、[Eval Case 示例](../phases/phase6/grounding-evaluation-design.md#L253)、[归属 Evaluator](../phases/phase6/grounding-evaluation-design.md#L377)。

## 4. Recommended Documentation Fixes

- **先统一质保事实来源。** 在 [grounding-evaluation-design.md §9](../phases/phase6/grounding-evaluation-design.md#L418) 明确 `warranty_months` 与 `warranty_provider` 的确定性断言取自结构化 Business Tool / Service Fact；如果保留 Knowledge Chunk 中的说明性副本，明确它不具有资格或期限决策权。将 `service_provider` 替换为 `warranty_provider`，或定义二者不同含义。若保留 `required_evidence_facts`，在 [knowledge-retrieval-design.md §11 Evidence Contract](../phases/phase6/knowledge-retrieval-design.md#L641) 明确其字段、来源及不能覆盖 Business Fact 的边界。
- **明确 STORE key 的最小可信来源。** 在 [warranty-domain-decision.md §7 / §12](../architecture/warranty-domain-decision.md#L194) 和 [knowledge-retrieval-design.md §4.1 / §8.1](../phases/phase6/knowledge-retrieval-design.md#L176) 说明 STORE 场景中哪个已验证的业务对象字段或固定 Eval Fixture 值提供 Store `scope_key`，以及如何传给 Retrieval；若 Phase 6 不提供此事实，则将 Store-specific Eval 场景标为延期。无需引入完整 Seller / Marketplace 模型。
- **冻结 Knowledge Tool 与 Evidence ID 契约。** 在 [knowledge-retrieval-design.md §10–12](../phases/phase6/knowledge-retrieval-design.md#L600) 和 [grounding-evaluation-design.md §4 / §8](../phases/phase6/grounding-evaluation-design.md#L253) 明确 `get_related_knowledge` 和 `search_knowledge` 各自是否返回 Evidence；凡 Agent 可声明 `used_evidence_ids` 的结果必须能被当前 Turn Trace 记录。明确 `chunk_id` 的局部/全局范围、复合 Chunk ID 格式，以及 `evidence_id` 与该 ID 是否同一标识；据此统一 Eval 的 `required_chunks` / `required_evidence` 示例和字段语义。

上述澄清完成后，三份核心设计的职责边界和验收层次可以进入任务拆分。
