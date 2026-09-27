# Phase 5 Pre-design Audit（2026-09-27）

## 审计范围与结论

本报告只读核查当前 Agent Runtime、Conversation / Confirmation / Handoff 服务、Smoke 与 pytest、设计文档及已有验收报告。审计开始前工作区无未提交变更。本轮只新增本报告，没有改动业务代码、模型或测试。

**结论：当前仓库已具备开始编写 phase5-agent-quality.md、agent-observability-design.md 和 agent-evaluation-design.md 的条件。** 已有清晰的 Turn 和副作用边界、可复用的 Fake / 真实模型测试素材以及稳定性和 Grounding 基线；设计文档需要先处理本报告列出的事件归属、数据关联、隐私、指标定义和回归数据集缺口。当前证据足以开始设计，不代表已具备直接实现完整 Trace 或 Eval Framework 的基础设施。

主要代码入口：app/api/conversations.py、app/services/conversation_interactions.py、app/agent/runtime.py、app/agent/llm/deepseek.py、app/agent/tools/registry.py、app/services/confirmation_executions.py、app/services/handoff_workflows.py。

## 1. 当前 Agent Turn 执行链路

### 1.1 用户消息进入 Agent

1. POST /conversations/{conversation_id}/messages（app/api/conversations.py:123）经 ConversationInteractionService 接收用户消息。入口依赖当前开发身份 X-User-Id；该 Header 不是生产认证。
2. ConversationInteractionService.post_user_message()（app/services/conversation_interactions.py:32）先调用 ConversationService.add_user_message() 并提交 USER Message，再读回会话状态。
   - AGENT_ACTIVE：创建 Runtime 并调用 process_turn(conversation_id, user_message.id)。
   - HANDOFF_PENDING 或 HUMAN_ACTIVE：只保存 USER Message，不运行 LLM，返回空 output_messages。
   - CLOSED：由 ConversationService 拒绝新消息。
3. AgentRuntime（app/agent/runtime.py:55）重新读取会话，要求状态仍为 AGENT_ACTIVE，并核对给定 message 是该会话最新的 USER Message。然后 ContextBuilder（app/agent/context.py:22）经 ConversationService 读取完整可见消息历史，加入系统 Prompt、带时区的当前时间和已注册 Tool Definition。ToolContext 从当前会话的 user_id、conversation_id 构造。
4. Runtime 按 Tool 元数据过滤可提供给模型的能力：READ_ONLY、唯一支持的 terminal CONTROL request_handoff，以及要求 Confirmation 且已配置 ConfirmationService 的 WRITE Tool。Runtime 释放读取事务后才调用外部 LLM；每轮加入 ToolResult 后也释放读取事务，避免把数据库读取事务跨越下一次 Provider 请求。

### 1.2 Agent Loop、LLM 与 Tool

AgentRuntime.process_turn() 使用同步、串行循环，默认 max_steps=8。每个 LLM Response 必须恰好是一个 final answer 或一个 Tool Call。

    Conversation API
      → ConversationInteractionService（持久化 USER Message）
      → ContextBuilder（历史 + Prompt + 当前时间 + Tool Definition）
      → AgentRuntime.process_turn
          → LLMClient.generate
          → final answer：ConversationService.add_agent_message → Turn 结束
          → 单个 Tool Call：校验 / 分流
              → READ_ONLY：ToolRegistry → Tool → Service → ToolResult
              → WRITE：生成可信摘要 + 创建 ConfirmationRequest → AGENT 确认提示 → Turn 结束
              → CONTROL：ToolRegistry → RequestHandoffTool → HandoffWorkflowService
                        → Ticket + Conversation 状态 + SYSTEM 通知 → Turn 结束
              → 非终止 ToolResult：加入当前 Turn 的临时 LLMMessage → 下一次 LLM 调用

当前注册能力为七个 READ_ONLY Tool：list_user_orders、get_order、get_product、list_after_sales_cases、get_after_sales_case、check_after_sales_eligibility、get_related_knowledge；两个需确认 WRITE Tool：create_self_service_case、submit_warranty_service；唯一 Agent CONTROL Tool：request_handoff。

### 1.3 分支、失败与保护机制

| 分支 | 实际行为与结束条件 |
| --- | --- |
| READ_ONLY Tool | Runtime 先验证参数，再由 ToolRegistry 执行 Tool。Tool 调用 Service；Service 业务异常由 Registry 转成带 code 的失败 ToolResult。成功或业务失败的 ToolResult 都被序列化进本轮 LLM Context，之后继续请求 LLM。非业务异常最多重试一次；第二次失败抛 READ_ONLY_TOOL_FAILED 并停止本轮。 |
| WRITE Tool → Confirmation | Runtime 不在提议阶段执行副作用。它校验参数、调用 Tool 生成基于 Service 数据的摘要，并经 ConfirmationService 再校验/冻结参数、提交 PENDING ConfirmationRequest；然后保存 AGENT 确认提示并返回 ConfirmationTurnResult。若提示消息保存失败，会尝试取消刚创建的请求。实际写操作由之后的独立 Confirm API 执行，不属于原来的同步 Agent Loop。 |
| Confirm 执行 | POST /confirmations/{id}/confirm → ConfirmationExecutionService.confirm()，在外层事务锁定 Confirmation/Conversation，以冻结的 Tool 名和参数执行 WRITE Tool。成功标记 EXECUTED；业务失败标记 FAILED 并保存确定性用户消息；技术异常回滚尝试并走安全失败记录路径。质保工作流可在该事务内创建待审申请、转人工、写 SYSTEM 通知并标记 Confirmation。WRITE 不由 Runtime 自动重试。 |
| CONTROL Tool → Handoff | request_handoff 成功调用 HandoffWorkflowService：同一工作流中取消旧 PENDING Confirmation、创建 Ticket、切换为 HANDOFF_PENDING 并提交 SYSTEM 通知。Runtime 验证返回的 ticket/status/message ID 并加载持久化 SYSTEM Message，成功即停止 Loop，不再调用 LLM。业务拒绝变成 ToolResult 交给 LLM；意外异常或返回结构不符合约定则 Runtime 安全失败。技术故障不会自动生成 Handoff。 |
| LLM 失败 / Provider 响应无效 | DeepSeekLLMClient 将超时、连接、HTTP/API 错误统一转为 LLMError；格式错误（包括多 Tool Call）是 InvalidLLMResponse，也属于 LLMError。AgentRuntime._generate() 最多尝试两次；连续失败后变成 LLM_FAILED。OpenAI SDK client 配为 max_retries=0，由 Runtime 拥有这一次重试。多 Tool Call 整体拒绝，不执行其中任一个。 |
| Tool 参数 / 业务错误 | 未知 Tool 和 Schema 参数错误变为结构化失败 ToolResult，让模型可在后续 Step 修正；Service 的 BusinessException 转成包含业务错误码的 ToolResult，不自动重试。 |
| max_steps | 循环下标是 0 到 max_steps-1。最后一个 Step 只允许 final answer 或受支持的 terminal CONTROL Tool；READ_ONLY/WRITE/未知 Tool 会在执行前抛 AGENT_MAX_STEPS。若最后一步的 Handoff Tool 返回业务失败，Runtime 可把结果加入 Context，但循环耗尽后仍以 AGENT_MAX_STEPS 结束，没有再给模型一个最终回复机会。 |
| repeated tool guard | 只比较连续、参数校验成功的 tool_name + 排序后的规范化参数 JSON。同一调用连续第二次即达到 REPEAT_LIMIT=2，抛 AGENT_REPEATED_TOOL_CALL，第二次不执行。未知 Tool 或参数无效会重置连续计数；非连续重复（例如 A、B、A）不被该 guard 拦截。 |

ConversationInteractionService 会把 AgentRuntimeError、LLMError 和 BusinessException 包装为对外安全的 AgentInteractionFailed；USER Message 已在此之前提交。HTTP 返回 AGENT_TURN_FAILED / 503 和 user_message_id，一般不会向客户端暴露原始 Provider 错误码。未被上述类型捕获的意外异常落入通用 500 处理并写通用异常日志。Agent 已分类失败没有专门的 logger 或统一事件记录器；exception handler 对知识库加载错误另有显式日志。

## 2. 当前可观测能力

需要区分“运行时对象短暂持有”“Smoke 包装器临时统计”和“生产持久化”。当前没有 AgentRun / Turn / ToolCall / LLM 请求响应 Trace 表，也没有通用观测接口。

| 信息 | 当前已经获取 / 短暂可见 | 理论上可获得但没有由 Runtime 保存 | Provider / Runtime 当前未提供 |
| --- | --- | --- | --- |
| Turn 与 Step | process_turn 收到 conversation_id 和 user_message_id；Loop 下标、每次返回的 LLMResponse、Tool Call ID、Tool 名/参数、工具类型与分支在内存中可用。Context 与 Tool History 只在本轮内。FakeLLMClient 会保存调用快照，但只用于测试对象内存。 | 将一次 Turn 的开始、结束原因、Step 序号、完整的 Tool Call/Result 链落盘或发到统一 Collector。 | 没有持久化 Turn ID、Step 事件或运行中检查接口。Loop 下标没有通过公共指标暴露。 |
| Tool 名 / 参数 / 结果 | Runtime/Registry 在调用时握有模型原始参数、校验后的 Pydantic 参数和 ToolResult（成功 data 或失败 error.code/message）。ToolResult 会送回后续 LLM。 | 验证失败、Service 业务失败、技术失败、重试各自次数及经脱敏后的参数和结果，可在调用边界采集；Stability/Smoke wrapper 已局部采集部分字段。 | Runtime 不持久化 ToolResult；生产没有统一的内容脱敏、裁剪、采样或保留策略。 |
| LLM retry / 失败 | Runtime 的两次 generate attempt、只读 Tool 的两次执行 attempt 均可从代码路径观察；底层异常类型和内部 AgentRuntimeError.code 存在于异常对象/异常链。 | 对逻辑 Step、Provider attempt、工具 attempt 分别计数，记录是否恢复、最终失败和 root cause。Stability harness 会统计部分 LLM attempt 与 retry。 | 生产响应不保留各 attempt 记录。外层交互包装后 HTTP 使用通用 AGENT_TURN_FAILED，根因未作为结构化字段返回；AgentInteractionFailed 也没有显式日志。 |
| Provider / model | Settings 当前含 DeepSeek base URL、请求 model（默认 deepseek-flash）、reasoning effort、timeout；客户端禁用 SDK 自动 retry。 | 配置值、实际响应 model / Provider request ID 可在 LLM adapter 周边读取并附到调用事件。 | LLMResponse 不带 provider/model/request ID；适配器只返回归一化结果，响应 model 字段（如果 Provider 提供）未保留。 |
| Latency / token usage | 调用边界允许外层测量 LLM、Tool 或整轮耗时；SDK 的原始响应对象在 adapter 内可见。 | 记录 LLM 单次延迟、Tool/Service 延迟、Turn 总耗时，以及 Provider 返回的 usage 字段。 | 当前没有计时；LLMResponse 没有 token usage 字段，DeepSeek adapter 丢弃响应对象除归一化 message 以外的元数据。是否有 usage 还取决于 Provider 对该响应的实际返回。 |
| Conversation / Message / Confirmation / Handoff 关联 | 所有持久实体有 conversation_id 外键；Runtime 传入触发它的 user_message_id；Confirmation 保存 tool_name 和冻结参数；Handoff 有 conversation、reason、summary、关联业务资源；消息有 sequence_no。 | 由已知的同一 Conversation 可在事后做部分人工关联。Handoff ToolResult 还临时包含 system_message_id 与 handoff_ticket_id。 | 没有稳定 Turn ID、触发 message 外键、ToolCall ID 到 Confirmation/Ticket/输出 message 的持久关联。Confirmation/Handoff 仅能按 conversation 关联，不能准确标出由哪次 Agent Step 发起。 |
| Prompt / Context | 每次 LLM 调用前完整消息数组、Tool Definition、system prompt 和当前时间都可见；DeepSeek tool round-trip 还在临时 Context 保留 reasoning_content。 | 记录 Prompt/Tool Definition 版本或内容摘要、Context 大小/裁剪信息。 | 无 prompt 版本、Context snapshot、token 数或自动长度管理；reasoning_content 不持久化，也不是标准最终答案质量指标。 |

Stability Test 的 JSONL 单次记录比生产 Runtime 更丰富：prompt、answer、时间戳、LLM attempts/accepted steps、模型提议的 Tool、已执行工具及完整 ToolResult、无效参数、duplicate 数、启发式 grounding flags。它是一次性脚本记录，不构成线上 Trace 能力；文件可能含用户输入、业务结果和知识正文。Smoke wrappers 也会打印/收集参数与结果，但不统一落地指标。

## 3. 后续 Trace 的最小插桩位置

以下是建议用于 Phase 5 设计的边界定位，不是最终事件模型或数据库 Schema。

| 位置 | 适合记录的内容 | 归属与重复风险 |
| --- | --- | --- |
| ConversationInteractionService.post_user_message()（app/services/conversation_interactions.py:32） | 一次用户交互的入口、触发的 user message、会话原状态/终态、输出消息 ID、是否返回 Confirmation、是否跳过 Runtime、对外失败类别。适合作为粗粒度边界，覆盖 Agent-active 和 Human/Handoff 状态差异。 | 只适合 Turn/交互级 outcome；若同时把 Runtime 的每个 Tool/LLM 事件也在这里复制，会出现双重计数。它不应把“消息 POST 成功”误记为 Agent 成功。 |
| AgentRuntime.process_turn() 与 _generate()（app/agent/runtime.py:55,164） | Turn 开始与退出原因；Step 序号；generate attempt；规范化 Response 类型；Tool 分流；参数校验结果；最终消息/Confirmation/Handoff outcome；Guard 命中。这里最了解完整控制流。 | 是逻辑 Agent Trace 的主要归属点。若 LLM adapter 和 ToolRegistry 也记录同一逻辑 step/call，需区分 span 层级与唯一计数口径。LLM 重试是一个逻辑 Step 内多个 provider attempt，不能重复算成多个 Agent Step。 |
| DeepSeekLLMClient.generate() / _response_from_api()（app/agent/llm/deepseek.py:29,101） | Provider 标识、请求 model/config、开始结束时间、成功/错误类别、实际响应 model/request ID/usage（当响应提供）、归一化结果类别；记录前应明确消息、参数和 reasoning 的敏感数据处理。 | 适合 provider attempt 的权威边界；Runtime 负责上层 retry 关联。若适配器记录请求与 Runtime 又将同一请求记作一次模型调用，要保证两个层级不重复相加。不要将 SDK exception 文本默认当作稳定错误分类。 |
| ToolRegistry.validate_arguments() / execute()（app/agent/tools/registry.py:64,73） | Tool 名、校验结果、实际调度次数、ToolResult.success/error code、工具执行耗时。可覆盖 Runtime 内的 READ_ONLY、CONTROL 以及确认执行服务复用的 WRITE dispatch。 | Registry 知道真正是否调用 Tool，适合作为统一 Tool 执行跨度；Runtime 同样已经握有 call 与结果。选定唯一执行事件记录源，避免一次调用在 Runtime 和 Registry 被各记一次。验证被 Runtime 和 Registry 调用两遍，若把每次 validation 都当独立 Tool Call 会多记。 |
| WRITE 提议 / Confirmation（AgentRuntime.process_turn，app/services/confirmations.py） | 区分“模型提出动作 / 保存待确认请求”与“Tool 已执行”；proposal 对应 confirmation ID、tool 名、参数摘要、提示消息。 | 创建 Confirmation 发生在 Agent Turn 内，但 Confirm API 是未来另一请求。把两者揉成一条连续的模型调用会错误计算 Turn latency、成功率或写入结果。 |
| Confirm 执行（app/services/confirmation_executions.py:77） | Confirm 入口、用户确认动作、冻结 Tool 参数、执行结果/业务或技术失败、终态 Confirmation、输出消息、外层事务 commit/rollback。 | 应作为独立的 Confirmation execution / action 结果与原提议关联。若又从 ToolRegistry 记执行，只保留一个权威 Tool execution 计数，并由 Confirmation 事件引用它。 |
| Handoff（app/services/handoff_workflows.py:38 及 RequestHandoffTool） | Handoff 原因、创建 Ticket、会话状态、SYSTEM 通知、提交/回滚；也覆盖由确认质保动作触发的 Handoff。 | Runtime 只能观察 Agent 发起的 CONTROL 分支；Workflow/Service 层还能观察 Confirm 内部 Handoff。两个层面不应各自再写一份重复的“handoff created”事实。Handoff 后接单、人工对话、质保审核和关闭是后续 HumanReview 流程，不属于原 Agent Turn。 |
| ConversationService 持久化边界 | 最终 AGENT/SYSTEM Message 和状态变更确已提交的 message/ticket 状态。 | 单独在通用 Message 写入处记录会混入用户消息、人工消息和其他系统消息；宜用于核实提交结果，不宜独自推断 Agent Turn 成功。 |

跨边界设计需要先定：逻辑 Step 与 provider attempt 的层级、Agent Tool proposal 与真实执行的区别、Observation 失败是否能改变用户业务操作、同一 Confirmation/Handoff 的唯一事实来源，以及内容脱敏/保留的边界。当前 Agent 周期同步执行，而 Confirmation、接单/审核是后续独立请求；Trace 的生命周期和关联定义必须表达这点。

## 4. 现有 Eval / Smoke 能力

### 4.1 agent_smoke_test.py

app/scripts/agent_smoke_test.py 是 opt-in 的 PostgreSQL Seed + 真实 DeepSeek 脚本，不由默认 pytest 收集。场景 A–F 覆盖问候、最近订单、多步订单详情、质保资格、耳机排障和用户主动 Handoff。LoggingLLM 打印调用 step、消息/tool 数量、Tool Call 参数及多 Tool Call 拒绝数；LoggingRegistry 记录执行名、参数、ToolResult 成功/错误和参数校验失败。断言包含预期 Tool 名出现、问候不调用 Tool、相同 name/参数没有重复执行、Schema 参数没有失败、部分资格与知识结果检查。F 场景经公开 Conversation API 走真实 Handoff，再验证状态、Ticket、客服接单、接单后不再调用模型并关闭 Ticket。

可迁移成 Eval Case 的范围：直接回答而无需工具、订单查询与多步取数、资格解释、知识检索/排障 grounding、用户显式转人工及 Handoff 终止行为。当前断言大多是“预期 Tool 出现”的子集匹配，没有完整校验调用顺序、精确路径、每项回答断言的证据，也没有生成机器可比的 per-case summary；普通 A–E 直接建 Runtime，只有 F 覆盖完整 HTTP 交互边界。

### 4.2 deepseek_stability_test.py 与 T7.5/T7.6

app/scripts/deepseek_stability_test.py 是另一条明确 opt-in 的真实 Provider/PostgreSQL Seed 稳定性脚本，默认对场景重复 10 次。当前脚本定义 10 个场景：问候、最近订单、耳机型号、质保资格、历史售后、左耳排障、多步订单、退货政策、产品说明书、FAQ 缺失。每轮创建专用 Conversation，确认 Provider 请求前无 DB transaction，记录结果后仅清理本轮测试消息和会话；运行前后比较 Conversation/Message 总量及 Alice/Bob 活跃状态。

现有指标包括：total runs、首次成功、最终失败、LLM attempts、Runtime 接受的 Agent steps、retry 次数与恢复数、multi-tool 响应数/运行数、工具调用计数、重复执行数、无效参数、场景启发式 grounding flag，以及数据库清理前后快照。Grounding 检查是脚本内按固定场景硬编码的规则：必需工具、问候多余工具、参数校验、可能承诺不可用动作的正则、DENY 是否体现在答复、排障知识类型和固定文案。没有计时、token usage、评分置信区间、通用断言 DSL 或独立人工评分数据格式。

T7.5（2026-09-24）报告对应当时 7 个场景 × 10 次，共 70 次：67/70 首次成功；3 次多 Tool 响应出现在 182 次 LLM 请求、3/70 次运行，重试 3/3 恢复，最终失败 0；平均 2.557 个 accepted Agent step；相同 Tool/参数重复执行 0；预期 Tool 路径 69/70。报告人工抽查发现 5/10 次质保答复根据交付日期和质保月数推断基础质保期，另有排障建议超出文档的风险。原始数值见 docs/reports/t7-5-deepseek-stability-raw.summary.json，解释见 docs/reports/t7-5-deepseek-stability-2026-09-24.md。

T7.6（2026-09-26）针对质保与左耳排障，各 10 次：20/20 成功、无 retry 和 multi-tool；平均分别 3.0 与 3.1 accepted step，预期 Tool 各命中 10/10。报告记载质保 10/10 区分 ACTIVE 基础质保与因已有申请导致的 DENY；排障最终答复的具体步骤均来自新文档。原始统计见 t7-6-warranty-raw.summary.json、t7-6-left-ear-final-raw.summary.json，人工复核结论见 t7-6-grounding-2026-09-26.md。样本规模有限，属于阶段验收而非持续回归保障。

### 4.3 其他 Smoke / 测试与可复用项

- ordinary_after_sales_smoke_test.py、warranty_smoke_test.py 是真实 DeepSeek + PostgreSQL 的显式集成 Smoke，覆盖 WRITE Tool 提议、独立 Confirmation、普通售后结果及质保创建/转人工等跨层流程。它们复用 TracedLLM/TracedRegistry 记录模型输出、错误、参数、Tool 和结果，可将业务副作用前后置条件及确认状态转换整理成 Action/Confirmation Eval Case。它们会建造隔离测试数据并在 finally 中清理，清理和测试数据生命周期属于当前脚本实现，不是通用 Eval fixture 管理能力。
- tests/test_agent_runtime.py、test_conversation_interactions.py、test_handoff_control_tool.py、test_confirmations.py、test_action_confirmation.py 等使用 FakeLLM/Mock Service/SQLite，覆盖 direct answer、串行多 Tool、参数和业务错误、多 Tool 整体拒绝、一次重试、只读技术重试、max_steps、重复 guard、会话并发状态、Confirmation 冻结参数和幂等/事务边界、Handoff 终止等确定性行为。tests/test_deepseek_llm.py 用 Mock SDK 验证 Provider adapter 协议，不请求真实模型。
- 默认 pytest 因此隔离的是 Runtime、Service、协议与确定性业务契约，不是在评估模型回答质量；PostgreSQL acceptance 通过显式环境开关运行（Phase 4 报告记录 11 passed），仍是应用/数据库验收，不等于真实 LLM Eval。app/scripts/*smoke_test.py 与 deepseek_stability_test.py 明确要求显式执行，不纳入默认 pytest；真实调用需要 DeepSeek 配置和可用 Seed。
- t12-stage-acceptance-2026-09-26.md 也记录过七个只读场景、普通售后和质保真实模型链路及清理检查；Phase 4 报告进一步确认当前尚无 Agent ToolCall/LLM Trace 与完整可观测性。

可复用的长期 Eval 原料是：自然语言输入、固定用户/业务 fixture、预期能力/工具路径、结构化 Service / Tool 事实、不可违反的安全断言、允许模型表达差异的回答质量 rubric，以及多轮重复后汇总。一次性脚本中的身份查找、Seed 数据假设、临时建库/删库、控制台日志、场景专用 regex、人工抽样笔记和特定阶段报告表格，不应被直接视为通用 Eval Framework。

## 5. Phase 5 设计前的主要缺口

### Agent Observability

1. 无 Turn/Run 或 Trace 关联键，无法把一个触发 USER Message、多个 LLM 调用、Tool 调用、输出消息、Confirmation 与 Handoff 可靠串成可查询执行记录；目前只能用 conversation 和时间/sequence 做事后推测。
2. Step、provider attempt、只读 Tool 重试和 Confirmation 的业务执行边界没有统一语义。当前脚本将 accepted response 叫 agent_steps，将下一次 Provider 调用叫 retry，但没有跨实现统一约定，也未记录只读 Tool 的 retry 统计。
3. 生产没有主动采集请求数、延迟、usage、Tool 分布/成功率、Guard 命中或错误分类。Provider 和模型配置能读到，但真实响应元数据被丢弃。
4. AgentRuntime 根因到 API 错误的映射会归并成通用 503；没有稳定的 root cause telemetry。Tool 业务错误 code 留在临时 ToolResult 中，没有持久观测记录。
5. 当前可采集内容包含 USER Prompt、模型答案、业务 Tool 参数/数据、Knowledge 正文及 DeepSeek tool-call reasoning。设计必须明确脱敏、哪些内容可存、访问范围和保留时间；不应把测试 JSONL 的原始保存方式默认扩大为生产策略。

### Agent Evaluation

1. 没有正式的 Case/Fixture/版本化数据集表示，也没有场景与 Prompt、Tool Schema、知识文档、模型版本的可追溯绑定。当前脚本输入和检查散落在 Python 字典、正则、报告及人工笔记中。
2. 预期 Tool 路径与回答质量的证据关联较弱。多数断言是 Tool 名必须出现或关键短语存在，不能系统表示“具体断言由哪个 Service/Knowledge 结果支持”，也不能区分必要的路径变化与有害偏离。
3. Grounding/安全评估目前主要是有限硬编码规则和人工抽查；无统一 rubrics、评分器版本、人工裁决记录、误判检查或边界样例集。自然语言所有断言不能由现有确定性测试完全覆盖。
4. 真实模型结果有方差。少量 run 的成功率无法稳定成为上线阈值；报告明确指出 T7.5/T7.6 样本不足以估计未来 multi-tool、重试或失败概率。当前没有基线差异判读、阈值策略或多模型/配置对照。

### Regression Evaluation

1. 无固定、版本化且可重置的评测数据快照；Stability 绑定命名 Seed User 和当前 PostgreSQL 状态，数据调整可能改变工具结果和期望回答。
2. Eval Runner 没有 fixture 隔离、并行安全、失败清理恢复、重跑标识、产物归档/查询接口。稳定性脚本会先要求空闲 Seed 并直接清理本轮数据，不能自然地作为并行 CI job。
3. Smoke 与 pytest 的环境、成本和可信范围不同：pytest 是 fake/mock 的确定性门禁，真实模型 Smoke 是人工 opt-in 的验收工具。缺少可重复区分 PR 快速回归与定期真实 Provider Eval 的执行/报告约定。
4. Prompt、Provider 配置和知识库随代码变更，但历史 Eval 报告只记录部分版本/环境标签；没有统一的运行清单保证复跑时可比较同一模型、数据、Prompt 和工具契约。

## 6. 对后续设计文档的输入清单

设计阶段应逐项给出定义或取舍：

- **质量目标**：Phase 5 衡量哪些用户可见质量/安全目标；哪些由确定性业务测试负责，哪些需要真实模型评估；失败门槛和人工复核边界是什么。
- **执行边界**：一次 Conversation Interaction、Agent Turn、逻辑 LLM Step、Provider attempt、Tool validation/execution、Confirmation execution、Handoff 与 HumanReview 各自的起止和成功含义。
- **因果关联**：如何区分 Agent 提议、用户确认、业务执行成功/失败和后续人工处理；如何关联 conversation_id、触发 message、输出 message、Confirmation、Ticket 与执行尝试。
- **采集范围**：prompt/回答/参数/ToolResult/reasoning 是否保留原文，或只保留摘要/哈希/结构字段；脱敏、访问、保留期限及采集失败行为。
- **指标口径**：accepted Agent steps、Provider requests/retries、Tool attempts/retries、确认提议/执行、final failure、错误分类、latency 与 token usage 的定义和分母。
- **Provider 能力**：DeepSeek 实际响应可提供哪些 model/request ID/usage 字段；归一化边界需保留哪些通用信息；无 usage 的场景如何表示未知而非 0。
- **Trace 插桩分工**：Interaction、Runtime、LLM adapter、Tool dispatch、Confirmation、Handoff 分层各自拥有的唯一事实，避免相同模型请求、Tool 调用或 Handoff 被重复计数。
- **Eval 数据与断言**：固定用户/订单/售后/知识 fixture 的来源与重置，case/schema/Prompt/知识版本绑定，Tool 路径约束，结构化证据 Grounding，回答 rubric 与安全断言如何表达。
- **回归策略**：Fake pytest、隔离真实模型 Eval、PostgreSQL acceptance 的职责、运行频率/触发条件、重复次数、历史基线比较、模型/Prompt 更新时的版本记录。
- **副作用隔离**：真实 Eval 如何验证 WRITE/Confirmation/Handoff 而不误操作长期数据；提议质量和确认后执行业务正确性分别由哪些自动化保障。
- **可恢复性与归档**：运行失败、进程中断、事务回滚、部分产物写入、测试 fixture 清理失败时如何标记与定位；原始 Trace/Eval 产物保存和查询边界。

上述内容是 phase5-agent-quality.md 的质量范围输入、agent-observability-design.md 的 Trace 边界输入，以及 agent-evaluation-design.md 的 Case、指标、数据隔离和回归输入。本报告不提出数据库 Schema 或实现改动。
