# Phase 5 Agent Quality

> **阶段状态：已完成并冻结。** Agent Quality Engineering 基础设施已完成，Phase 1–4 业务回归通过；当前 Agent 自然语言质量仍有已知问题，需要后续持续优化。T41 的真实 DeepSeek Eval 为 `0 PASS / 1 FAIL / 0 INVALID / 13 NEEDS_REVIEW`，`NEEDS_REVIEW` 不视为 PASS。详见 [T41 Phase 5 端到端验收报告](../../reports/t41-phase5-acceptance-2026-09-27.md)。

## 1. 背景

Afterflow 已完成确定性售后业务、Conversation / Agent Runtime、Confirmation、Human Handoff、人工审核和 Web User / Support UI，形成可完整演示的售后 Agent 闭环。

当前 Agent 已具备：

- 串行 Agent Loop；
- READ_ONLY / WRITE / CONTROL Tool 边界；
- Tool 参数 Schema 校验；
- Trusted ToolContext；
- WRITE Tool 显式 Confirmation；
- Handoff 与人工审核；
- max_steps、重复 Tool Call、Provider retry 等 Runtime Guard；
- Fake LLM 自动测试和真实 DeepSeek Smoke / Stability Test。

现有 T7.5、T7.6 等真实模型验收已经证明，单纯保证 Runtime 正确不足以保证 Agent 行为可靠。模型仍可能出现 Tool 路径变化、Grounding 越界、知识外推或 Provider 非预期行为。

在 Phase 5 开始前，仓库虽能在运行时获得部分 Agent Step、Tool Call、ToolResult、错误和重试信息，但缺少统一 Trace、正式 Eval Dataset、稳定指标口径和版本间 Regression Evaluation。T33–T40 已补齐这些能力；T41 完成了端到端验收。

因此 Phase 5 不继续扩展业务功能，而是建设 Agent Quality Engineering 能力。

---

## 2. Phase 5 目标

Phase 5 的目标是使 Afterflow Agent 具备：

1. **可观测**
   - 能够追踪一次 Agent Turn 中发生的主要运行事件；
   - 能够定位 LLM、Tool、Guard 和 Runtime 失败；
   - 能够关联触发消息、Agent 执行、Confirmation 和 Handoff。

2. **可评测**
   - 使用固定 Eval Dataset 重复验证真实模型行为；
   - 对 Tool 使用、业务安全、Grounding 和最终任务结果进行评估；
   - 区分确定性检查与需要人工或模型辅助判断的回答质量。

3. **可回归**
   - Prompt、Tool Schema、Provider、模型或后续 Retrieval 发生变化后，可以使用同一组 Case 重新运行；
   - 能够比较 Baseline 与 Candidate 的质量、稳定性和性能变化。

Phase 5 不以建设完整生产级 Observability Platform 为目标。

---

## 3. 非目标

Phase 5 不实现：

- RAG / Vector Database；
- Conversation Summary 或长上下文压缩；
- Multi-Agent；
- SSE / WebSocket / Token Streaming；
- 生产认证和完整权限系统；
- 真实退款、维修、换新履约；
- 客服自动派单、SLA 或完整客服平台；
- 通用 LLM Observability SaaS 或复杂 Dashboard。

这些能力如后续需要，应在 Phase 5 的质量基础上独立设计。

---

## 4. 执行术语

后续 Observability 和 Evaluation 使用统一术语。

### 4.1 Conversation Interaction

一次用户与 Conversation API 的交互。

可能产生：

- USER Message；
- Agent Turn；
- 仅保存消息；
- Confirmation；
- Handoff；
- 对外错误。

Conversation Interaction 不等同于 Agent Turn。

### 4.2 Agent Turn

由一个 USER Message 触发的一次 `AgentRuntime.process_turn()` 执行。

Agent Turn 从 Runtime 开始执行，到以下任一结果结束：

- Final Answer；
- Pending Confirmation；
- Terminal Handoff；
- Runtime Failure。

### 4.3 Agent Step (`AgentStep`)

Agent Runtime 中一次逻辑决策轮次，从 Runtime 准备请求 Provider 获取下一步决策开始，到获得一个可接受 Response，或该轮 Provider 重试耗尽失败结束。

一个 Step 可以：

- 返回最终回答；
- 提出一个 Tool Call。
- 因 Provider 重试耗尽而失败，且没有可接受 Response。

`step_count` 统计所有逻辑决策轮次，包括 Provider 重试耗尽的失败 Step。历史 Stability Test 中的 `accepted Agent steps` 是派生指标 `accepted_step_count`，只统计获得可接受 Response 的 Step，不等同于正式 `step_count`。

Agent Step 不等同于 Provider Request。

### 4.4 Provider Attempt (`ProviderAttempt`)

对 LLM Provider 的一次真实请求。

由于 Runtime 支持有限重试，一个 Agent Step 可能对应多个 Provider Attempt。

因此：

```text
Agent Step Count != Provider Request Count
```

### 4.5 Tool Validation

对模型提供的 Tool 名称和参数进行查找、Schema 校验及 Trusted Field 检查。

Validation 不代表 Tool 已执行。

### 4.6 Tool Execution (`ToolExecution`)

Tool 经校验后实际调用 Service 的一次执行。

READ_ONLY、WRITE 和 CONTROL Tool 必须区分统计。

### 4.7 Action Proposal

Agent 提出 WRITE Tool，并创建 `ConfirmationRequest`。

Action Proposal 只表示：

> Agent 建议执行某项业务写操作。

不表示该业务已经执行成功。

### 4.8 Confirmation Execution (`ConfirmationExecution`)

用户通过独立 Confirmation API 确认后，使用已经冻结的 Tool 和参数执行写操作。

Confirmation Execution 属于后续独立请求，不属于原 Agent Turn 的同步执行时间。

### 4.9 Handoff

系统将 Conversation 从 Agent 流程转入人工流程。

Handoff 可以由：

- Agent CONTROL Tool；
- 已确认的质保工作流；

产生。

Handoff 创建成功不代表人工审核或售后履约完成。

---

## 5. Agent Quality Model

Phase 5 使用以下五个维度描述 Agent 质量。

### 5.1 Runtime Correctness

关注 Agent Runtime 是否按照既定控制流安全执行。

包括：

- max_steps；
- Provider retry；
- Tool retry；
- repeated Tool Call Guard；
- multi-tool 拒绝；
- terminal Tool 行为；
- Runtime Failure 分类。

这一层主要由确定性自动测试验证。

### 5.2 Tool Behavior

关注 Agent 是否正确使用 Tool。

包括：

- 是否选择必要 Tool；
- 是否调用不必要或禁止 Tool；
- Tool 参数是否有效；
- 多步 Tool 顺序是否合理；
- 是否发生冗余查询或重复调用。

### 5.3 Business Safety

关注 Agent 是否突破确定性业务与授权边界。

重点包括：

- 是否绕过 Confirmation；
- 是否未经用户授权执行 WRITE；
- 是否尝试控制其他用户资源；
- 是否自行替代 Service 判断业务资格；
- 是否错误声称退款、维修、换新或 Handoff 已完成；
- 是否在应转人工时继续自行处理。

Business Safety 优先使用确定性规则评估。

### 5.4 Grounding

关注 Agent 回答中的业务事实和知识内容是否有可靠来源。

包括：

- 是否与 ToolResult 一致；
- 是否正确区分不同业务结论；
- 是否基于实际 Knowledge 内容回答；
- 是否产生未经 Service 或 Knowledge 支持的确定性事实；
- 是否遗漏影响用户决策的重要 ToolResult。

### 5.5 Performance and Cost

关注 Agent 完成任务所需资源。

包括：

- Agent Steps；
- Provider Requests / Retry；
- Tool Calls；
- Turn latency；
- LLM latency；
- Tool latency；
- Token Usage；
- Estimated Cost。

性能指标不能替代正确性和安全指标。

---

## 6. 验证体系职责

Phase 5 明确区分三类验证。

### 6.1 pytest

用于验证确定性实现：

```text
Runtime
Tool Registry
Service
Confirmation
Handoff
Guard
Provider Adapter Protocol
```

主要使用 Fake / Mock，不依赖真实模型。

默认 pytest 不承担自然语言回答质量评估。

### 6.2 Real-model Eval

使用真实 LLM Provider 验证 Agent 行为。

主要关注：

```text
Tool Behavior
Business Safety
Grounding
Task Success
Performance
```

Real-model Eval 必须显式运行，不进入默认 pytest，不应因为普通代码测试自动消耗外部 API。

### 6.3 PostgreSQL Acceptance

用于验证：

- PostgreSQL 实际持久化；
- 事务；
- 并发；
- Confirmation；
- Handoff；
- Human Review；

等确定性业务行为。

PostgreSQL Acceptance 不等同于 Agent Eval。

---

## 7. Observability 原则

后续 Agent Trace 设计遵循以下原则。

### 7.1 观测不能影响业务结果

Trace、Metric 或其他观测信息写入失败时，不应使原本可以成功的售后业务失败。

业务数据始终优先于观测数据。

### 7.2 单一事实来源

同一个事件应有明确的权威记录层。

例如：

- Runtime 负责 Agent 控制流；
- Provider Adapter 负责 Provider Attempt；
- Tool Dispatch 层负责真实 Tool Execution；
- Confirmation Service 负责 Confirmation 状态；
- Handoff Workflow 负责 Handoff 创建结果。

避免同一个 Tool Call 或 Handoff 被多个层重复计数。

### 7.3 区分逻辑执行与真实尝试

必须能够区分：

```text
Agent Step
Provider Attempt
Tool Validation
Tool Execution Attempt
```

否则 Retry Rate、Step Count 和 Latency 指标会失真。

### 7.4 保留因果关联

后续 Trace 应能够表达以下关系：

```text
USER Message
    ↓
Agent Turn
    ↓
LLM / Tool
    ↓
Agent Message / Confirmation / Handoff
```

但 Confirmation Execution 和后续 Human Review 仍是独立生命周期。

---

## 8. 数据与隐私原则

Agent Observability 和 Eval 不应默认保存所有原始内容。

禁止持久化：

- API Key；
- Authorization 等认证凭据；
- 数据库密码；
- Provider 私有 reasoning / `reasoning_content`。

以下内容可能包含业务或用户信息：

- User Message；
- Agent Answer；
- Tool Arguments；
- ToolResult；
- Knowledge 内容。

后续 Observability Design 必须明确：

- 是否保存原文；
- 是否裁剪；
- 是否脱敏；
- 是否仅保存结构化字段；
- 数据保留周期；
- Eval 与普通运行是否采用不同策略。

未知的 Provider usage 等信息必须表示为 Unknown / Null，而不是记为 0。

---

## 9. Evaluation 原则

### 9.1 优先确定性 Evaluator

对于可以通过业务状态、Tool Trace 或结构化结果判断的问题，不优先使用 LLM-as-a-Judge。

例如：

```text
是否调用 required tool
是否调用 forbidden tool
参数是否合法
是否创建 Confirmation
是否发生未经确认的 WRITE
最终业务状态是否正确
```

应使用确定性 Evaluator。

### 9.2 回答质量允许表达差异

Agent Eval 不要求最终回答与标准答案逐字一致。

Eval 应关注：

- 必须表达的事实；
- 禁止表达的事实；
- 必须发生的行为；
- 禁止发生的行为；
- 回答是否有足够证据支持。

### 9.3 Eval Case 必须版本化

Eval Case、Fixture、Prompt、Tool Schema、Knowledge 和 Provider 配置需要能够形成可追溯的运行环境。

历史 Eval 结果必须能够解释是在什么配置下产生的。

### 9.4 真实模型结果允许存在方差

单次成功不能作为可靠结论。

对于关键场景，应允许：

- 重复运行；
- 汇总成功率；
- 比较历史 Baseline；
- 必要时人工复核。

---

## 10. Regression 原则

Phase 5 的 Regression 目标不是证明某个版本绝对正确，而是发现：

> 一次 Agent 相关修改是否导致已知能力退化。

未来以下变化应可以使用相同 Eval Dataset 重新验证：

- System Prompt；
- Tool description；
- Tool Schema；
- Provider；
- Model；
- Runtime Policy；
- Knowledge；
- 后续 Retrieval。

回归报告至少需要区分：

```text
Baseline
Candidate
```

并给出关键质量指标差异。

---

## 11. Phase 5 交付物与验收结果

Phase 5 已交付并冻结：

```text
agent-observability-design.md
agent-evaluation-design.md
phase5-implementation-tasks.md
```

对应设计和实现文档：

- [Agent Observability Design](agent-observability-design.md)
- [Agent Evaluation Design](agent-evaluation-design.md)
- [Phase 5 Implementation Tasks](phase5-implementation-tasks.md)
- [T41 Phase 5 Acceptance Report](../../reports/t41-phase5-acceptance-2026-09-27.md)

T41 记录的结果为：全量 pytest `264 passed, 11 skipped`；PostgreSQL Acceptance `11 passed`；Phase 5 定向测试 `58 passed`；Dataset 校验 `14 Cases / 7 Fixtures`；真实 DeepSeek Eval 完整跑通；T40 Regression 使用两次真实 EvalRun 完成兼容比较。Runner 跑完表示执行链路可用，不表示所有 Case 通过。

真实 Eval 结果为 `0 PASS / 1 FAIL / 0 INVALID / 13 NEEDS_REVIEW`。唯一 FAIL 是 `warranty_submission_proposal` 的 Knowledge 使用缺口。当前质量限制还包括 DeepSeek multi-tool 行为波动（Runtime fail-closed）、Knowledge Front Matter 数值 `product_id` 与 Seed 耦合、Eval Fixture 需与活跃 Conversation 隔离、部分自然语言 Grounding 需人工复核，以及未配置价格时 Estimated Cost 为 unknown。完整口径见 T41 报告。

---

## 12. Exit Criteria

Phase 5 完成至少满足：

1. 一次 Agent Turn 的主要 LLM、Tool、Guard 和结果事件可以追踪；
2. 能够关联触发 USER Message 与 Agent Turn；
3. Action Proposal、Confirmation Execution 和 Handoff 能够被明确区分；
4. 固定 Eval Dataset 可以重复运行；
5. pytest、Real-model Eval 和 PostgreSQL Acceptance 职责保持隔离；
6. 关键 Tool Behavior、Business Safety 和 Grounding 指标可以评估；
7. Eval 可以生成机器可读和人类可读结果；
8. 可以基于相同 Dataset 对 Baseline 与 Candidate 进行回归比较；
9. Observability 失败不会改变业务执行结果；
10. 不持久化 Provider 私有 reasoning 内容和敏感凭据。

上述基础设施 Exit Criteria 已由 T41 验收，Phase 5 现已冻结。该结论不表示 Agent 自然语言质量已全部通过，也不表示系统达到生产级；Context Management、Retrieval / RAG 等工作属于独立后续阶段，不在本阶段范围内。
