# Phase 6 Implementation Tasks

状态：**Frozen — PASS WITH KNOWN LIMITATIONS（2026-10-15）**。[T51最终验收](../../reports/phase6-final-acceptance-2026-10-15.md)为实现、测试与局限的当前冻结依据；本文中的计划/候选方案不代表均已实现。

## 1. 阶段目标

Phase 6 将当前：

```text
Metadata Knowledge Lookup
→ Full Markdown
→ Agent Answer
```

演进为：

```text
Stable Knowledge Model
→ Document / Chunk
→ Hybrid Retrieval
→ KnowledgeEvidence
→ Agent Answer + Evidence Attribution
→ Retrieval / Grounding Eval
→ Baseline / Candidate Regression
```

本阶段不扩大 Agent 功能范围，重点完成 Knowledge Retrieval 与 Grounded Agent Quality 闭环。

---

# Round 1：Knowledge 基础模型与业务数据边界

目标：先冻结 Retrieval 后续依赖的数据身份和业务事实来源。

## T42 — Knowledge Identity & Business Data Migration

完成：

- KnowledgeType / Scope 新模型；
- `scope_key` stable identity；
- Product `knowledge_key`；
- OrderItem：
  - `store_key`
  - `warranty_provider`
  - `warranty_months`
- 去除 Knowledge 对数据库数值 `product_id` 的长期依赖；
- 迁移现有 Knowledge Front Matter、Seed 和 Fixture；
- 保持现有业务 API / Service 行为兼容。

重点保证：

```text
Business Fact
≠
Knowledge Explanation
```

---

## T43 — Knowledge Document / Chunk Pipeline

完成：

```text
Markdown
→ Front Matter Validation
→ KnowledgeDocument
→ Heading-aware Chunking
→ KnowledgeChunk[]
```

要求：

- `document_id` 全局稳定；
- `chunk_id` Document 内稳定；
- 完整 Chunk Identity：

```text
document_id:chunk_id
```

- 支持现有 Knowledge 全量解析与校验；
- 增加必要单元测试。

### Round 1 验收

确认：

- stable key 不依赖数据库自增 ID；
- STORE Scope 有可信来源；
- Knowledge 可以稳定生成 Document / Chunk；
- 原业务能力无回归。

---

# Round 2：Knowledge Index 与 Retrieval Core

目标：建立真正可查询的 Retrieval 子系统。

## T44 — Knowledge Index Pipeline

实现可重建的 Knowledge Index Pipeline：

```text
KnowledgeChunk
├─ Lexical Index
└─ Vector Embedding / Vector Index
```

优先采用现有 PostgreSQL：

```text
PostgreSQL Full Text Search
+
pgvector
```

同时建立 Embedding Provider 抽象，避免 Retrieval Service 直接依赖具体模型。

Markdown 继续作为 Knowledge Source of Truth，Index 只作为派生数据。

---

## T45 — Hybrid Knowledge Retrieval Service

实现：

```text
KnowledgeRetrievalService
```

支持：

- Metadata Filter；
- Lexical Retrieval；
- Vector Retrieval；
- Hybrid Ranking；
- Top-K Chunk Retrieval；
- Empty / insufficient result；
- Retrieval latency / structured observation。

初期不实现复杂 Learned Reranker。

### Round 2 验收

使用一组固定 Query 验证：

```text
精确关键词
同义表达
错误 Scope 隔离
无结果
```

确保 Retrieval Service 可以脱离 Agent Runtime 独立运行。

---

# Round 3：Knowledge Tool 与 Evidence Runtime

目标：把 Retrieval 正式接入 Agent，并形成 Evidence Contract。

## T46 — Unified Knowledge Tools

重构：

```text
get_related_knowledge
```

新增：

```text
search_knowledge
```

两者统一返回：

```text
KnowledgeEvidence[]
```

区别：

```text
get_related_knowledge
→ deterministic metadata retrieval

search_knowledge
→ natural-language hybrid retrieval
```

不允许 Knowledge Tool 决定业务资格或执行写操作。

---

## T47 — Evidence Attribution & Runtime Integration

实现统一：

```text
evidence_id = document_id:chunk_id
```

支持 Agent 最终结果：

```text
answer
used_evidence_ids
```

Runtime 验证：

```text
used_evidence_ids
⊆
current_turn_retrieved_evidence_ids
```

同时扩展 Trace，记录必要的：

```text
document_ids
chunk_ids
evidence_ids
retrieval_method
latency
```

不保存不必要的完整 Knowledge 正文。

### Round 3 验收

完成代表性端到端场景：

```text
Business Tool
+
Knowledge Retrieval
+
Evidence
+
Agent Answer
```

并验证伪造 / 非当前 Turn Evidence 不会被正常接受。

---

# Round 4：Retrieval & Grounding Evaluation

目标：让新 Retrieval 系统真正可测，而不是只判断“看起来能用”。

## T48 — Retrieval Eval

建立小型 Retrieval Dataset。

支持：

```text
required_document
required_chunk
forbidden_chunk
```

实现基础指标：

```text
Hit@K
Recall@K
MRR
```

至少覆盖：

- 精确故障词；
- 同义故障描述；
- 产品信息；
- 品牌服务渠道；
- STORE 质保知识；
- Scope 隔离；
- Empty Result。

---

## T49 — Evidence / Grounding Eval Integration

扩展现有 Agent Eval：

```text
required_chunks
required_evidence
```

新增或完善：

```text
Retrieval Correctness
Evidence Attribution
Answer Grounding
```

明确区分：

```text
RETRIEVAL_MISS
WRONG_SCOPE
MISSING_REQUIRED_EVIDENCE
INVALID_EVIDENCE_REFERENCE
UNSUPPORTED_CLAIM
```

现有：

```text
Confirmation
Handoff
Authorization
Business State
```

Evaluator 保持不变。

同时将现有：

```text
warranty_submission_proposal
```

升级为明确 Regression Case。

### Round 4 验收

确保可以回答：

```text
没找到正确知识？
还是找到了但 Agent 没用？
还是用了 Evidence 但回答仍不正确？
```

---

# Round 5：真实 Regression 与 Phase 6 收口

目标：形成完整的工程优化故事，而不只是“接入了 RAG”。

## T50 — Baseline / Candidate Regression

使用 Phase 5 Regression 基础设施进行真实比较。

### Baseline

```text
Metadata Lookup
Full Document
No Evidence Attribution
```

### Candidate

```text
Stable Identity
Chunk Retrieval
Hybrid Search
Evidence Attribution
```

比较至少包括：

```text
Task Success
Required Document / Chunk Hit
Evidence Attribution
Grounding Violation

Required / Forbidden Tool
Confirmation / Handoff Safety

Steps
Latency
Token Usage
```

重点记录：

```text
问题
→ 原因
→ 设计修改
→ Candidate
→ 定量结果
```

---

## T51 — Phase 6 Acceptance & Documentation Freeze

完成：

- 全量 pytest；
- PostgreSQL 专项验收；
- Retrieval Eval；
- Real-model Agent Eval；
- Baseline / Candidate Regression；
- Known Limitations；
- Phase 6 Acceptance Report；
- README / Architecture 文档同步。

满足 Exit Criteria 后冻结 Phase 6。

---

# 2. 总体执行顺序

```text
Round 1
T42 → T43
Knowledge Model / Chunk

        ↓

Round 2
T44 → T45
Index / Retrieval

        ↓

Round 3
T46 → T47
Tools / Evidence Runtime

        ↓

Round 4
T48 → T49
Retrieval Eval / Grounding Eval

        ↓

Round 5
T50 → T50.5 → T50.6 → T51
Regression / Acceptance
```

---

# 3. Phase 6 非目标

本任务链不顺带实现：

```text
Multi-Agent
MCP
Long-term Memory
Conversation Summary
复杂 Planner
完整 Marketplace / Seller Domain
真实品牌维修接口
复杂 Rule Engine
生产认证
Trace Viewer
SSE / Streaming 改造
```

如后续需要，另开阶段处理。

---

# 4. Phase 6 最终应形成的能力

完成后系统应形成：

```text
Markdown Knowledge
        ↓
Document / Chunk
        ↓
Lexical + Vector Index
        ↓
Hybrid Retrieval
        ↓
KnowledgeEvidence[]
        ↓
Agent
        ↓
Answer + Evidence Attribution
        ↓
Trace
        ↓
Retrieval / Grounding Eval
        ↓
Baseline / Candidate Regression
```

并能够通过可重复 Eval 证明 Retrieval / Grounding 改造是否真正带来质量改善，而不是仅增加 RAG 技术组件。

## T51冻结收口状态（2026-10-15）

| 任务 | 状态 |
| --- | --- |
| T42 | KnowledgeType/Scope/Stable Key及OrderItem质保事实迁移完成 |
| T43 | 稳定Document/Chunk身份与Heading-aware Chunking完成 |
| T44–T45 | 全量索引重建、FTS/pgvector/Hybrid检索完成 |
| T46–T47 | 双Knowledge Tool与当前Turn Evidence Attribution完成 |
| T48–T49 | 独立Retrieval Eval、结构化Grounding/Evidence Eval完成 |
| T50 | Baseline/Candidate比较完成；NOT_DIRECTLY_COMPARABLE，无因果提升结论 |
| T50.5 | 冻结合成Corpus/50Case完成；R2–R4作为Known Limitations保留 |
| T50.6 | Agent Scope缺失/传播/恢复边界修复完成，R1已关闭 |
| T51 | 完整默认/PG/真实模型与冻结检索验收、文档同步完成；Frozen，PASS WITH KNOWN LIMITATIONS |

本状态不将5个首轮Agent FAIL或11个NEEDS_REVIEW重标为PASS。FAQ调用次数、品牌资料漏取及Tool路径约束留作已归因质量限制；不在冻结任务内新增Planner或修改Ground Truth。冻结针对已验工作树与文件指纹，正式Commit/Tag待审阅整理；没有远程发布，也没有开始Phase7。
