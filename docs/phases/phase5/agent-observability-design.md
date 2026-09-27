# Agent Observability Design

## 1. 目标

Afterflow Agent Observability 用于回答：

> 一次 Agent Turn 中发生了什么、为什么结束、在哪一步失败，以及它与后续业务动作之间是什么关系。

Observability 主要服务于：

- Agent 问题定位；
- Eval 数据采集；
- Regression 对比；
- Runtime / Provider / Tool 稳定性分析；
- 延迟、Token 和调用成本分析。

Observability 不承担业务决策，也不能改变 Agent 或售后流程的执行结果。

---

## 2. 设计原则

### 2.1 业务优先

Trace 写入、指标采集或观测系统异常不能导致原本可以成功的 Agent 或售后操作失败。

```text
Business Execution > Observability
```

Observability 属于辅助能力。

### 2.2 单一事实来源

同一事件只由最了解该事件的层负责记录。

原则上：

```text
AgentRuntime
→ Agent Turn / Step / Guard

LLM Adapter
→ Provider Attempt

Tool Dispatch
→ Tool Validation / Execution

Confirmation Service
→ Confirmation Proposal / Execution

Handoff Workflow
→ Handoff Result
```

避免同一次调用在多个层重复统计。

### 2.3 区分逻辑 Step 与真实 Attempt

必须明确区分：

```text
Agent Step
Provider Attempt
Tool Execution Attempt
```

例如一次 LLM 请求失败后重试：

```text
Agent Step #2
├─ Provider Attempt #1 FAILED
└─ Provider Attempt #2 SUCCESS
```

此时：

```text
Agent Step Count = 1
Provider Attempt Count = 2
```

`Agent Step` 是一次逻辑决策轮次：从 Runtime 准备请求 Provider 开始，到获得可接受 Response，或 Provider 重试耗尽失败结束。重试耗尽的轮次仍计为一个失败 AgentStep，并使 AgentRun 失败。历史 Stability Test 中的 `accepted Agent steps` 是派生指标 `accepted_step_count`，只统计获得可接受 Response 的 Step，不等同于正式 `step_count`。

例如一个逻辑决策轮次的所有 Provider Attempt 均失败时：

```text
Agent Step #N (FAILED)
├─ Provider Attempt #1 FAILED
└─ Provider Attempt #2 FAILED
→ AgentRun FAILED
```

### 2.4 Trace 不保存私有推理

不得持久化 Provider 的：

```text
reasoning_content
private chain-of-thought
```

只记录执行结果、结构化元数据和允许保存的业务内容。

---

## 3. Observability 对象模型

核心关系：

```text
Conversation
    ↓
USER Message
    ↓
AgentRun
    ├─ AgentStep
    │    ├─ ProviderAttempt
    │    └─ ToolExecution
    │
    └─ Outcome
         ├─ AGENT Message
         ├─ ConfirmationRequest
         └─ Failure

AgentRun
    → Agent CONTROL Tool
    → HandoffTicket

AgentRun
    → ConfirmationRequest
    → ConfirmationExecution
    → HandoffTicket
```

其中：

```text
AgentRun
≈ 一次 Agent Turn 的 Trace 表示
```

一个 USER Message 最多触发一次当前 AgentRun。

Confirmation 后的真实 WRITE 执行和后续人工流程不属于原 AgentRun，但需要能够与原始 AgentRun 关联。

只有 Agent CONTROL Tool 创建的 HandoffTicket 是当前 AgentRun 的 terminal outcome；Confirmation Workflow 创建的 HandoffTicket 属于后续 ConfirmationExecution，但两条路径都应可追溯到相关 AgentRun。

---

# 4. AgentRun

`AgentRun` 表示一次 `AgentRuntime.process_turn()` 生命周期。

至少需要表达：

```text
run_id

conversation_id
trigger_message_id

provider
model

started_at
finished_at
duration_ms

status

step_count
provider_attempt_count
tool_execution_count

final_error_code
```

建议的状态包括：

```text
RUNNING
COMPLETED
WAITING_CONFIRMATION
HANDED_OFF
FAILED
```

其中：

- `COMPLETED`：产生最终 Agent Answer；
- `WAITING_CONFIRMATION`：产生 PENDING Confirmation；
- `HANDED_OFF`：terminal Handoff 成功；
- `FAILED`：Agent Turn 未正常完成。

`AgentRun` 不表示整个 Conversation，也不跨越用户等待 Confirmation 的时间。

---

# 5. AgentStep

一个 `AgentStep` 表示 Agent Runtime 中一次逻辑决策轮次：从 Runtime 准备请求 Provider 获取下一步决策开始，到获得一个可接受 Response，或该轮 Provider 重试耗尽失败结束。

至少记录：

```text
run_id
step_no

result_type

started_at
finished_at
duration_ms

status
```

`result_type` 可以区分：

```text
FINAL_ANSWER
TOOL_CALL
```

若 Provider 重试耗尽且没有可接受 Response，该 Step 不产生 Response `result_type`，但仍以失败状态计入 AgentStep。

如果 Tool Call 随后被参数校验拒绝，它仍然属于一次已完成并获得可接受 Response 的 Agent Step。

Provider 的失败重试本身不新增 AgentStep。重试耗尽时，该轮仍计为一个失败 AgentStep，即使没有可接受 Response；这时 AgentRun 也以失败结束。

---

# 6. ProviderAttempt

`ProviderAttempt` 表示一次真实 LLM API 请求。

由 LLM Adapter 负责采集。

建议记录：

```text
run_id
step_no
attempt_no

provider
requested_model
response_model

started_at
duration_ms

status
error_type

input_tokens
output_tokens
total_tokens

provider_request_id
finish_reason
```

Provider 未返回某个字段时：

```text
null
```

而不是：

```text
0
```

需要明确：

```text
Provider Attempt
!= Agent Step
```

Runtime retry 应产生新的 ProviderAttempt，但继续属于同一个逻辑 Step。

每个 ProviderAttempt 都必须关联其所属 AgentStep，包括该 Step 重试耗尽、没有可接受 Response 的情况。

---

# 7. Tool Observation

Tool 需要区分：

```text
Tool Proposal
Tool Validation
Tool Execution
```

## 7.1 Tool Validation

记录：

```text
tool_name
validation_status
validation_error
```

例如：

```text
UNKNOWN_TOOL
INVALID_ARGUMENTS
TRUSTED_FIELD_REJECTED
VALID
```

Validation 失败不能被统计成真实 Tool Execution。

---

## 7.2 ToolExecution

真实进入 Tool / Service 后记录：

```text
run_id
step_no

tool_name
side_effect

started_at
duration_ms

status

error_code
```

`side_effect`：

```text
READ_ONLY
WRITE
CONTROL
```

对于需要保存参数和结果的场景，应采用后续定义的内容策略，而不是默认保存所有原始数据。

---

## 7.3 Retry

READ_ONLY Tool 技术失败允许有限重试。

因此一个逻辑 Tool Call 可能对应：

```text
Tool Call
├─ Execution Attempt #1 FAILED
└─ Execution Attempt #2 SUCCESS
```

如果实现复杂度需要控制，V1 可以先记录：

```text
attempt_count
final_status
```

而不是立即建立独立的 ToolAttempt 实体。

---

# 8. WRITE Tool 与 Confirmation

WRITE Tool 必须明确区分：

```text
Agent Proposal
User Confirmation
Business Execution
```

Agent Runtime 中：

```text
LLM
→ WRITE Tool Call
→ Validation
→ Confirmation Summary
→ ConfirmationRequest(PENDING)
→ AgentRun = WAITING_CONFIRMATION
```

此阶段：

```text
Tool Executed = false
```

Trace 应能够关联：

```text
AgentRun
→ AgentStep
→ ConfirmationRequest
```

例如通过：

```text
source_agent_run_id
source_step_no
```

或等价关联方式。

具体数据库字段由实现阶段决定。

---

# 9. ConfirmationExecution

用户之后执行：

```text
POST /confirmations/{id}/confirm
```

属于新的业务请求，不属于原 AgentRun。

Observability 应单独记录 Confirmation Execution：

```text
confirmation_id

source_agent_run_id

tool_name

started_at
duration_ms

status

business_result
error_code
```

并区分：

```text
CONFIRMED
EXECUTED
FAILED
CANCELLED
```

等待用户确认的时间不得计入 Agent Turn latency。

---

# 10. Handoff

Handoff 可能来源于两种路径。

### Agent CONTROL Tool

```text
AgentRun
→ request_handoff
→ HandoffWorkflow
→ HandoffTicket
```

这种情况应关联：

```text
AgentRun
→ AgentStep
→ HandoffTicket
```

AgentRun 终态：

```text
HANDED_OFF
```

### Confirmation Workflow

质保确认后也可能：

```text
Confirmation Execution
→ Warranty Workflow
→ HandoffTicket
```

这种 Handoff 不属于原 Agent Turn。

因此 Handoff 的权威创建结果由 Handoff Workflow 记录，而 Runtime 只记录：

> 本 Agent Run 通过 CONTROL Tool 请求了 Handoff，并收到成功结果。

---

# 11. Guard Observation

Runtime Guard 是重要的 Agent Quality 数据。

至少需要记录以下 Guard：

```text
MAX_STEPS
REPEATED_TOOL_CALL
MULTI_TOOL_RESPONSE
INVALID_LLM_RESPONSE
UNKNOWN_TOOL
INVALID_TOOL_ARGUMENTS
```

其中需要区分：

```text
Guard triggered
```

与：

```text
AgentRun ultimately failed
```

例如 Multi-tool response 可能：

```text
触发 Guard
→ Provider retry
→ 后续成功
```

此时应该统计一次 Guard Event，但 AgentRun 最终仍为成功。

---

# 12. Error Classification

Observability 使用稳定的结构化错误分类，不依赖完整异常字符串。

建议至少区分：

```text
PROVIDER_ERROR
PROVIDER_TIMEOUT
INVALID_LLM_RESPONSE

TOOL_VALIDATION_ERROR
TOOL_BUSINESS_ERROR
TOOL_TECHNICAL_ERROR

RUNTIME_MAX_STEPS
RUNTIME_REPEATED_TOOL

CONFIRMATION_ERROR
HANDOFF_ERROR

UNKNOWN_ERROR
```

业务层原有 `error_code` 可以保留作为更具体的子错误。

API 对用户返回的安全错误与内部 Trace 错误可以不同。

---

# 13. 内容采集策略

V1 优先保存结构化元数据。

默认可以保存：

```text
ID
时间
状态
Tool Name
Side Effect
Error Code
Latency
Token Usage
Step Count
Retry Count
```

以下内容不能默认完整保存：

```text
User Message
Agent Answer
Tool Arguments
ToolResult
Knowledge 正文
```

后续可以根据 Eval 需要选择：

```text
不保存
脱敏保存
截断保存
结构化字段保存
```

Eval 环境和普通运行环境可以使用不同采集策略。

禁止保存：

```text
API Key
Authorization
数据库凭据
reasoning_content
```

---

# 14. Prompt 与版本信息

为了支持 Regression，AgentRun 应能够知道其运行环境。

至少需要可关联：

```text
provider
model
prompt_version
tool_contract_version
knowledge_version
```

V1 不要求建立复杂版本管理系统。

可以使用：

```text
Git Commit
文件 Hash
配置版本字符串
```

等简单方式实现可追溯性。

具体方案在实现阶段确定。

---

# 15. Latency 指标

需要分别统计：

```text
Agent Turn Latency

Provider Latency

Tool Execution Latency

Confirmation Execution Latency
```

其中：

```text
Agent Turn Latency
```

只计算：

```text
AgentRuntime 开始
→ Final Answer / Pending Confirmation / Handoff / Failure
```

不得包含：

```text
等待用户 Confirmation
人工客服处理
售后后续履约
```

---

# 16. Token 与 Cost

如果 Provider 返回 usage，则采集：

```text
input_tokens
output_tokens
total_tokens
```

如果 Provider 不提供，则记录为：

```text
null
```

Estimated Cost 属于派生指标：

```text
Token Usage
×
Model Price Configuration
```

不需要写入 Agent Runtime 的核心执行逻辑。

---

# 17. Trace 与业务数据边界

需要保持三类数据独立：

```text
Business Data
Agent Trace
Application Log
```

### Business Data

例如：

```text
Conversation
Message
AfterSalesCase
ConfirmationRequest
HandoffTicket
```

它们决定系统实际业务状态。

### Agent Trace

回答：

> Agent 是怎样得到这个结果的？

Trace 不能作为业务状态的唯一来源。

### Application Log

用于程序异常、启动、数据库错误等传统应用运维。

不要把所有 Application Log 都塞入 Agent Trace。

---

# 18. V1 查询能力

Phase 5 第一版不需要完整 Dashboard。

能够通过开发接口、CLI 或报告查询以下内容即可：

### 单次 AgentRun

```text
触发消息
最终状态
Step 数
Provider 请求
Tool 调用
Guard
错误
Latency
Token
关联 Confirmation / Handoff
```

### 聚合数据

至少支持后续计算：

```text
Average Steps
Provider Retry Rate
Tool Call Distribution
Tool Failure Rate
Guard Trigger Rate
P50 / P95 Latency
Token Usage
```

真正的聚合报告主要由 Eval / Reporting 层实现。

---

# 19. Observability Failure

所有观测写入都必须遵循：

```text
try observe
catch observability failure
→ 记录普通应用日志
→ 不改变原业务结果
```

唯一例外是：

> Trace 本身作为显式 Eval 运行的必要产物时。

在 Eval 环境中，如果 Trace 不完整，可以将其所属 Case 标记为：

```text
CaseResult.INVALID
```

只有 Trace 基础设施整体失效、导致整次 Eval 结果不可比较时，才将整个 EvalRun 标记为 `INVALID`。

但仍不能回滚已经成功提交的真实业务事务。

---

# 20. Phase 5 V1 范围

V1 需要实现：

- AgentRun；
- AgentStep；
- Provider Attempt；
- Tool Observation；
- Guard / Error；
- Confirmation / Handoff 关联；
- Latency；
- Provider usage（可获得时）；
- Prompt / Model 等最小版本信息；
- 基础 Trace 查询能力。

V1 暂不实现：

- 分布式 tracing；
- OpenTelemetry 全面接入；
- 实时 Dashboard；
- Trace Sampling；
- 跨服务 Trace；
- 自动异常告警；
- 长期日志归档平台；
- reasoning trace。

---

# 21. 与 Agent Evaluation 的关系

Observability 为 Evaluation 提供事实：

```text
AgentRun
AgentStep
ProviderAttempt
ToolExecution
Guard
Latency
Token
Business Relation
```

Evaluation 在此基础上判断：

```text
是否选对 Tool
是否违反安全约束
是否正确 Grounding
任务是否成功
Candidate 是否发生 Regression
```

因此：

```text
Observability
= What happened?

Evaluation
= Was it good?
```

Evaluation 不应重新实现一套独立的 Agent Trace。

---

## 22. 完成标准

Observability V1 完成后应能够回答：

1. 哪个 USER Message 触发了这次 AgentRun？
2. 运行了多少 Agent Step？
3. 实际请求 Provider 几次，是否发生 Retry？
4. 调用了哪些 Tool？
5. Tool 是否执行成功、是否发生技术或业务错误？
6. 是否触发 Runtime Guard？
7. AgentRun 为什么结束？
8. 是否产生 Confirmation 或 Handoff？
9. LLM / Tool / 整个 Turn 分别耗时多少？
10. Provider 返回了多少 Token Usage？
11. 本次运行使用了哪个模型、Prompt 和 Tool 契约版本？
12. 出现问题时能否定位到对应 Step，而不依赖人工翻完整 Conversation？

满足以上能力后，即可作为 `agent-evaluation-design.md` 的运行数据基础。
