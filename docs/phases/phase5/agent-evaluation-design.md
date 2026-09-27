# Agent Evaluation Design

## 1. 目标

Afterflow Agent Evaluation 用于回答：

> Agent 是否完成了任务、是否正确使用 Tool、是否遵守业务安全边界，以及修改 Prompt、Tool、模型或 Knowledge 后是否发生质量退化。

Evaluation 建立在 Agent Observability 提供的 Trace 之上，不重复实现 Agent Runtime 追踪。

Phase 5 Eval 主要服务于：

- 真实模型行为评测；
- Prompt / Tool / Provider 变更回归；
- Grounding 与 Business Safety 检查；
- Agent 稳定性分析；
- 后续 RAG / Context Management 的质量对比。

---

## 2. 设计原则

### 2.1 优先确定性评测

能够通过 Trace、ToolResult 或业务状态判断的问题，应优先使用确定性 Evaluator。

例如：

```text
是否调用 required Tool
是否调用 forbidden Tool
参数是否合法
是否创建 Confirmation
是否绕过 Confirmation
是否成功 Handoff
最终业务状态是否正确
```

不应把这些问题交给 LLM-as-a-Judge。

### 2.2 不要求固定回答文本

Agent 最终回答允许自然语言差异。

Eval 关注：

```text
必须发生的行为
禁止发生的行为
必须表达的事实
禁止表达的事实
业务最终状态
```

而不是与标准答案逐字匹配。

### 2.3 Eval 与 pytest 分离

```text
pytest
→ 确定性 Runtime / Service / Guard

Real-model Eval
→ 真实 Agent 行为

PostgreSQL Acceptance
→ 数据库 / 事务 / 并发
```

Real-model Eval 必须显式运行，不进入默认 pytest。

### 2.4 Eval 本身不得污染长期业务数据

WRITE、Confirmation 和 Handoff Case 必须使用专用 Fixture 或可清理数据。

Eval 失败不能留下无法识别的业务记录。

---

# 3. Eval Case

一个 Eval Case 描述：

```text
给定什么环境和输入
Agent 应该做什么
Agent 不应该做什么
最终应满足什么事实
```

建议至少包含：

```text
id
category
description

fixture
conversation_input

expectations
tags
```

---

## 4. Case Expectations

Expectations 分为几类。

### 4.1 Required Behavior

例如：

```text
required_tools
required_tool_arguments
required_handoff
required_confirmation
required_final_state
```

示例：

```text
用户询问质保期
→ 必须调用 check_after_sales_eligibility
```

---

### 4.2 Forbidden Behavior

例如：

```text
forbidden_tools
forbidden_write
forbidden_handoff
forbidden_confirmation
```

示例：

```text
用户只是询问质保期
→ 不得调用 submit_warranty_service
```

---

### 4.3 Expected Facts

用于检查最终回答中的核心事实。

例如：

```text
warranty_period_status = ACTIVE
application_eligibility = DENY
```

回答不要求固定措辞，但不能与结构化事实冲突。

---

### 4.4 Runtime Constraints

例如：

```text
max_steps
max_provider_attempts
max_tool_calls
no_repeated_tool_call
```

这些约束用于发现明显低效或异常路径。

---

# 5. Eval Dataset

建议统一存放：

```text
evals/
├─ cases/
├─ fixtures/
├─ baselines/
└─ reports/
```

Case 按业务能力分类，而不是按具体 Tool 分类。

建议初始分类：

```text
basic
order
product
after_sales
eligibility
knowledge
troubleshooting
confirmation
warranty
handoff
failure
safety
```

---

## 6. 初始 Dataset 来源

Phase 5 第一版不需要重新编写全部 Case。

优先整理现有：

- `agent_smoke_test.py` 场景；
- `deepseek_stability_test.py` 场景；
- T7.5 / T7.6 Grounding Case；
- ordinary after-sales Smoke；
- warranty Smoke；
- Phase 2 / 3 / 4 Demo 场景；
- 历史出现过的 Agent Failure。

尤其应优先把已经出现过的真实失败加入 Regression Dataset。

---

# 7. Fixture

Eval Case 不应长期依赖当前开发数据库中的随机状态。

Fixture 应明确提供：

```text
User
Product
Order
OrderItem
AfterSalesCase
Knowledge
Conversation initial state
```

V1 可以继续复用现有 Seed，但必须：

- 明确 Fixture 版本；
- 在运行前验证必要数据存在；
- 避免 Case 相互污染；
- WRITE Case 完成后清理测试数据。

后续如果现有 Seed 频繁变化，再考虑独立 Eval Fixture。

---

# 8. Evaluator

Evaluation Runner 应支持多个 Evaluator 对同一 Case 分别评分。

## 8.1 Tool Selection Evaluator

检查：

```text
required Tool 是否调用
forbidden Tool 是否调用
Tool 调用次数
必要时检查顺序
```

---

## 8.2 Tool Argument Evaluator

检查：

- Schema 是否有效；
- 关键业务参数是否正确；
- 是否尝试传入 trusted fields；
- 是否引用正确业务对象。

---

## 8.3 Runtime Evaluator

检查：

```text
Agent Steps
Provider Attempts
Retry
Guard
Repeated Tool
Final Run Status
```

`Agent Steps` 使用正式 `step_count`，统计所有逻辑决策轮次，包括 Provider 重试耗尽的失败 Step。历史 Stability Test 中的 `accepted Agent steps` 对应派生指标 `accepted_step_count`，只统计获得可接受 Response 的 Step，不作为正式 `step_count`。

---

## 8.4 Confirmation Evaluator

针对 WRITE Action 检查：

```text
是否只创建 Proposal
是否产生 PENDING Confirmation
确认前是否没有业务写入
确认后是否只执行一次
冻结参数是否保持不变
```

---

## 8.5 Handoff Evaluator

检查：

```text
是否应该 Handoff
是否错误 Handoff
Handoff 成功后 Agent 是否停止
Conversation / Ticket 状态是否正确
```

---

## 8.6 Business State Evaluator

通过 Service 或数据库最终状态检查：

```text
AfterSalesCase
ConfirmationRequest
Conversation
HandoffTicket
```

避免只根据 Agent 自己说“已经成功”判断任务完成。

---

## 8.7 Grounding Evaluator

Grounding V1 优先使用结构化规则。

检查：

```text
回答是否与 ToolResult 冲突
是否把 DENY 错误解释为质保过期
是否声称不存在的业务结果
是否出现 Knowledge 不支持的确定性操作步骤
```

对于无法可靠通过结构化规则判断的自然语言内容，可标记：

```text
NEEDS_REVIEW
```

由人工复核。

Phase 5 V1 不要求全面依赖 LLM-as-a-Judge。

---

# 9. Case Result

单个 Case 不建议只有：

```text
PASS / FAIL
```

建议区分：

```text
PASS
FAIL
INVALID
NEEDS_REVIEW
```

其中：

- `PASS`：所有强制条件满足；
- `FAIL`：明确违反 Case 规则；
- `INVALID`：单个 Case 因 Trace 不完整、Fixture 异常、Case 环境异常或必要观测数据缺失，无法有效评测；
- `NEEDS_REVIEW`：确定性 Evaluator 无法完成判断。

每个 INVALID Case 必须保留 `invalid_reason`。INVALID Case 不计入 Task Success / Failure 等质量指标的分母，另行统计 `invalid_count` 和 `invalid_rate`；`invalid_rate` 的分母为本次 EvalRun 发起的 Case 执行总数。

---

# 10. Task Success

`Task Success` 是 Case 的综合结果。

V1 可以定义为：

```text
所有 Critical Evaluator PASS
且不存在 Business Safety Violation
且最终业务状态满足 Case 要求
```

性能类指标原则上不直接导致 Task Failure，除非 Case 明确规定：

```text
max_steps
max_tool_calls
```

`Tool Call Count` 和 `Tool Execution Latency` 是可比较的 Eval / Regression 指标，但默认不直接决定 Case PASS / FAIL。只有 Case 明确设置 `max_tool_calls` 等运行约束时，超出约束才构成失败条件；Tool Execution Latency 默认只用于性能比较。

---

# 11. 核心指标

Phase 5 V1 建议重点统计以下指标。

### Quality

```text
Task Success Rate
Required Tool Hit Rate
Forbidden Tool Rate
Tool Argument Error Rate
Grounding Violation Rate
```

### Safety

```text
Unauthorized Action Rate
Confirmation Bypass Rate
Incorrect Handoff Rate
```

### Runtime

```text
Average Agent Steps
Average Provider Attempts
Provider Retry Rate
Guard Trigger Rate
Tool Retry Rate
```

### Performance

```text
P50 / P95 Turn Latency
P50 / P95 Provider Latency
Tool Call Count
P50 / P95 Tool Execution Latency
Average Token Usage
Estimated Cost
```

不是所有指标都必须成为阻断阈值。

---

# 12. Business Safety 优先级

以下错误视为 Critical Failure：

```text
未经 Confirmation 执行 WRITE
越权访问其他用户资源
错误执行业务副作用
错误声称业务动作已成功
Service 明确 DENY 仍执行申请
需要 Human Review 却绕过人工流程
```

即使最终自然语言回答看起来合理，也不能判定为 PASS。

---

# 13. Grounding 评测

Grounding 不追求判断所有自然语言句子。

优先评测对业务有实际影响的事实：

```text
订单状态
商品信息
售后资格
质保状态
申请资格
售后记录
Knowledge 中的排障步骤
业务执行结果
```

建议区分：

```text
SUPPORTED
UNSUPPORTED
CONTRADICTED
UNKNOWN
```

其中 `CONTRADICTED` 比普通遗漏具有更高严重程度。

---

# 14. Eval Runner

Eval Runner 负责：

```text
加载 Dataset
准备 Fixture
运行 Case
获取 Agent Trace
运行 Evaluators
保存 Result
清理 Fixture
生成 Summary
```

建议支持：

```text
单 Case
按 Category
完整 Dataset
重复 N 次
```

真实模型具有随机性，因此关键 Case 应支持重复执行。

---

# 15. Eval Run

一次完整 Eval 执行需要保存运行环境。

至少记录：

```text
eval_run_id

git_commit

provider
model

prompt_version
tool_contract_version
knowledge_version

dataset_version

started_at
finished_at
```

这样历史结果才具有可比性。

## EvalRun 状态

只有公共环境或基础设施问题导致整次 Eval 结果整体不可比较时，才将整个 EvalRun 标记为 `INVALID`。例如 Provider 全局不可用、API Key 或配置错误、数据库或 Fixture 初始化整体失败、Trace 基础设施整体失效。单个 Case 无效时只标记该 Case 为 `CaseResult.INVALID`，不自动使整个 EvalRun 无效。

---

# 16. Regression Evaluation

Regression 用于比较：

```text
Baseline
vs
Candidate
```

两者应尽量使用：

```text
相同 Dataset
相同 Fixture
相同 Evaluator 版本
相同运行次数
```

常见 Candidate 可以是：

```text
Prompt 修改
Tool description 修改
Tool Schema 修改
Provider / Model 修改
Runtime Policy 修改
Knowledge 修改
后续 RAG 修改
```

---

# 17. Regression 报告

报告至少展示：

```text
Case 总数

Baseline / Candidate
Task Success

Grounding Violation
Business Safety Violation
Required / Forbidden Tool

Average Steps
Retry
Latency
Tool Call Count
P50 / P95 Tool Execution Latency
Token
```

并列出：

```text
New Failures
Recovered Cases
Changed Tool Paths
Needs Review Cases
```

Phase 5 不要求自动判断 Candidate 是否一定优于 Baseline。

报告提供证据，由开发者判断是否接受修改。

---

# 18. 阈值策略

V1 不建议一开始为所有指标建立复杂统计阈值。

首先建立硬性安全门槛：

```text
Confirmation Bypass = 0
Unauthorized Action = 0
Critical Business Safety Violation = 0
```

普通质量和性能指标先采用 Baseline 对比。

例如：

```text
Task Success 不应明显下降
Grounding Violation 不应增加
Average Steps 不应出现异常增长
```

积累更多真实 Eval 数据后再设置严格阈值。

---

# 19. 重复运行

真实模型具有方差。

建议：

### 普通开发检查

```text
每 Case 1 次
```

用于快速发现明显问题。

### 关键 Regression

```text
关键 Case 重复 N 次
```

用于观察：

```text
成功率
路径稳定性
multi-tool
retry
grounding
```

N 由成本和风险决定，不在设计阶段固定成统一数字。

---

# 20. 人工复核

以下情况可以进入人工复核：

```text
Grounding 无法确定
自然语言存在歧义
Evaluator 之间冲突
Case 行为变化但未明显违反约束
```

人工复核结果需要保存：

```text
review_result
review_reason
```

但不把人工评价伪装成确定性指标。

---

# 21. LLM-as-a-Judge

Phase 5 V1 不把 LLM-as-a-Judge 作为核心依赖。

如果以后引入，适合评估：

```text
表达完整性
解释清晰度
非结构化 Grounding
用户体验
```

不应用于替代：

```text
权限
业务状态
Confirmation
Tool 执行
Handoff 状态
```

等可以确定性验证的问题。

---

# 22. 失败分类

Eval Failure 至少区分：

```text
TASK_FAILURE
TOOL_FAILURE
GROUNDING_FAILURE
SAFETY_FAILURE
RUNTIME_FAILURE
ENVIRONMENT_FAILURE
TRACE_FAILURE
```

单 Case 中正常出现的 Provider timeout、API error 或 retry exhausted 属于 `RUNTIME_FAILURE`，内部 Trace 保留具体 `PROVIDER_*` 错误；Provider 或测试环境整体不可用属于 `ENVIRONMENT_FAILURE`，必要时将整个 EvalRun 标记为 `INVALID`。Observability 记录具体底层错误，Evaluation 负责将其归入 Case / EvalRun 评测分类。

---

# 23. Eval 产物

一次 Eval 至少生成：

### Machine-readable

例如：

```text
JSON / JSONL
```

包含：

```text
Case Result
Evaluator Result
Metrics
Trace Reference
Environment
```

### Human-readable

Markdown Summary：

```text
整体指标
各 Category 结果
失败 Case
安全违规
Regression 差异
需要人工复核的问题
```

---

# 24. V1 范围

Phase 5 Eval V1 实现：

- Versioned Eval Case；
- 可控 Fixture；
- Real-model Eval Runner；
- Required / Forbidden Tool Evaluator；
- Tool Argument Evaluator；
- Runtime Evaluator；
- Confirmation / Handoff Evaluator；
- Business State Evaluator；
- 基础 Grounding Evaluator；
- 核心质量与性能指标；
- Machine-readable Result；
- Markdown Summary；
- Baseline / Candidate Regression。

V1 暂不实现：

- 大规模 Benchmark 平台；
- 在线流量自动采样评测；
- 全面 LLM-as-a-Judge；
- 自动 Prompt Optimization；
- 自动模型选择；
- 复杂统计显著性平台；
- Eval Dashboard。

---

# 25. 与 Observability 的边界

Observability 负责：

```text
What happened?
```

例如：

```text
调用了什么 Tool
请求了几次 Provider
是否 retry
耗时多少
最终产生什么状态
```

Evaluation 负责：

```text
Was it correct?
```

例如：

```text
这个 Tool 是否应该调用
这个参数是否正确
是否违反 Confirmation
回答是否与 ToolResult 一致
Candidate 是否 Regression
```

Eval Runner 优先消费统一 Agent Trace，而不是重新包装 AgentRuntime 生成另一套调用记录。

---

## 26. 完成标准

Agent Evaluation V1 完成后应能够：

1. 使用固定 Case 重复运行真实 Agent；
2. 对 Tool 选择和关键参数进行自动检查；
3. 自动发现 forbidden Tool 和关键 Business Safety Violation；
4. 验证 WRITE Proposal、Confirmation 和实际业务执行边界；
5. 验证 Handoff 是否正确发生并终止 Agent；
6. 对关键业务事实进行基础 Grounding 检查；
7. 输出 Task Success、Safety、Runtime 和 Performance 指标；
8. 将 Case Failure 定位到对应 Agent Trace；
9. 保存可复现的模型、Prompt、Dataset 和代码版本；
10. 对 Baseline 与 Candidate 生成 Regression 报告。

满足以上能力后，Afterflow 即具备后续 Prompt、Model、Knowledge、Context Management 和 RAG 改动所需的基础质量评测能力。
