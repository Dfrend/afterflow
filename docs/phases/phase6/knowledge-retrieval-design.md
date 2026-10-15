# Knowledge Retrieval Design

状态：**Frozen — PASS WITH KNOWN LIMITATIONS（2026-10-15）**。[T51最终验收](../../reports/phase6-final-acceptance-2026-10-15.md)为实现、测试与局限的当前冻结依据；本文中的计划/候选方案不代表均已实现。

## 1. 目标

本文定义 Phase 6 的 Knowledge Retrieval 基础结构。

目标不是建设完整电商知识平台，而是让 Afterflow 从当前：

```text
metadata 精确匹配
→ 返回整篇 Markdown
```

演进为：

```text
稳定 Knowledge Identity
→ Document / Chunk
→ Retrieval
→ Evidence
→ Agent Answer
```

同时保留现有确定性 Knowledge 查询能力。

---

## 2. 设计原则

### 2.1 Knowledge 与 Business Rule 分离

Knowledge 用于：

```text
产品说明
使用教程
故障排查
政策解释
服务渠道
FAQ
```

Business Rule 用于：

```text
是否允许退货
是否处于质保期
是否允许再次申请
质保责任主体
是否允许执行写操作
```

Retrieval 不负责最终业务资格判断。

### 2.2 稳定身份不依赖数据库主键

Knowledge 不再长期绑定：

```text
product_id = 2
```

数据库自增 ID 只用于内部业务存储。

Knowledge 使用稳定业务标识。

### 2.3 Retrieval 负责找证据，不负责生成最终回答

```text
Retrieval Service
→ 返回相关 Evidence

Agent
→ 基于 Evidence 生成回答
```

Retrieval 层内部不再调用 LLM 生成完整用户回复。

### 2.4 优先可解释和可评测

Document、Chunk 和 Evidence 都应具有稳定 ID，使 Eval 能够直接判断：

```text
找到了哪篇文档？
找到了哪个 Chunk？
最终回答引用了哪些 Evidence？
```

---

# 3. Knowledge 分类

## 3.1 KnowledgeType

初始类型：

```text
POLICY
PRODUCT_INFO
USER_GUIDE
TROUBLESHOOTING
SERVICE_INFO
FAQ
```

含义：

| Type | 用途 |
| --- | --- |
| `POLICY` | 平台、品牌、店铺等政策解释 |
| `PRODUCT_INFO` | 产品介绍、功能特点、说明性参数 |
| `USER_GUIDE` | 使用、安装、初始化、配对等教程 |
| `TROUBLESHOOTING` | 故障现象与安全排查步骤 |
| `SERVICE_INFO` | 品牌、店铺售后渠道和处理说明 |
| `FAQ` | 高频问答和补充说明 |

具体主题使用可选：

```text
topic
```

例如：

```text
WARRANTY
RETURN
PAIRING
AUDIO
CHARGING
```

不为每个主题继续增加 KnowledgeType。

---

## 3.2 KnowledgeScope

Knowledge Scope 表示知识适用于哪个业务对象：

```text
PLATFORM
CATEGORY
BRAND
STORE
PRODUCT
```

统一使用：

```text
scope
scope_key
```

例如：

```text
PLATFORM / afterflow

CATEGORY / electronics

BRAND / vivo

STORE / demo_gpu_store

PRODUCT / seed_wireless_earbuds
```

Scope 仅用于表达适用范围和 Retrieval Filter，不代表业务规则优先级。

---

# 4. Stable Identity

## 4.1 scope_key

每个可关联 Knowledge 的业务对象使用稳定业务键。

例如：

```text
Product.id = 27
Product.knowledge_key = seed_wireless_earbuds
```

Knowledge 使用：

```text
scope = PRODUCT
scope_key = seed_wireless_earbuds
```

而不是：

```text
product_id = 27
```

STORE 的代表性 Scope Key 来自已验证的 Order / OrderItem 业务数据：`OrderItem.store_key` 是稳定业务键，可用于 `scope = STORE`、`scope_key = <store_key>`。LLM 不得自行构造可信 Store Identity。Phase 6 不新增 Store 表、店铺账号或店铺权限。

Stable Key 应满足：

- 不依赖数据库自增 ID；
- 不随 Seed 顺序变化；
- 不使用容易变化的用户展示名称作为唯一标识；
- 可以长期被 Knowledge、Fixture 和 Eval 引用。

---

## 4.2 Document Identity

每篇 Knowledge Document 有全局唯一：

```text
document_id
```

例如：

```text
seed_earbuds_troubleshooting
seed_earbuds_user_guide
vivo_service_channels
afterflow_return_policy
```

`document_id` 表示具体文档。

`scope_key` 表示文档属于哪个业务对象。

两者不能混用。

---

# 5. Knowledge Document

逻辑模型：

```text
KnowledgeDocument

document_id
title
knowledge_type
topic?
scope
scope_key
version
source_path
content
```

Markdown Front Matter 示例：

```yaml
---
id: seed_earbuds_troubleshooting
title: Seed Wireless Earbuds 故障排查

knowledge_type: TROUBLESHOOTING
topic: AUDIO

scope: PRODUCT
scope_key: seed_wireless_earbuds

version: "1.0"
---
```

正文继续使用 Markdown。

Phase 6 不要求将 Knowledge 文档整体迁移到数据库。

Markdown 仍然是 Knowledge Source of Truth。

---

# 6. Knowledge Chunk

Phase 6 引入：

```text
KnowledgeDocument
→ KnowledgeChunk
```

Retrieval 的基本结果单位从整篇 Document 演进为 Chunk。

逻辑模型：

```text
KnowledgeChunk

chunk_id
document_id

heading
content

knowledge_type
topic
scope
scope_key

source_path
```

其中部分 metadata 可以从 Document 继承。

---

## 6.1 Chunking Strategy

当前优先采用：

```text
Heading-aware Chunking
```

即 Markdown 标题自然构成知识边界。

例如：

```markdown
# Seed Wireless Earbuds 故障排查

## 左耳无声
...

## 无法充电
...

## 频繁断连
...
```

生成：

```text
left_ear_no_sound
charging_failure
frequent_disconnect
```

完整稳定身份可表达为：

```text
seed_earbuds_troubleshooting:left_ear_no_sound
```

对于特别长的 Heading Section，后续可以在 Section 内再次切分。

Phase 6 V1 不以固定 Token Sliding Window 作为主要切分策略。

---

## 6.2 Chunk Stable ID

Chunk ID 在所属 Document 内唯一，并应尽可能稳定。

修改正文不应改变 ID。

仅修改标题展示文本也不应轻易改变 Eval Ground Truth。

因此关键 Chunk 应使用稳定 slug / 显式标识，而不是完全依赖运行时自动编号：

```text
chunk_1
chunk_2
```

具体 Markdown 表达方式由实现阶段确定，但对外必须形成稳定：

```text
document_id
chunk_id
```

组合。

全局稳定 Evidence Identity 定义为 `evidence_id = document_id:chunk_id`；`document_id` 全局唯一，`chunk_id` 在 Document 内唯一。

---

# 7. Structured Product Data 与 Knowledge

商品本身信息分为两类。

### Structured Product Data

Product 适合保存：

```text
brand
model
category
knowledge_key
```

代表性 STORE 质保场景使用已验证 Order / OrderItem 的购买事实：

```text
OrderItem.store_key
OrderItem.warranty_provider
OrderItem.warranty_months
```

`store_key` 是稳定业务键，可作为 STORE Knowledge Scope 的 `scope_key`。LLM 不得自行构造该可信标识。Phase 6 不新增 Store 表、店铺账号、店铺权限或完整 Marketplace 模型。质保责任和期限优先是 OrderItem 级购买事实，以表达同一 Product 不同销售来源的差异。

`warranty_months`、`warranty_provider`、`warranty_period_status`、`application_eligibility` 是结构化 Business Data / Service Fact 的权威字段。期限、责任主体、期限状态和申请资格不得由 Knowledge 推理或覆盖；Knowledge 可以包含相同文字作为说明。

这些信息通过业务 Tool / Service 获取。

### Knowledge

适合：

```text
商品详细介绍
功能说明
使用场景
使用教程
复杂说明参数
长尾参数解释
Troubleshooting
服务说明
```

因此：

> 商品详细介绍属于 `PRODUCT_INFO`。

商品详细参数是否进入 Knowledge 取决于其用途：

```text
业务计算 / 高频结构化查询
→ Structured Data

长尾说明 / 文档型参数
→ PRODUCT_INFO
```

同一事实可以在人类可读文档中出现，但业务判断不能依赖 Markdown 副本。

---

# 8. Retrieval Layer

新增独立：

```text
KnowledgeRetrievalService
```

逻辑职责：

```text
接收 Query
↓
确定 Filter
↓
召回候选 Chunk
↓
排序
↓
返回 Top-K Evidence
```

Agent Runtime 不直接处理向量索引或全文检索逻辑。

---

## 8.1 Retrieval Request

逻辑请求可包含：

```text
query

scope filters
knowledge_type?
topic?

top_k
```

例如：

```text
query = "左耳没声音"

scopes:
PRODUCT / seed_wireless_earbuds
BRAND / seed
CATEGORY / electronics
STORE / <verified OrderItem.store_key>

knowledge_type = TROUBLESHOOTING
```

具体 Tool 参数不要求直接暴露全部底层 Retrieval 字段。

---

# 9. Retrieval Strategy

Phase 6 架构按 Hybrid Retrieval 设计。

逻辑组成：

```text
Metadata Filter
+
Lexical Retrieval
+
Vector Retrieval
+
Ranking
```

---

## 9.1 Metadata Filter

利用：

```text
scope
scope_key
knowledge_type
topic
```

缩小候选集合。

Metadata 不是最终相关性判断，但可以防止：

```text
其他商品
其他品牌
无关知识类型
```

进入主要候选范围。

---

## 9.2 Lexical Retrieval

用于处理：

```text
产品型号
精确故障词
专业名词
SN
蓝牙
充电
左耳无声
```

等关键词相关问题。

实现可优先复用 PostgreSQL Full Text Search 或轻量本地实现。

---

## 9.3 Vector Retrieval

用于处理用户自然语言表达和文档词汇不完全一致的场景。

例如：

```text
“左边耳机突然没声音”
```

可以召回：

```text
“单侧耳机无声”
```

相关 Chunk。

Vector 层作为 Retrieval Service 内部实现，不直接暴露给 Agent。

---

## 9.4 Hybrid Ranking

最终结果综合：

```text
Metadata
Lexical Score
Vector Score
```

得到 Top-K Chunk。

Phase 6 V1 不要求引入复杂 Learned Reranker。

具体排序公式在实现阶段确定，并通过 Retrieval Eval 验证。

---

# 10. Knowledge Tools

Phase 6 保留两类 Tool。

## 10.1 get_related_knowledge

继续用于确定性 Knowledge 获取，采用 deterministic metadata lookup。

适合：

```text
获取该商品的相关知识
获取该品牌服务说明
获取明确类型的相关文档
```

根据 metadata 过滤并返回匹配的 `KnowledgeEvidence[]`。

---

## 10.2 search_knowledge

自然语言检索 Tool，采用 natural-language retrieval。

适合：

```text
故障描述
模糊使用问题
自然语言政策问题
产品说明查询
```

根据自然语言 Query 检索并返回 `KnowledgeEvidence[]`。逻辑输入至少包含：

```text
query
```

T50.6实际契约为 `search_scope=CONTEXT|PLATFORM|STORE`：默认CONTEXT必须已有成功Business结果建立的可信PRODUCT；PLATFORM只查固定平台，STORE必须有本人订单的可信店铺。缺少所需身份返回KNOWLEDGE_SCOPE_REQUIRED；Core拒绝空过滤器。业务对象范围只能由成功Product/Order结果确定，Knowledge Evidence不建立身份。STORE Scope 的可信 `scope_key` 必须来自已验证 Order / OrderItem 的 `OrderItem.store_key`；Tool 不允许 LLM 自行伪造可信的品牌、店铺或 Product Identity 作为最终权限依据。

---

# 11. Evidence Contract

`get_related_knowledge` 与 `search_knowledge` 最终都返回统一的 `KnowledgeEvidence[]`。两者区别仅在 Retrieval 方式：前者是 deterministic metadata lookup，后者是 natural-language retrieval。

逻辑结构：

```text
KnowledgeEvidence

evidence_id
document_id
chunk_id

title
heading
content

knowledge_type
scope
scope_key

retrieval_score?
source_path
```

Identity 约束：

```text
document_id  全局唯一
chunk_id     在 Document 内唯一
evidence_id = document_id:chunk_id
```

例如：

```text
seed_earbuds_troubleshooting:left_ear_no_sound
```

---

# 12. Agent Answer 与 Evidence

Phase 6 目标是让最终回答能够声明：

```text
answer
+
used_evidence_ids
```

Runtime 必须验证：

```text
used_evidence_ids ⊆ current_turn_retrieved_evidence_ids
```

`current_turn_retrieved_evidence_ids` 是当前 Agent Turn 实际检索获得的所有 `KnowledgeEvidence.evidence_id`。

Agent 不能引用：

```text
未检索到的 Chunk
不存在的 Document
其他 Turn 的 Evidence
```

最终用户界面是否展示 Citation，不属于 Retrieval 核心要求。

Evidence Attribution 首先服务于：

```text
Trace
Eval
Debugging
Grounding
```

---

# 13. Trace

Phase 6 Trace 不需要保存完整 Knowledge 正文。

至少记录结构化事实：

```text
query fingerprint / safe projection

document_ids
chunk_ids
evidence_ids

scope
knowledge_type

retrieval count
latency
```

是否记录 score 根据 Evaluator 需求决定。

继续遵守 Phase 5 的隐私与最小采集原则。

---

# 14. Knowledge Index

Markdown 仍为 Source of Truth。

Index 属于派生数据：

```text
Markdown
↓
Parse
↓
KnowledgeDocument
↓
Chunk
↓
Lexical / Vector Index
```

Index 可以重建。

不得把 Vector Index 当作唯一 Knowledge Source。

文档更新后应能够重新：

```text
parse
chunk
index
```

Phase 6 V1 不需要复杂在线增量知识发布系统。

---

# 15. 初始知识集

Phase 6 只维护小型代表性 Dataset。

至少能够覆盖：

```text
PLATFORM Policy

CATEGORY Policy

BRAND Service Info

STORE Warranty / Service Info

PRODUCT
├─ Product Info
├─ User Guide
└─ Troubleshooting
```

知识数量只需要足够验证：

```text
Scope
Retrieval
Chunk
Evidence
Grounding
```

不追求现实平台完整覆盖。

---

# 16. Error / Empty Result

Retrieval 未找到足够 Evidence 时：

```text
search_knowledge
→ empty / insufficient result
```

Agent 应：

```text
说明知识范围不足
必要时补问
必要时 request_handoff
```

不能因为 Retrieval 无结果而自行补充确定性知识。

Retrieval 技术失败仍按 READ_ONLY Tool 的现有有限重试机制处理。

---

# 17. Non-goals

本阶段不实现：

```text
通用知识图谱
复杂 Rule Engine
完整商品参数中心
大规模文档管理平台
在线实时爬取
网页搜索
复杂 Reranker
Multi-Agent Retrieval
MCP Knowledge Server
长期 Conversation Memory
```

---

# 18. 与 Evaluation 的边界

本文负责定义：

```text
Knowledge
Document
Chunk
Retrieval
Evidence
```

不详细定义：

```text
Hit@K
Recall@K
MRR
Grounding PASS / FAIL
LLM Judge
Regression Threshold
```

这些内容由：

```text
grounding-evaluation-design.md
```

负责。

---

# 19. Phase 6 Retrieval 完成标准

Knowledge Retrieval 层至少满足：

1. Product Knowledge 不再依赖数据库自增 `product_id`；
2. Document 有稳定 ID；
3. Chunk 有稳定 ID；
4. Markdown 可以稳定解析为 Document / Chunk；
5. `get_related_knowledge` 可以继续工作；
6. 新增自然语言 `search_knowledge` 能力；
7. Retrieval 支持 metadata filter；
8. Retrieval 架构支持 lexical + vector hybrid；
9. 返回结果形成结构化 Evidence；
10. Agent Answer 能关联当前 Turn 实际获得的 Evidence；
11. Trace 能记录 Document / Chunk / Evidence 结构化事实；
12. Retrieval 失败不会绕过现有 Business Rule、Confirmation 或 Handoff 边界。

## T51冻结实现与局限

正式Knowledge为10 Documents/14 Chunks；独立合成Corpus为30/160。heading-aware H2分段、不切开H3；客户端不自动拆分超长段。Lexical为PostgreSQL FTS simple词项OR，Vector为pgvector cosine，Hybrid权重0.5/0.5、阈值0.28。真实Embedding验收使用LM Studio Qwen3-Embedding-0.6B/1024d；默认Deterministic仅供测试。Repository只访问派生索引，权限和业务资格仍由Service完成。

R2困难负样本误召回、R3相似型号/故障候选污染、R4长段词频偏置与重复intro干扰均未解决。没有Reranker、Query Rewrite、多查询、LLM Judge或独立向量数据库。完整冻结指标与失败归因以T51报告及机器产物为准。
