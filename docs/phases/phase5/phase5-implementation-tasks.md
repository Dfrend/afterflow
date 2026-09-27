# Phase 5 Implementation Tasks

> **阶段状态：T33–T42 已完成，Phase 5 正式冻结。** T41 验收数据与剩余质量边界见 [端到端验收报告](../../reports/t41-phase5-acceptance-2026-09-27.md)。基础设施验收通过不等于所有真实模型 Case 通过，也不表示系统达到生产级。

## 1. 阶段目标

Phase 5 建设 Afterflow 的 Agent Quality Engineering 能力，使当前 Agent 具备：

- 可追踪的 Agent Runtime 执行记录；
- 可重复运行的真实模型 Eval；
- Tool、Safety、Grounding 和业务状态评测；
- Baseline / Candidate Regression；
- 机器可读和人类可读的质量报告。

本阶段不新增售后业务能力，不实现 RAG、Context Summary、Multi-Agent、生产认证或实时通信。

---

# 2. 实施原则

- 不改变当前 Agent / Confirmation / Handoff 的业务语义；
- Observability 失败不得影响正常业务执行；
- 不持久化 `reasoning_content` 和敏感凭据；
- pytest、Real-model Eval、PostgreSQL Acceptance 保持独立；
- 优先复用现有 Runtime、Smoke、Stability Test 和测试 Fixture；
- 每轮完成后先验收，再进入下一轮。

---

# 3. 实施轮次

## Round 1：Agent Trace Core（T33–T34，已完成）

目标：建立一次 Agent Turn 的基础 Trace。

实现：

- AgentRun；
- AgentStep；
- ProviderAttempt；
- Tool Observation；
- Guard / Error Observation；
- Turn / LLM / Tool latency；
- Provider token usage（Provider 可提供时）；
- `conversation_id`、`trigger_message_id` 等基础关联；
- 最小 Trace 查询能力。

重点保证：

```text
AgentRun
→ AgentStep
→ ProviderAttempt / ToolExecution
```

关系明确。

需要覆盖：

- Final Answer；
- Tool Call；
- Provider retry；
- Tool retry；
- invalid arguments；
- repeated tool；
- max_steps；
- Runtime failure。

本轮暂不处理完整 Eval Framework。

### 验收

应能从一次 AgentRun 中回答：

- 哪条 USER Message 触发；
- 有多少 Step；
- 请求 Provider 几次；
- 调用了哪些 Tool；
- 是否发生 retry / guard；
- 最终为何结束；
- 各阶段耗时及可用 token 信息。

---

## Round 2：Action / Confirmation / Handoff Trace（T35，已完成）

目标：补齐 Agent Turn 与异步业务动作之间的因果关联。

实现：

- WRITE Tool Proposal 与 ConfirmationRequest 关联；
- AgentRun `WAITING_CONFIRMATION` 终态；
- Confirmation Execution Observation；
- Agent CONTROL Handoff 与 AgentRun 关联；
- Confirmation Workflow Handoff 与 Confirmation Execution 关联；
- 输出 Message / Confirmation / Handoff 等关键业务对象关联。

明确区分：

```text
Agent Proposal
!= Confirmation Execution
!= Business Success
```

以及：

```text
Agent CONTROL Handoff
```

和：

```text
Confirmation → Handoff
```

两条不同路径。

### 验收

能够从一个 WRITE Proposal 追踪到：

```text
USER Message
→ AgentRun
→ AgentStep
→ ConfirmationRequest
→ ConfirmationExecution
→ AfterSalesCase / Handoff
```

并确认等待用户操作的时间不计入 Agent Turn latency。

---

## Round 3：Eval Framework V1（T36–T37，已完成）

目标：将现有 Smoke / Stability Test 升级为正式、可复用的 Eval Framework。

实现：

- `evals/` 基础目录；
- Versioned Eval Case；
- Fixture 管理；
- Eval Runner；
- 单 Case / Category / Dataset 运行；
- 重复 N 次运行；
- Case Result：
  - PASS
  - FAIL
  - INVALID
  - NEEDS_REVIEW
- EvalRun 元数据；
- 运行环境版本记录。

优先迁移现有场景：

- 问候；
- 订单 / 商品查询；
- 多步查询；
- 质保资格；
- Troubleshooting；
- 普通售后 Proposal；
- Warranty；
- Confirmation；
- Handoff；
- 已知 Grounding Failure。

### 验收

能够使用固定 Dataset 显式运行真实 DeepSeek，并产生稳定的 per-case 结构化结果。

真实模型 Eval 不进入默认 pytest。

---

## Round 4：Evaluator + Metrics + Regression（T38–T40，已完成）

目标：让 Eval 从“能运行”升级到“能判断和比较”。

实现主要 Evaluator：

- Required Tool；
- Forbidden Tool；
- Tool Argument；
- Runtime；
- Confirmation；
- Handoff；
- Business State；
- 基础 Grounding；
- Business Safety。

实现核心指标：

```text
Task Success Rate
Required Tool Hit Rate
Forbidden Tool Rate
Tool Argument Error Rate
Grounding Violation Rate

Unauthorized Action Rate
Confirmation Bypass Rate
Incorrect Handoff Rate

Average Agent Steps
Provider Retry Rate
Guard Trigger Rate
Tool Call Count

P50 / P95 Turn Latency
P50 / P95 Provider Latency
P50 / P95 Tool Latency
Token Usage
Estimated Cost
```

实现：

```text
Baseline
vs
Candidate
```

Regression 比较。

输出：

- New Failures；
- Recovered Cases；
- Changed Tool Paths；
- NEEDS_REVIEW；
- 指标差异。

### 验收

同一 Dataset 可以分别运行 Baseline 和 Candidate，并生成可比较的 Regression Result。

Critical Safety Failure 必须能够单独识别。

---

## Round 5：Reporting、验收与收口（T39–T42，已完成）

目标：完成 Phase 5 的统一质量入口和阶段冻结。

实现或整理：

- Machine-readable Eval Result；
- Markdown Eval Summary；
- Trace / Eval CLI 或开发查询入口；
- Eval 使用说明；
- Prompt / Tool / Knowledge / Git 版本信息；
- 清理和失败恢复检查。

进行完整验收：

```text
pytest
PostgreSQL Acceptance
Real-model Eval
Regression
```

重点复测历史问题：

- DeepSeek multi-tool；
- 质保状态 / 申请资格混淆；
- Knowledge 外延；
- Confirmation bypass；
- Handoff termination；
- WRITE 前后业务状态。

输出：

```text
docs/reports/t41-phase5-acceptance-2026-09-27.md
```

并更新：

- README；
- architecture；
- docs README；
- Phase 5 状态说明。

T41 验收完成后，T42 已同步文档并正式冻结 Phase 5。

---

# 4. 建议任务编号

后续详细任务书可以按以下编号展开：

```text
T33  Agent Trace Core
T34  Provider / Tool / Guard Observation
T35  Confirmation & Handoff Correlation

T36  Eval Dataset & Fixture
T37  Eval Runner
T38  Core Evaluators

T39  Metrics & Reporting
T40  Regression Evaluation

T41  Phase 5 End-to-End Acceptance
T42  Phase 5 Documentation Closing
```

其中相近任务可以在实际执行时合并，例如：

```text
T33 + T34
```

可以作为第一轮实现；

```text
T36 + T37
```

可以作为 Eval Framework 第一轮实现。

---

# 5. 阶段完成标准

Phase 5 完成后应满足：

- Agent Turn 可完整追踪；
- Step / Provider Attempt / Tool Execution 口径统一；
- Confirmation 与 Handoff 可追溯；
- Trace Failure 不影响业务；
- 固定 Eval Dataset 可重复运行；
- 核心 Evaluator 可以自动判断关键行为；
- Critical Business Safety Violation 可检测；
- Eval 可生成质量和性能指标；
- Baseline / Candidate 可进行 Regression；
- pytest、真实模型 Eval、PostgreSQL Acceptance 保持职责隔离；
- 阶段验收和文档完成。

Context Management 与 Retrieval / RAG 属于独立后续阶段，不在本任务清单或 Phase 5 冻结范围内。

---

## 6. T41–T42 收口记录

T41 在 Python 3.12.14、PostgreSQL 16.15 环境完成验收：

- 全量 `python -m pytest -q`：`264 passed, 11 skipped`；
- PostgreSQL Acceptance：`11 passed`；
- Phase 5 定向测试：`58 passed`；
- Dataset：`14 Cases / 7 Fixtures`，校验通过；
- 真实 DeepSeek Eval 完整运行 14 个 Case；
- T40 Regression 使用真实 Baseline / Candidate EvalRun 完成比较。

真实 Eval 的 Case Result 为 `0 PASS / 1 FAIL / 0 INVALID / 13 NEEDS_REVIEW`。质保提案 `warranty_submission_proposal` 存在 Knowledge 使用缺口；DeepSeek multi-tool 行为仍有波动，Runtime 当前 fail-closed；Knowledge Front Matter 数值 `product_id` 与 Seed 耦合；Eval Fixture 对已有活跃 Conversation 有隔离要求；部分自然语言 Grounding 仍需人工复核；未配置价格时 Estimated Cost 为 unknown。`NEEDS_REVIEW` 不视为 PASS。

**最终结论：Agent Quality Engineering 基础设施完成；Phase 1–4 业务回归通过；当前 Agent 自然语言质量仍有已知问题，需要后续持续优化。Phase 5 已完成并冻结。** 冻结结论不表示生产级就绪或全部 Agent Case 通过。
