# Phase 3 实现任务书：Human Handoff & Review

本文将 `docs/architecture/human-review-design.md` 拆分为第三阶段可逐项实现、逐项验收的任务。

第二阶段已经冻结。Phase 3 只围绕“人工真正接住 Handoff 并完成最小人工质保审核闭环”展开，不借机重构 Agent Runtime、Confirmation、现有自动售后规则或 Knowledge 系统。

---

## 0. Phase 3 总目标

完成以下端到端闭环：

```text
用户
→ Agent
→ 必要时 Confirmation
→ Handoff
→ 客服看到待处理工单
→ 客服接受
→ HUMAN 对话
→ 必要时人工核实质保资格
→ 必要时人工决定 REPAIR / REPLACEMENT / REJECTED
→ 告知用户
→ 关闭 Handoff / Conversation
```

完成后应满足：

- Agent 与人工身份、权限、职责明确分离；
- 用户无法伪造 HUMAN 操作；
- 同一个 Handoff 只能被一个客服接管；
- 自动资格规则不因人工流程而放宽；
- `MANUAL_REVIEW` 有明确人工处理路径；
- 人工审核决定与真实维修/换新履约分离；
- Conversation、HandoffTicket、AfterSalesCase 生命周期独立；
- 跨对象写入具备事务一致性；
- Agent 可以通过受控 CONTROL Tool 完成通用转人工。

---

# T13 人工身份与 Handoff 数据模型基础

## 目标

建立后续人工接口所需的最小可信身份和数据模型基础。

## 实现内容

### 1. 新增 SupportAgent

新增最小实体：

```text
SupportAgent
- id
- name
```

只实现当前阶段需要的字段，不增加客服组、角色、班次、SLA、技能组等。

补充：

- ORM Model；
- Repository；
- 最小查询 Service 或身份解析所需能力；
- Seed 中至少增加 2 个 SupportAgent，便于权限和并发测试。

### 2. 扩展 HandoffTicket

增加：

```text
support_agent_id
resolution_summary
```

约束：

- `support_agent_id` 初始 nullable；
- Ticket 接受后必须绑定客服；
- `resolution_summary` 在 Ticket 关闭前必须提供非空业务摘要。

### 3. 数据库初始化兼容

项目当前没有 Alembic，因此继续遵守现有数据库初始化/兼容方式。

必须保证：

- 新数据库可正常 `init_db`；
- 已有开发数据库可按当前项目既有兼容策略升级；
- PostgreSQL 16 验证通过。

## 测试

至少覆盖：

- SupportAgent 可正常创建/查询；
- HandoffTicket 可关联 SupportAgent；
- 非法 SupportAgent 外键不能形成有效人工接管状态；
- Seed 可重复初始化；
- SQLite 默认测试与 PostgreSQL 专项测试均不被破坏。

## 文档

同步更新：

- `docs/architecture/data-model.md`
- `docs/product/SERVICE_CONTRACTS.md`
- 必要时 README 当前数据模型说明。

## 本任务不做

- 人工 REST API；
- Handoff accept；
- HUMAN Message；
- 质保审核；
- Agent CONTROL Tool。

## 验收标准

完成后只要求“数据模型和客服身份已经存在”，不要求人工业务闭环可用。

---

# T14 HumanReviewService 基础读取与接单

依赖：T13。

## 目标

让真实客服身份能够查看 Handoff 并安全接受一个待处理 Ticket。

## 实现内容

### 1. 开发期客服身份

增加人工侧身份解析：

```text
X-Support-Agent-Id
```

要求：

- Header 不存在 → 拒绝；
- ID 不存在 → 拒绝；
- 用户侧 `X-User-Id` 不能替代客服身份；
- 人工 API 不从请求 Body 接受可信 `support_agent_id`。

### 2. 新增 HumanReviewService

先实现：

```text
list_handoffs(...)
get_handoff(ticket_id, support_agent_id)
accept_handoff(ticket_id, support_agent_id)
```

### 3. Handoff 查询

人工至少可以查看：

- Ticket 基础字段；
- reason / summary；
- Conversation 状态；
- assignee；
- related_order_item；
- related_after_sales_case；
- Conversation Message 历史；
- 必要的订单商品信息。

读取必须通过 Service / Repository 边界完成，API 不直接查询 ORM。

### 4. 接单

只允许：

```text
Ticket = PENDING
Conversation = HANDOFF_PENDING
support_agent_id = null
```

转换为：

```text
Ticket = PROCESSING
Conversation = HUMAN_ACTIVE
support_agent_id = 当前客服
accepted_at = now
```

必须在一个事务中完成。

### 5. 并发保护

两个客服同时接受同一 Ticket，只允许一个成功。

PostgreSQL 下必须有真实并发/锁验收，而不能只依赖普通单元测试。

## API

最小实现：

```text
GET  /support/handoffs
GET  /support/handoffs/{ticket_id}
POST /support/handoffs/{ticket_id}/accept
```

## 测试

至少覆盖：

- 无客服身份；
- 不存在的客服；
- PENDING Ticket 可接受；
- 接受后 Conversation 进入 HUMAN_ACTIVE；
- assignee 正确写入；
- 同一客服不能重复 accept；
- 其他客服不能二次 accept；
- PostgreSQL 并发 accept 只有一个成功；
- 查询结果不会暴露无关用户资源。

## 本任务不做

- 人工发消息；
- 人工审核质保；
- 关闭 Handoff；
- Agent request_handoff Tool。

---

# T15 HUMAN 消息闭环

依赖：T14。

## 目标

让已接管 Ticket 的客服能够在原 Conversation 中与用户继续交流。

## 实现内容

HumanReviewService 增加：

```text
list_conversation_messages(ticket_id, support_agent_id)
add_human_message(ticket_id, support_agent_id, content)
```

人工发送消息前必须满足：

```text
Ticket.status == PROCESSING
Conversation.status == HUMAN_ACTIVE
Ticket.support_agent_id == 当前客服
```

实际 Message 写入继续调用：

```text
ConversationService.add_human_message()
```

不得在 API 或 HumanReviewService 中复制 Message sequence/state 规则。

用户在 `HUMAN_ACTIVE` 下继续发送 USER Message 时：

- Message 正常保存；
- 不调用 AgentRuntime；
- 不生成 Agent 回复。

## API

```text
GET  /support/handoffs/{ticket_id}/messages
POST /support/handoffs/{ticket_id}/messages
```

## 测试

至少覆盖：

- assignee 可以发 HUMAN Message；
- 非 assignee 不能发；
- PENDING Ticket 不能发；
- CLOSED Ticket 不能发；
- 空消息被拒绝；
- Message 顺序正确；
- 用户在 HUMAN_ACTIVE 发消息后 Agent 不运行；
- 用户端读取历史时能看到 HUMAN Message。

## 本任务不做

- WebSocket；
- SSE；
- 消息已读；
- typing indicator；
- 客服在线状态；
- 异步消息队列。

---

# T16 已存在质保申请的人工审核

依赖：T15。

## 目标

完成自动资格 `ALLOW` 后已经创建的 `WARRANTY_SERVICE / PENDING` 的人工最终业务决定。

## 实现内容

HumanReviewService 增加：

```text
approve_warranty_case(
    ticket_id,
    support_agent_id,
    resolution,
    review_note
)

reject_warranty_case(
    ticket_id,
    support_agent_id,
    review_note
)
```

### 批准

仅接受：

```text
resolution = REPAIR | REPLACEMENT
```

状态转换：

```text
PENDING / null
→ PROCESSING / REPAIR
```

或：

```text
PENDING / null
→ PROCESSING / REPLACEMENT
```

### 拒绝

状态转换：

```text
PENDING / null
→ REJECTED / null
```

### 前置条件

必须同时满足：

```text
Ticket = PROCESSING
Conversation = HUMAN_ACTIVE
当前客服 = Ticket.assignee
Ticket.related_after_sales_case_id == case.id
case.type == WARRANTY_SERVICE
case.status == PENDING
```

`review_note` 必须非空。

审核结果需要形成持久、可阅读的 Conversation 记录，不能只存在 HTTP 响应中。可以通过 Human Review 流程追加 SYSTEM Message；不要因此新增完整 ReviewRecord 审批系统。

## API

```text
POST /support/handoffs/{ticket_id}/warranty/approve
POST /support/handoffs/{ticket_id}/warranty/reject
```

## 事务

必须锁定 Case，保证并发审核只能产生一个最终决定。

## 测试

至少覆盖：

- REPAIR 成功；
- REPLACEMENT 成功；
- REJECTED 成功；
- review_note 为空拒绝；
- 非 assignee 拒绝；
- 非 WARRANTY_SERVICE 拒绝；
- 非 PENDING Case 拒绝；
- 重复 approve 拒绝；
- approve/reject 并发只有一个成功；
- Human Review 不产生 `COMPLETED`；
- 审核结果形成持久 Conversation 记录。

## 本任务不做

- 实际维修；
- 实际换新；
- AfterSalesCase COMPLETED；
- 多次复核；
- 申诉；
- 多级审批。

---

# T17 MANUAL_REVIEW 人工资格裁决

依赖：T16。

## 目标

补齐自动规则无法判断基础质保资格时的人工路径。

## 核心规则

自动路径保持不变：

```text
AfterSalesService.create_warranty_case()
只接受自动 eligibility == ALLOW
```

禁止为了本任务放宽现有方法。

人工裁决使用独立 Human Review 工作流。

## 17.1 人工核实通过

增加：

```text
approve_manual_warranty_eligibility(...)
```

前置条件：

```text
Ticket.status == PROCESSING
Conversation.status == HUMAN_ACTIVE
Ticket.reason == MANUAL_REVIEW
Ticket.support_agent_id == 当前客服
Ticket.related_order_item_id != null
Ticket.related_after_sales_case_id == null
关联订单商品属于 Conversation 用户
当前订单商品不存在有效 AfterSalesCase
```

结果：

```text
创建 WARRANTY_SERVICE
status = PENDING
warranty_resolution = null

→ ticket.related_after_sales_case_id = new_case.id
```

Case 创建与 Ticket 回填必须在同一外层事务中完成。

该人工创建路径必须明确绕开“自动资格必须 ALLOW”的入口，但仍必须复用：

- 所有权检查；
- 重复申请约束；
- AfterSalesCase 基础字段约束。

不得简单给 `create_warranty_case()` 增加 `force=True` 一类参数。

## 17.2 人工核实不通过

增加终止性操作：

```text
reject_manual_warranty_eligibility(...)
```

语义：

```text
不创建 AfterSalesCase
→ 记录人工核实理由
→ resolution_summary = 人工核实结果
→ HandoffTicket = CLOSED
→ Conversation = CLOSED
```

这是终止性人工裁决。

客服若需要先向用户解释，应在调用该操作前通过 HUMAN Message 完成沟通。

这样避免出现：

```text
人工已经拒绝
但 Ticket 仍然 PROCESSING
随后又能 approve
```

的无状态歧义。

## API

```text
POST /support/handoffs/{ticket_id}/manual-warranty/approve
POST /support/handoffs/{ticket_id}/manual-warranty/reject
```

## 测试

至少覆盖：

- MANUAL_REVIEW approve 创建一条 WARRANTY_SERVICE；
- 新 Case 为 PENDING/null；
- Ticket 正确关联新 Case；
- approve 后继续可执行 T16 的 REPAIR / REPLACEMENT / REJECT；
- manual reject 不创建 Case；
- manual reject 同时关闭 Ticket/Conversation；
- manual reject 后不能再次 approve；
- 非 MANUAL_REVIEW Ticket 不能调用；
- 非 assignee 不能调用；
- 无 related_order_item 拒绝；
- 跨用户资源拒绝；
- 已有有效 Case 时拒绝；
- 并发 approve 只能创建一条 Case；
- Case 创建失败时 Ticket 不得被部分更新。

---

# T18 Handoff 关闭与生命周期约束

依赖：T17。

## 目标

实现统一、可解释的人工任务关闭语义。

## 实现内容

HumanReviewService 增加：

```text
close_handoff(
    ticket_id,
    support_agent_id,
    resolution_summary
)
```

要求：

```text
Ticket = PROCESSING
Conversation = HUMAN_ACTIVE
当前客服 = assignee
resolution_summary 非空
```

转换：

```text
Ticket → CLOSED
Conversation → CLOSED
```

同一事务完成。

### 允许关闭

普通咨询 / 用户主动人工：

```text
无 AfterSalesCase
→ 可以关闭
```

人工审核后的质保：

```text
PROCESSING / REPAIR
PROCESSING / REPLACEMENT
REJECTED / null
→ 可以关闭
```

### 禁止关闭

如果关联：

```text
WARRANTY_SERVICE / PENDING / null
```

必须拒绝关闭。

避免正式质保申请仍等待人工判断，但客服任务已经结束。

### 生命周期独立

关闭不能修改：

```text
AfterSalesCase.PROCESSING
→ COMPLETED
```

以下结果必须合法：

```text
Conversation = CLOSED
HandoffTicket = CLOSED
AfterSalesCase = PROCESSING
WarrantyResolution = REPAIR | REPLACEMENT
```

## API

```text
POST /support/handoffs/{ticket_id}/close
```

## 测试

至少覆盖：

- 普通无 Case Handoff 可关闭；
- PROCESSING/REPAIR 可关闭；
- PROCESSING/REPLACEMENT 可关闭；
- REJECTED 可关闭；
- PENDING WARRANTY_SERVICE 不可关闭；
- 非 assignee 不可关闭；
- resolution_summary 为空不可关闭；
- Ticket 与 Conversation 同事务关闭；
- AfterSalesCase 状态不被 close 修改。

---

# T19 通用 request_handoff CONTROL Tool

依赖：T18。

## 目标

补齐非质保场景的 Agent → Human 转人工能力。

## 实现内容

新增注册 Tool：

```text
request_handoff
type = CONTROL
terminal_on_success = true
```

LLM 可选择的业务原因仅允许：

```text
USER_REQUEST
KNOWLEDGE_INSUFFICIENT
AGENT_CANNOT_RESOLVE
```

以下内部原因不应由 LLM 自由选择：

```text
TOOL_FAILURE
SYSTEM_ERROR
```

它们由 Runtime / 系统错误处理路径决定。

### Tool 参数

只允许 LLM 提供完成 Handoff 所需的有限业务字段。

以下可信字段继续由 ToolContext 注入，不允许模型传入：

```text
user_id
conversation_id
```

如需关联 order_item/case，必须经 Service 验证与 Conversation 用户一致。

### Runtime

当前 Runtime 对 CONTROL Tool 全部拒绝。

本任务只增加“经过注册且受允许的 terminal Handoff CONTROL Tool”执行路径，不建设通用 Workflow Engine。

Handoff 成功后：

```text
Conversation = HANDOFF_PENDING
→ 持久化 SYSTEM Message
→ 当前 Agent Turn 终止
```

只有 HandoffTicket 实际创建成功后才能向用户表达“已转人工”。

## Pending Confirmation 清理

进入 Handoff 前，如果 Conversation 存在：

```text
ConfirmationRequest.PENDING
```

必须在同一受控事务中：

```text
PENDING → CANCELLED
→ 创建 HandoffTicket
→ Conversation → HANDOFF_PENDING
```

不得留下仍可执行的旧 Confirmation。

这一规则应收敛到统一 Handoff 工作流，不只服务 CONTROL Tool。

## Prompt

只做最小必要更新：

- 用户明确要求人工时可以调用 `request_handoff`；
- 知识不足/无法可靠处理时可受控转人工；
- 未收到成功 ToolResult 前不能声称已经转人工。

不要把业务权限或确定性规则写进 Prompt。

## 测试

至少覆盖：

- “转人工”成功创建 Ticket；
- USER_REQUEST reason 正确；
- KNOWLEDGE_INSUFFICIENT；
- AGENT_CANNOT_RESOLVE；
- Handoff 成功后 Agent Loop 立即结束；
- Tool 失败时不声称转人工成功；
- LLM 不能传可信 user_id/conversation_id；
- CONTROL Tool 不能任意执行其他控制动作；
- 旧 PENDING Confirmation 被 CANCELLED；
- Handoff/Confirmation 清理事务失败时整体回滚；
- Handoff 后 USER Message 不再触发 Agent。

---

# T20 Phase 3 端到端与 PostgreSQL 验收

依赖：T13-T19 全部完成。

## 目标

不再增加新业务能力，只验证第三阶段完整闭环。

## 必测场景

### S9 用户主动要求人工

```text
用户请求人工
→ Agent request_handoff
→ HANDOFF_PENDING
→ SupportAgent accept
→ HUMAN_ACTIVE
→ USER/HUMAN 对话
→ close
```

### 自动资格 ALLOW 的质保

```text
Agent
→ WARRANTY_SERVICE confirmation
→ Case PENDING
→ Handoff
→ SupportAgent accept
→ REPAIR 或 REPLACEMENT / REJECTED
→ close
```

### MANUAL_REVIEW 通过

```text
MANUAL_REVIEW
→ Handoff
→ accept
→ manual approve
→ 创建 PENDING Warranty Case
→ warranty approve/reject
→ close
```

### MANUAL_REVIEW 不通过

```text
MANUAL_REVIEW
→ Handoff
→ accept
→ HUMAN 解释
→ manual reject
→ 无 AfterSalesCase
→ Ticket/Conversation CLOSED
```

### 权限与并发

必须真实验证：

- 两客服争抢一个 Ticket；
- 非 assignee 发消息；
- 非 assignee 审核；
- 跨用户资源关联；
- 重复人工创建 warranty；
- 重复审核；
- PENDING Warranty 强行 close；
- PENDING Confirmation + Handoff 的原子处理。

## PostgreSQL

关键状态转换、锁和唯一约束必须在 PostgreSQL 16 下执行专项验收。

不能只以 SQLite 测试通过作为 Phase 3 完成依据。

## 回归

必须保证第二阶段原有：

- Read-only Agent；
- ordinary after-sales confirmation；
- warranty ALLOW confirmation；
- warranty workflow；
- Fake LLM 默认测试；
- DeepSeek Provider；
- PostgreSQL acceptance；

全部继续通过。

## 真实模型 Smoke

保留 Fake LLM 为默认测试。

显式 Smoke 至少验证：

- 用户明确要求人工；
- Agent 创建真实 Handoff；
- 后续人工 accept；
- Handoff 后 Agent 不再回复。

无需把人工所有分支都依赖真实 LLM。

---

# T21 Phase 3 文档收口与阶段冻结

依赖：T20。

## 目标

让仓库文档只描述已经实现的能力，并形成第三阶段正式验收记录。

## 更新文档

至少检查并同步：

- `README.md`
- `AGENTS.md`
- `docs/product/requirements.md`
- `docs/product/SCENARIOS.md`
- `docs/architecture/architecture.md`
- `docs/architecture/data-model.md`
- `docs/architecture/data-flow.md`
- `docs/product/SERVICE_CONTRACTS.md`
- `docs/product/BUSINESS_RULES.md`
- `docs/architecture/agent-runtime-design.md`
- `docs/architecture/tool-system-design.md`
- `docs/architecture/human-review-design.md`

要求：

- 已实现内容写成当前能力；
- 尚未实现内容继续明确为未来工作；
- 不把真实履约写成已实现；
- 不把开发 Header 身份写成生产认证；
- 不把最小人工 API 写成完整客服平台。

## 阶段报告

新增类似：

```text
docs/reports/t21-phase3-acceptance-YYYY-MM-DD.md
```

报告至少包含：

- 默认 pytest 结果；
- PostgreSQL acceptance；
- 关键并发测试；
- 真实模型 Smoke；
- 四条端到端场景；
- 当前已知限制；
- 是否允许冻结 Phase 3。

## Phase 3 冻结标准

满足以下条件才可冻结：

```text
1. 用户能被 Agent 安全转人工；
2. 客服有独立身份；
3. Handoff 能被唯一客服接管；
4. USER/HUMAN 能继续同一 Conversation；
5. ALLOW Warranty 能被人工 REPAIR / REPLACEMENT / REJECT；
6. MANUAL_REVIEW 能被人工明确通过或终止拒绝；
7. 关闭 Handoff 不会伪造售后履约完成；
8. 用户/客服权限边界有测试；
9. PostgreSQL 并发和事务通过；
10. 第二阶段能力无回归。
```

---

# 推荐执行顺序

严格按以下顺序推进：

```text
T13 数据模型和客服身份
 ↓
T14 人工查询 + 接单
 ↓
T15 HUMAN 对话
 ↓
T16 已存在 Warranty 的人工审核
 ↓
T17 MANUAL_REVIEW 人工裁决
 ↓
T18 Handoff 关闭
 ↓
T19 通用 request_handoff CONTROL Tool
 ↓
T20 端到端 / PostgreSQL 验收
 ↓
T21 文档收口 / Phase 3 冻结
```

不要把 T19 提前到人工接收端完成之前。

原因是：如果 Agent 已经可以在更多场景创建 Handoff，但人工侧尚不能真正接单和处理，只会扩大“系统能转出、却没有接收端”的半成品范围。

---

# Phase 3 明确不做

整个阶段禁止顺手扩展：

- 完整客服前端；
- WebSocket / SSE；
- 客服自动分配；
- SLA；
- 客服团队/技能组；
- 复杂 RBAC；
- 多级审核；
- Appeal / ReviewRecord 系统；
- 真实退款；
- 真实维修；
- 换新物流；
- AfterSalesCase COMPLETED 履约；
- RAG / Vector DB；
- Agent 长期 Memory；
- Multi-Agent；
- ToolCall / AgentRun 全量持久化；
- 通用 Workflow Engine。

这些内容只有在 Phase 3 冻结后重新评估是否值得进入下一阶段。
