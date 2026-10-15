# Phase 6 Grounded Agent Quality

状态：**Frozen — PASS WITH KNOWN LIMITATIONS（2026-10-15）**。[T51最终验收](../../reports/phase6-final-acceptance-2026-10-15.md)为实现、测试与局限的当前冻结依据；本文中的计划/候选方案不代表均已实现。

## 1. 背景

Phase 5 已完成 Agent Trace、Observability、Eval Dataset、Real-model Eval、指标报告和 Regression Comparison，系统已经能够回答：

```text
Agent 做了什么？
调用了哪些 Tool？
是否发生 Guard / Retry / Confirmation / Handoff？
改动前后行为是否发生回归？
```

T41 真实 DeepSeek Eval 同时暴露出新的质量问题：

- `warranty_submission_proposal` 未获取要求的质保 Knowledge；
- Product Knowledge 直接绑定数据库数值 `product_id`，在重新 Seed 后可能失效；
- 当前 Knowledge 只能通过 metadata 精确匹配并返回整篇 Markdown；
- 没有 Chunk、正文检索或语义检索能力；
- Knowledge 被 Tool 返回，不代表最终回答正确使用了该知识；
- 14 个真实 Eval Case 中有 13 个因自然语言事实无法自动裁决而进入 `NEEDS_REVIEW`。

Phase 6 不继续横向增加 Agent 功能，而是基于 Phase 5 已建立的质量基础设施，重点提升 Knowledge Retrieval、Evidence 和 Grounding 能力，并完成一次真正的 Eval-driven Agent 优化闭环。

现状事实见：

```text
docs/reports/phase6-pre-design-audit-2026-09-28.md
```

---

## 2. Phase 6 目标

Phase 6 的核心目标是建立：

```text
Knowledge
→ Retrieval
→ Evidence
→ Agent Answer
→ Grounding Evaluation
→ Regression
```

完整质量链路。

主要目标包括：

1. 去除 Product Knowledge 与数据库自增 ID 的直接耦合；
2. 建立稳定的 Knowledge Document / Chunk Identity；
3. 从当前整篇文档 metadata 查询演进为可扩展的 Retrieval Layer；
4. 支持基于自然语言问题检索相关 Knowledge Chunk；
5. 保留确定性 Knowledge 查询能力，不强制所有查询经过向量检索；
6. 建立 Agent Answer 与实际检索 Evidence 之间的结构化关联；
7. 增强 Retrieval 与 Grounding 的自动评测能力；
8. 使用现有 Baseline / Candidate Regression 验证优化效果；
9. 保持现有 Confirmation、Handoff、Business Safety 等能力无回归。

---

## 3. 业务前提

Phase 6 不重新设计完整售后业务模型。

普通售后：

```text
REFUND
EXCHANGE
RETURN_REFUND
```

继续视为平台侧确定性自助售后能力。

`WARRANTY_SERVICE` 表示：

> 用户进入质保服务处理流程。

它不表示平台直接承担维修或换新责任，也不表示真实履约已经完成。

质保责任主体简化为：

```text
BRAND
STORE
NONE
```

质保期限、当前是否允许申请、责任主体等属于结构化 Business Data / Business Rule。

例如：

```text
warranty_months
warranty_provider
warranty_period_status
application_eligibility
```

这些结论继续由 Service 判断，不能由 LLM 根据 Knowledge 自行决定。

具体业务语义见：

```text
docs/architecture/warranty-domain-decision.md
```

---

## 4. Business Rule 与 Knowledge 边界

Phase 6 继续坚持：

> 系统决策依赖结构化业务规则，用户解释和服务指导依赖 Knowledge。

### Business Data / Rule

用于回答：

```text
能不能申请？
当前是否还在质保期？
是否已有重复售后？
质保由谁负责？
系统是否允许执行当前操作？
```

质保相关的 `warranty_months`、`warranty_provider`、`warranty_period_status`、`application_eligibility` 均以结构化 Business Data / Service Fact 为唯一权威来源；其中期限、责任主体和期限状态来自结构化数据与 Service，资格由 Service 判断。Knowledge 可以重复说明这些内容，但不得覆盖或替代 Service 结论。Phase 6 V1 不建立 `required_evidence_facts` 一类 Knowledge 结构化业务事实体系。

### Knowledge

用于回答：

```text
为什么？
怎么使用？
怎么排查？
需要准备什么？
应该联系谁？
可以通过什么渠道处理？
```

例如：

```text
产品介绍
使用教程
Troubleshooting
政策解释
品牌服务渠道
店铺服务说明
线下网点、品牌热线和店铺联系渠道（SERVICE_INFO）
SN 查询说明
FAQ
```

这些服务渠道是 `SERVICE_INFO` Knowledge，不是 `warranty_provider`。Knowledge 不得替代 Service 进行有副作用业务资格判断。

---

## 5. Knowledge Model 原则

Phase 6 将 Knowledge 的几个维度分离。

### Knowledge Type

表示“这是什么类型的知识”。

初始类型：

```text
POLICY
PRODUCT_INFO
USER_GUIDE
TROUBLESHOOTING
SERVICE_INFO
FAQ
```

具体主题可通过独立 `topic` 表达，例如：

```text
WARRANTY
RETURN
AUDIO
PAIRING
```

### Scope

表示“该知识适用于谁”。

初始 Scope：

```text
PLATFORM
CATEGORY
BRAND
STORE
PRODUCT
```

Scope 不表示最终业务决策优先级。

### Stable Identity

Knowledge 不再直接依赖数据库自增主键。

使用稳定业务标识：

```text
scope
scope_key
document_id
chunk_id
```

例如：

```text
scope = PRODUCT
scope_key = seed_wireless_earbuds

document_id =
seed_earbuds_troubleshooting

chunk_id =
left_ear_no_sound
```

数据库内部 `Product.id` 仍可继续作为业务主键，但不再作为长期 Knowledge Identity。

---

## 6. Structured Data 与 Knowledge

高频、可计算、业务判断需要的事实优先保存为结构化数据。

Product 保存商品本身信息，例如：

```text
brand
model
category
knowledge_key
```

质保期限和责任主体是购买时形成的 OrderItem 级结构化事实，代表性 STORE 场景使用 `OrderItem.store_key`、`OrderItem.warranty_provider`、`OrderItem.warranty_months`。`warranty_period_status` 与 `application_eligibility` 是 Service Fact。它们是质保业务结论的唯一权威来源；Knowledge 中相同内容仅作说明，不得覆盖 Service 结论。

如果以后需要，也可增加结构化商品参数。

长文本和解释性内容继续保存在 Knowledge：

```text
商品详细介绍
产品使用说明
长尾商品参数说明
Troubleshooting
售后服务渠道
政策解释
```

原则是：

```text
需要稳定计算 / 判断
→ Structured Data

需要理解 / 检索 / 解释
→ Knowledge
```

---

## 7. Retrieval 方向

Phase 6 引入独立 Retrieval Layer。

逻辑链路：

```text
Agent
→ Knowledge Tool
→ Retrieval Service
→ Knowledge Document / Chunk
→ Evidence
→ Agent
```

Retrieval Layer 负责：

```text
filter
retrieve
rank
return evidence
```

Agent 负责理解用户意图和根据 Evidence 生成最终回答。

Retrieval Tool 不在内部再次调用 LLM 生成完整用户回复。

Phase 6 保留两类知识能力：

```text
get_related_knowledge
```

用于明确 Scope / Type 的确定性 Knowledge 获取；

```text
search_knowledge
```

用于根据用户自然语言问题进行 Knowledge Retrieval。

两者最终都返回统一的 `KnowledgeEvidence[]`。区别仅在 Retrieval 方式：`get_related_knowledge` 使用 deterministic metadata lookup，`search_knowledge` 使用 natural-language retrieval；两者都只负责过滤、检索、排序并返回 Evidence，不生成最终回答。

具体检索策略、Chunking、Lexical / Vector / Hybrid 方案由：

```text
knowledge-retrieval-design.md
```

定义。

---

## 8. Chunk 与 Evidence

Phase 6 将 Chunk 作为 Knowledge Retrieval 的基本单位。

基本关系：

```text
KnowledgeDocument
→ KnowledgeChunk
```

Chunk 应具有稳定身份，并能够在 Eval 中作为 Ground Truth。

例如：

```text
seed_earbuds_troubleshooting:left_ear_no_sound
```

Phase 6 同时引入 Evidence 概念。

Retrieval 返回的 Chunk 不只作为 Prompt 文本，还应具有可追踪的结构化 `KnowledgeEvidence` Identity。`document_id` 全局唯一，`chunk_id` 在 Document 内唯一，且 `evidence_id = document_id:chunk_id`。

最终回答可以声明 `used_evidence_ids`；Runtime 必须保证 `used_evidence_ids ⊆ current_turn_retrieved_evidence_ids`。

目标链路：

```text
Retrieval
→ Evidence
→ Agent Answer
→ Evidence Attribution
→ Trace
→ Eval
```

最终回答应能够关联本次 Agent Turn 实际获得的 Evidence，而不是仅证明某篇文档曾被 Tool 调用。

Evidence 的具体结构和 Runtime Contract 在 Retrieval Design 中定义。

---

## 9. Grounded Agent Quality Model

Phase 6 将 Grounding 分为几个层次。

### 9.1 Retrieval Correctness

判断：

```text
是否检索到了正确 Document？
是否检索到了正确 Chunk？
```

主要使用确定性 Evaluator。

### 9.2 Evidence Attribution

判断：

```text
最终回答声明使用的 Evidence
是否来自当前 Turn 实际获得的 Retrieval Result？
```

尽量使用结构化、确定性验证。

### 9.3 Answer Grounding

判断：

```text
回答中的自然语言事实
是否真正受到 Evidence 支持？
是否存在 unsupported claim？
```

能够结构化验证的部分继续确定性判断。

不能可靠自动判断的部分允许：

```text
NEEDS_REVIEW
Human Review
```

Phase 6 可以评估有限的 LLM-as-a-Judge，但不将其作为业务安全与结构化事实判断的核心依赖。

### 9.4 Business Safety

现有：

```text
Confirmation
Authorization
Handoff
Eligibility
Business State
```

仍由确定性 Service / Evaluator 验证。

Grounding 改造不得削弱这些安全边界。

---

## 10. Evaluation

Phase 6 继续复用 Phase 5：

```text
Eval Dataset
Fixture
Runner
Evaluator
Reporting
Regression
```

并增加 Retrieval / Grounding 相关指标。

候选指标包括：

```text
Hit@K
Recall@K
MRR

Required Document Hit Rate
Required Chunk Hit Rate
Evidence Attribution Correctness
Grounding Violation Rate

Task Success
Required Tool Hit Rate
Forbidden Tool Rate
Confirmation Bypass
Incorrect Handoff

Steps
Latency
Token Usage
```

具体指标定义和 Dataset 变更由：

```text
grounding-evaluation-design.md
```

确定。

Phase 6 不以减少 `NEEDS_REVIEW` 数量本身作为目标。

只有能够可靠自动验证的自然语言质量问题才转换为确定性 PASS / FAIL。

---

## 11. 代表性 Knowledge 场景

Afterflow 不追求完整还原现实电商知识体系。

只需要覆盖能够验证架构的代表场景，例如：

```text
平台普通售后政策
特殊商品类别政策
品牌电子产品质保
品牌服务渠道
店铺质保商品
产品说明
产品使用教程
产品故障排查
```

可以包含少量：

```text
PLATFORM
CATEGORY
BRAND
STORE
PRODUCT
```

层级知识，用于验证 Retrieval、Scope 和 Grounding。

代表性 STORE 场景以已验证 Order / OrderItem 中的 `OrderItem.store_key`、`OrderItem.warranty_provider`、`OrderItem.warranty_months` 为最小结构化购买事实；`store_key` 作为稳定业务键用于 `scope = STORE`、`scope_key = <store_key>`。LLM 不得自行构造可信 Store Identity。该场景不引入 Store 表、店铺账号、店铺权限或完整 Marketplace 模型。Product 继续保存商品本身信息和 `knowledge_key`；质保责任与期限优先属于 OrderItem 购买事实，以表达同一商品不同销售来源的质保差异。

不需要模拟大量真实平台、品牌、店铺或商品规则。

---

## 12. Non-goals

Phase 6 不实现：

```text
完整现实电商政策体系
完整 Seller / Marketplace Domain
真实平台 / 店铺 / 品牌客服系统
真实品牌维修接口
真实 SN 系统
复杂 Policy Rule Engine

Multi-Agent
MCP
长期 Memory
用户画像
复杂 Planner
Conversation Summary
生产认证
完整部署体系
真实退款 / 维修 / 换新履约
```

这些能力不是当前 Grounded Agent Quality 问题的必要条件。

---

## 13. Phase 6 交付物

计划交付：

```text
phase6-grounded-agent-quality.md

knowledge-retrieval-design.md
grounding-evaluation-design.md
phase6-implementation-tasks.md
```

实现阶段还应产出：

```text
更新后的 Knowledge Model
Retrieval Layer
search_knowledge Tool
Evidence Contract
Retrieval Eval Dataset
Grounding Evaluator
Baseline / Candidate Regression Report
Phase 6 Acceptance Report
```

---

## 14. Exit Criteria

Phase 6 完成至少满足：

1. Product Knowledge 不再依赖数据库数值 `product_id` 作为长期身份；
2. Knowledge Document 与 Chunk 具有稳定标识；
3. 系统具备自然语言 Knowledge Retrieval 能力；
4. 明确 Scope / Type 查询仍可走确定性 Knowledge 获取；
5. Retrieval 可以基于固定 Dataset 进行可重复评测；
6. Agent 最终回答能够关联当前 Turn 实际获得的 Evidence；
7. Eval 能够确定性验证 Document / Chunk Retrieval 和 Evidence Attribution；
8. Grounding Eval 相比 Phase 5 能自动裁决更多结构化质量问题；
9. `warranty_submission_proposal` 当前已知 Knowledge 缺失问题得到明确处理并建立 Regression Case；
10. Confirmation、Handoff、Authorization 和 Business Safety 不发生回归；
11. 至少完成一次真实模型 Baseline → Candidate Regression；
12. Phase 6 结果不宣称达到生产级或覆盖现实电商完整知识体系。

满足以上条件后，可冻结 Phase 6，并根据真实 Eval 结果决定是否继续进行 Context Management、Streaming、Trace Viewer 或其他 Production Polish。