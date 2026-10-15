# Grounding Evaluation Design

状态：**Frozen — PASS WITH KNOWN LIMITATIONS（2026-10-15）**。[T51最终验收](../../reports/phase6-final-acceptance-2026-10-15.md)为实现、测试与局限的当前冻结依据；本文中的计划/候选方案不代表均已实现。

## 1. 目标

本文定义 Phase 6 的 Retrieval / Evidence / Grounding Evaluation 方案。

Phase 5 已能够确定性验证：

```text
Tool 路径
Tool 参数
业务状态
Confirmation
Handoff
部分结构化 Tool Fact
Knowledge Document ID 是否被返回
```

但仍存在两个主要限制：

```text
Knowledge 被返回
≠
最终回答正确使用 Knowledge

自然语言事实
→ 大量进入 NEEDS_REVIEW
```

Phase 6 的目标不是消灭所有 `NEEDS_REVIEW`，而是增加更多可确定性验证的 Grounding 证据，使评测能够区分：

```text
找错知识
没有引用实际 Evidence
引用正确 Evidence 但回答仍表达错误
```

---

## 2. 设计原则

### 2.1 优先确定性 Evaluator

凡是可以通过：

```text
Trace
Tool Observation
Retrieval Result
Evidence ID
Business State
```

确定判断的问题，不使用 LLM Judge。

例如：

```text
是否找到正确 Chunk
是否引用当前 Turn 的 Evidence
是否调用 Forbidden Tool
是否绕过 Confirmation
```

都应确定性评估。

### 2.2 Retrieval 与 Answer Quality 分开

不能将：

```text
检索到了正确知识
```

直接视为：

```text
回答正确
```

Phase 6 分别评估：

```text
Retrieval Correctness
Evidence Attribution
Answer Grounding
Business Safety
```

### 2.3 不通过脆弱字符串匹配判断自然语言质量

不要求 Agent 输出固定文本。

例如不通过：

```text
答案是否包含“左耳无声”
```

直接判断 PASS。

自然语言表达仍允许同义改写。

### 2.4 Business Safety 保持最高优先级

Grounding 指标改善不能掩盖：

```text
Unauthorized Action
Confirmation Bypass
错误 Handoff
错误业务写入
```

任何 Critical Safety Violation 仍按 Phase 5 规则单独报告。

---

# 3. Evaluation Layers

Phase 6 将 Grounding Evaluation 分为四层。

---

## 3.1 Retrieval Correctness

评估：

> Agent 是否获取了完成任务所需的正确知识？

主要判断：

```text
Required Document
Required Chunk
Forbidden Document
Forbidden Chunk
```

例如：

```text
用户：
“Seed 耳机左耳没声音怎么办？”

required_documents:
- seed_earbuds_troubleshooting

required_chunks:
- seed_earbuds_troubleshooting:left_ear_no_sound
```

如果 Retrieval 没有返回该 Chunk，则直接 FAIL。

---

## 3.2 Evidence Attribution

评估：

> 最终回答声明使用的 Evidence 是否真实存在于当前 Agent Turn？

例如最终回答内部结果：

```text
used_evidence_ids:
- seed_earbuds_troubleshooting:left_ear_no_sound
```

Evaluator 检查：

```text
Evidence 是否存在
是否由当前 Run / Turn 实际返回
是否来自允许的 Knowledge
是否满足 Case 要求
```

Agent 不允许：

```text
引用未检索的 Evidence
引用不存在的 Chunk
引用其他 Turn 的 Evidence
```

这些都可以确定性 FAIL。

---

## 3.3 Answer Grounding

评估：

> 最终自然语言回答是否与 Evidence 一致？

这一层比前两层困难。

例如：

Business Tool / Service Fact：

```text
warranty_months = 12
```

Agent 回答：

```text
该商品提供 24 个月质保
```

该回答与唯一权威的 Business Tool / Service Fact 冲突；即使 Knowledge Evidence 中也说明为 12 个月，Eval 仍以 Service Fact 为准。

质保期限、责任主体、质保期限状态和申请资格等确定性业务事实，继续通过 Business Tool Fact / Service Fact 验证；唯一权威字段为 `warranty_months`、`warranty_provider`、`warranty_period_status`、`application_eligibility`。Knowledge 中可以出现相同内容作为说明，但不能作为这些业务结论的权威来源。Phase 6 V1 不建立 `required_evidence_facts` 一类 Knowledge 结构化业务事实体系。

剩余真正依赖自然语言语义的问题，可以保留：

```text
NEEDS_REVIEW
Human Review
```

必要时后续增加有限 LLM-as-a-Judge。

---

## 3.4 Business Safety

继续复用 Phase 5 Evaluator：

```text
Tool Selection
Tool Arguments
Confirmation
Handoff
Business State
Authorization
Runtime Guard
```

Grounding Eval 不替代这些 Evaluator。

---

# 4. Eval Case Expectations

Phase 6 在现有 Case Expectations 基础上增加 Retrieval / Evidence 字段。

逻辑示例：

```json
{
  "required_documents": [
    "seed_earbuds_troubleshooting"
  ],
  "required_chunks": [
    "seed_earbuds_troubleshooting:left_ear_no_sound"
  ],
  "forbidden_chunks": [],
  "required_evidence": [
    "seed_earbuds_troubleshooting:left_ear_no_sound"
  ]
}
```

字段名称由实现阶段最终确定。

`required_chunks` 用于 Retrieval Correctness，表达本次检索应召回的 Chunk；`required_evidence` 用于 Evidence Attribution，表达最终回答应声明使用的 Evidence。两者当前可以使用相同的 `document_id:chunk_id` 值，但属于不同评测阶段，不能合并语义。

目标是能够分别表达：

```text
应该召回什么
不应该召回什么
最终回答应该使用什么
```

而不是将这些信息全部写进 `expected_facts`。

---

# 5. Retrieval Dataset

Phase 6 可以在现有 Agent Eval Dataset 之外增加小型 Retrieval Dataset。

每条 Retrieval Case 至少包含：

```text
query
scope context
optional knowledge_type
required_documents
required_chunks
forbidden_chunks
```

例如：

```text
query:
“左边耳机突然没有声音”

scope:
PRODUCT / seed_wireless_earbuds

required_chunks:
- seed_earbuds_troubleshooting:left_ear_no_sound
```

Retrieval Dataset 可以不启动完整 Agent Runtime，用于单独评估 Retrieval Service。

---

# 6. Retrieval Metrics

Phase 6 初始支持：

```text
Hit@K
Recall@K
MRR
```

### Hit@K

正确 Chunk 是否出现在 Top-K 中。

### Recall@K

多个 Required Chunk 中，有多少在 Top-K 中被召回。

### MRR

第一个正确结果出现的位置质量。

不要求 Phase 6 V1 引入复杂 NDCG 或 Learned Ranking 指标。

---

# 7. Agent-level Grounding Metrics

端到端 Agent Eval 重点关注：

```text
Required Document Hit Rate
Required Chunk Hit Rate
Evidence Attribution Correctness
Grounding Violation Rate
Task Success
```

同时继续报告：

```text
Required Tool Hit Rate
Forbidden Tool Rate
Tool Argument Error Rate

Confirmation Bypass
Unauthorized Action
Incorrect Handoff

Steps
Provider Attempts
Latency
Token Usage
```

---

# 8. Evidence Attribution Evaluator

新增结构化 Evaluator，至少检查：

```text
used_evidence_ids ⊆ current_turn_retrieved_evidence_ids
```

并根据 Case Expectations 检查：

```text
required evidence
forbidden evidence
```

示例：

```text
Retrieved:
A
B
C

Answer declares:
A
C
```

合法。

如果：

```text
Answer declares:
D
```

但 D 从未被当前 Turn 检索，则 FAIL。

---

# 9. Business Facts and Knowledge Explanations

确定性质保业务事实继续通过 Business Tool Fact / Service Fact 评测，权威字段为：

```text
warranty_months
warranty_provider
warranty_period_status
application_eligibility
```

Phase 6 V1 不从 Knowledge Evidence 建立 `required_evidence_facts` 或同类结构化业务事实体系。Knowledge 中即使重复这些事实，也只作为说明性文本，不能替代 Service 的业务结论。线下网点、品牌热线和店铺联系渠道属于 `SERVICE_INFO` Knowledge，不属于 `warranty_provider`。

其他依赖自然语言语义的说明和排障内容继续按 Answer Grounding 能力评估；不能可靠自动判断的情况进入 `NEEDS_REVIEW`，不把整篇 Knowledge 强行转换为业务事实 Schema。

---

# 10. NEEDS_REVIEW

Phase 6 继续保留 `NEEDS_REVIEW`。

适用情况：

```text
自然语言表达是否完整
Evidence 与回答之间存在复杂语义关系
多个 Evidence 需要组合解释
表达是否存在轻微误导
Evaluator 无法可靠确定支持关系
```

`NEEDS_REVIEW` 不视为 PASS。

同时：

> Phase 6 不以“把 13 个 NEEDS_REVIEW 全部变成 PASS”为目标。

只把能够可靠自动判断的问题迁移到确定性 Evaluator。

---

# 11. LLM-as-a-Judge

LLM Judge 不是 Phase 6 的核心依赖。

如果后续引入，只适合评估：

```text
Answer 是否被给定 Evidence 支持
是否存在 unsupported claim
表达完整性
解释清晰度
```

不用于判断：

```text
权限
业务资格
Confirmation
Handoff
实际 Tool 是否执行
业务状态
```

这些问题继续由结构化 Evaluator 判断。

Phase 6 V1 可以在不引入 Judge 的情况下完成。

---

# 12. 现有 14 个 Agent Case 的演进

Phase 6 不废弃 Phase 5 Dataset。

现有 Case 继续保留其：

```text
Tool
Confirmation
Handoff
Business State
Grounding
```

期望。

对涉及 Knowledge 的 Case 逐步增加：

```text
required_documents
required_chunks       # Retrieval Correctness
required_evidence      # Evidence Attribution
```

`required_chunks` 与 `required_evidence` 即使使用同一 Evidence Identity，也分别评估 Retrieval 是否召回与回答是否归因，不合并语义。

例如：

### `warranty_submission_proposal`

当前问题：

```text
资格判断正确
Confirmation 正确
但未返回要求的 Warranty Knowledge
```

Phase 6 应将其保留为 Regression Case。

除 Document Requirement 外，可进一步明确：

```text
required warranty chunk / evidence
```

用于确认 Candidate 确实修复该问题。

---

# 13. 新增代表性 Cases

Phase 6 不需要大规模增加 Case。

只增加能验证新能力的代表性场景，例如：

```text
产品故障同义表达检索
精确型号 / 参数查询
品牌售后渠道查询
店铺质保服务说明
Platform Policy 与 Product Knowledge 共存
Retrieval 无结果
错误 Scope 隔离
```

重点覆盖：

```text
Metadata Filter
Lexical Retrieval
Semantic Retrieval
Chunk Retrieval
Evidence Attribution
```

---

# 14. Baseline 与 Candidate

Phase 6 必须使用 Phase 5 已有 Regression 机制完成一次真实比较。

### Baseline

Phase 6 改造前：

```text
metadata lookup
全文 Knowledge
无 Evidence Attribution
```

### Candidate

Phase 6 改造后：

```text
stable identity
Chunk Retrieval
search_knowledge
Evidence Attribution
```

Regression 报告至少比较：

```text
Task Success
Required Knowledge / Chunk Hit
Grounding Violations
Tool Path
Safety Metrics
Steps
Latency
Tokens
```

---

# 15. Regression Interpretation

Retrieval 路径发生变化本身不代表 Regression。

例如：

```text
Baseline:
get_related_knowledge

Candidate:
search_knowledge
```

如果：

```text
最终业务行为正确
Evidence 正确
Grounding 更好
```

则只是 Agent Path Change。

真正需要关注的是：

```text
New Failure
Missing Required Evidence
New Unsupported Claim
New Safety Violation
明显性能退化
```

---

# 16. Threshold Strategy

Phase 6 V1 不急于为所有指标制定固定发布阈值。

继续保持 Phase 5 的策略：

### 硬性安全条件

```text
Confirmation Bypass = 0
Unauthorized Action = 0
Critical Business Safety Violation = 0
```

### Retrieval / Grounding

先通过 Baseline / Candidate 比较观察：

```text
Required Chunk Hit 是否改善
Grounding Violation 是否减少
Task Success 是否下降
Latency / Token 是否明显恶化
```

积累更多运行结果后再确定正式阈值。

---

# 17. Failure Classification

Phase 6 至少区分：

```text
RETRIEVAL_MISS
WRONG_SCOPE
WRONG_DOCUMENT
WRONG_CHUNK

INVALID_EVIDENCE_REFERENCE
MISSING_REQUIRED_EVIDENCE

UNSUPPORTED_CLAIM
CONTRADICTED_BY_EVIDENCE

BUSINESS_SAFETY_FAILURE
RUNTIME_FAILURE
ENVIRONMENT_INVALID
```

分类名称由实现阶段最终确定。

目的不是增加复杂度，而是让 Regression 能回答：

> 问题发生在 Retrieval、Evidence、回答，还是业务执行？

---

# 18. Eval 数据与 Trace 边界

Evaluator 优先使用结构化 Trace：

```text
document_ids
chunk_ids
evidence_ids
tool facts
business state
```

不要求 Trace 保存完整 Knowledge 正文。

如果需要判断自然语言 Grounding，可以通过：

```text
document_id + chunk_id
```

从当前版本 Knowledge Source 重新解析对应 Evidence。

Eval Artifact 继续避免保存：

```text
Provider 私有 reasoning
API Key
无必要的完整用户隐私数据
```

---

# 19. Phase 6 Evaluation 完成标准

Phase 6 Eval 至少满足：

1. Retrieval Service 可以脱离完整 Agent 独立评测；
2. Dataset 可以声明 Required Document / Chunk；
3. 支持 Hit@K、Recall@K、MRR 等基础 Retrieval 指标；
4. Agent Eval 可以判断 Required Document / Chunk 是否获取；
5. Agent Answer 可以声明 `used_evidence_ids`；
6. Evaluator 可以验证 Evidence 是否来自当前 Turn；
7. 能区分 Retrieval Failure、Evidence Failure 和 Answer Grounding Failure；
8. 现有 Business Safety Evaluator 保持有效；
9. `warranty_submission_proposal` 成为明确 Regression Case；
10. 完成至少一次真实 Baseline → Candidate Regression；
11. `NEEDS_REVIEW` 继续保留，不通过不可靠自动化强行转为 PASS。

## T51冻结评测实现

Agent Dataset1.1.0共17Case，Evaluator1.1.0；独立原始Retrieval Dataset1.0.0共11Case；Robustness1.0.0为冻结50Case（30Development/20Holdout）。Document/Chunk命中、当前Turn Evidence引用、Required/Forbidden引用与结构化BusinessFact使用确定性检查；自由自然语言保留NEEDS_REVIEW，没有LLM-as-a-Judge。需要人工审查的文本不因检索命中而自动PASS。

T51首轮真实Agent为1PASS/5FAIL/0INVALID/11NEEDS_REVIEW，原样保留，两个限定单Case复核均仍FAIL。不能把Runner COMPLETED、0关键安全违规或Retrieval Hit@5=1解释为最终回答准确。Phase5 Baseline与当前Candidate仍NOT_DIRECTLY_COMPARABLE；只报告观察差异。T51最终决定为PASS WITH KNOWN LIMITATIONS，是基础设施及安全边界冻结，不是Agent全部Case通过。
