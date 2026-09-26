# Human Review 设计

本文定义 Afterflow 第三阶段的人工接管与人工审核设计。

第二阶段已冻结：Conversation Core、Agent Runtime、只读 Tool、普通售后确认写入、质保确认后创建申请并转人工均已实现。本阶段从已经存在的 `HandoffTicket` 开始补齐“人工真正接住问题”的后半段，不重做现有 Agent、Confirmation 和确定性售后规则。

---

## 1. 阶段目标

第三阶段需要完成以下闭环：

```text
用户
→ Agent
→ Tool / Knowledge
→ 必要时 Confirmation
→ 售后申请 / Handoff
→ 人工客服接受
→ HUMAN 对话
→ 必要的人工质保核实 / 审核
→ 告知用户处理结果
→ 关闭 Handoff / Conversation
```

本阶段的核心目标不是建设完整客服平台，而是提供一个最小、可信、可测试的人机协同售后闭环。

---

## 2. 当前基线

第二阶段已经实现：

- `Conversation`、`Message`、`HandoffTicket`、`ConfirmationRequest`；
- `ConversationService`、`HandoffService`、`ConfirmationService`；
- `AgentRuntime`、`ContextBuilder`、`ToolRegistry`；
- 七个 READ_ONLY Tool；
- `create_self_service_case`；
- `submit_warranty_service`；
- DeepSeek Provider；
- 普通售后确认执行；
- 质保 `ALLOW` 时创建 `WARRANTY_SERVICE` 并 Handoff；
- 质保 `MANUAL_REVIEW` 时只 Handoff、不创建 `AfterSalesCase`；
- Handoff 后 Agent 停止自动处理。

当前已经存在但尚未形成真实人工业务入口的能力：

```text
HandoffService.accept_handoff()
HandoffService.close_handoff()
ConversationService.add_human_message()
ConversationStatus.HUMAN_ACTIVE
MessageSenderType.HUMAN
AfterSalesStatus.PROCESSING / REJECTED / COMPLETED
WarrantyResolution.REPAIR / REPLACEMENT
```

当前缺失：

- 人工客服身份；
- 人工待处理队列；
- 人工接单 API；
- HUMAN Message 的可信 HTTP 入口；
- 人工质保资格核实；
- 人工质保审核；
- 人工处理结果记录；
- 通用 Agent Handoff Tool。

---

## 3. 核心设计原则

### 3.1 Agent 与人工职责分离

Agent 负责：

- 理解用户诉求；
- 查询订单、商品、售后和 Knowledge；
- 执行确定性资格查询；
- 基础故障排查；
- 提议普通售后和质保申请；
- 在无法可靠继续时请求 Handoff。

人工客服负责：

- 接管 Handoff；
- 查看已有上下文；
- 与用户继续沟通；
- 核实自动规则无法判断的事实；
- 对质保申请作人工业务决定；
- 记录处理结果；
- 结束本次人工客服会话。

人工接管后，不再把同一问题重新交回 Agent 做业务决策。

### 3.2 自动规则与人工裁决分离

现有：

```text
AfterSalesService.create_warranty_case()
```

继续保持原契约：

```text
只有 check_eligibility(WARRANTY_SERVICE) == ALLOW
才允许自动路径创建 WARRANTY_SERVICE
```

不得为了支持人工审核而修改为：

```text
ALLOW 或 MANUAL_REVIEW 都可以创建
```

`MANUAL_REVIEW` 的人工通过属于独立的授权路径，由 Human Review 工作流完成。

### 3.3 人工审核决定不等于真实履约完成

当前项目不实现：

- 实际退款；
- 物流退回；
- 真实维修；
- 换新发货；
- 品牌维修系统。

因此人工审核通过后只表示：

```text
已经决定进入维修 / 换新处理
```

不表示：

```text
维修 / 换新已经实际完成
```

### 3.4 Conversation、HandoffTicket、AfterSalesCase 生命周期独立

三个对象继续保持不同语义：

```text
Conversation
= 本次客服交互是否结束

HandoffTicket
= 本次人工客服任务是否结束

AfterSalesCase
= 售后业务是否完成
```

因此以下状态合法：

```text
Conversation = CLOSED
HandoffTicket = CLOSED
AfterSalesCase = PROCESSING
```

表示客服已经完成审核和沟通，但真实维修或换新履约仍在后续处理中。

---

## 4. 人工客服身份

新增最小实体：

```text
SupportAgent
```

第一阶段只需要：

| 字段 | 约束 |
|---|---|
| `id` | Integer PK |
| `name` | 非空 String |

暂不增加：

- 客服组；
- 角色矩阵；
- 权限表；
- 班次；
- 技能组；
- SLA；
- 管理员层级。

开发阶段人工接口使用：

```text
X-Support-Agent-Id
```

作为临时可信身份入口，与当前用户侧 `X-User-Id` 类似。它不是生产认证方案。

用户身份与客服身份必须分离。普通用户不能通过用户 API 伪造 HUMAN Message，也不能调用人工审核接口。

---

## 5. HandoffTicket 扩展

现有 `HandoffTicket` 增加：

| 字段 | 约束 |
|---|---|
| `support_agent_id` | nullable FK `support_agents.id`，接受后非空 |
| `resolution_summary` | nullable Text，关闭时必须非空 |

继续保留：

```text
status
reason
summary
related_order_item_id
related_after_sales_case_id
created_at
accepted_at
closed_at
```

语义：

```text
summary
= Handoff 创建时交给人工的上下文摘要

resolution_summary
= 人工结束本次任务时记录的最终处理摘要
```

不使用 `summary` 同时承担开始上下文和最终结果。

---

## 6. Handoff 状态机

保持已有状态机：

```text
PENDING
→ PROCESSING
→ CLOSED
```

对应 Conversation：

```text
HANDOFF_PENDING
→ HUMAN_ACTIVE
→ CLOSED
```

### 6.1 接受 Handoff

人工接受时：

```text
HandoffTicket.PENDING
Conversation.HANDOFF_PENDING
support_agent_id = null
```

转换为：

```text
HandoffTicket.PROCESSING
Conversation.HUMAN_ACTIVE
support_agent_id = 当前 SupportAgent
accepted_at = now
```

同一事务完成。

只有一个客服能够成功接受同一个 Ticket。

已被接受的 Ticket 不能被其他客服再次接受。

### 6.2 关闭 Handoff

只允许：

```text
HandoffTicket.PROCESSING
+
Conversation.HUMAN_ACTIVE
+
当前客服 == support_agent_id
```

关闭时必须提供非空：

```text
resolution_summary
```

转换：

```text
HandoffTicket.CLOSED
Conversation.CLOSED
closed_at = now
```

关闭 Handoff 不自动把关联的 `AfterSalesCase` 修改为 `COMPLETED`。

---

## 7. 人工会话

人工接受 Handoff 后，Conversation 进入：

```text
HUMAN_ACTIVE
```

此时：

- USER 可以继续发送消息；
- HUMAN 可以发送消息；
- AGENT 不再运行；
- 普通用户不能伪造 HUMAN Message。

人工消息必须经过人工侧受控入口：

```text
SupportAgent
→ HumanReviewService
→ ConversationService.add_human_message()
```

不能直接由 HTTP Controller 修改 Message ORM。

发送 HUMAN Message 前必须检查：

```text
Conversation == HUMAN_ACTIVE
HandoffTicket == PROCESSING
HandoffTicket.support_agent_id == 当前客服
```

---

## 8. 人工工作台最小读取能力

第三阶段后端只需要支持最小人工工作台，不实现完整客服平台。

人工至少需要查询：

### 8.1 待处理 Handoff 列表

主要展示：

```text
ticket_id
status
reason
created_at
conversation_id
summary
related_order_item_id
related_after_sales_case_id
support_agent
```

### 8.2 Handoff 详情

需要能查看：

- Ticket 信息；
- Conversation 状态；
- Conversation 全部用户可见 Message；
- 关联订单商品；
- 关联售后申请；
- Handoff summary；
- 当前 assignee。

人工不能直接访问 ORM 或 Repository，由 Service 返回需要的数据。

第一阶段不做复杂搜索、客服分组、优先级排序和 SLA 队列。

---

## 9. 质保人工审核模型

### 9.1 自动资格 ALLOW

现有路径保持：

```text
check_eligibility(WARRANTY_SERVICE)
→ ALLOW
→ 用户独立 Confirmation
→ 创建 WARRANTY_SERVICE / PENDING / warranty_resolution=null
→ 创建 HandoffTicket
→ HANDOFF_PENDING
```

人工接受后：

```text
WARRANTY_SERVICE / PENDING / null
↓
人工审核
```

可产生：

```text
批准维修
→ status = PROCESSING
→ warranty_resolution = REPAIR
```

或：

```text
批准换新
→ status = PROCESSING
→ warranty_resolution = REPLACEMENT
```

或：

```text
审核拒绝
→ status = REJECTED
→ warranty_resolution = null
```

### 9.2 PROCESSING 的语义

```text
PROCESSING + REPAIR
```

表示：

> 人工已经审核并决定进入维修处理。

```text
PROCESSING + REPLACEMENT
```

表示：

> 人工已经审核并决定进入换新处理。

它们都不代表真实履约完成。

### 9.3 COMPLETED 的语义

```text
COMPLETED
```

仅用于：

> 实际退款、维修、换新等售后履约已经完成。

由于第三阶段不实现真实履约，Human Review API 不应主动把质保单改为 `COMPLETED`。

---

## 10. MANUAL_REVIEW 处理

这是第三阶段必须明确支持的特殊路径。

当前自动路径：

```text
check_eligibility(WARRANTY_SERVICE)
→ MANUAL_REVIEW
→ 不创建 AfterSalesCase
→ 创建 HandoffTicket
```

人工接受后核实缺失事实。

### 10.1 人工核实不通过

例如：

- 有效凭证表明已经超过质保期限；
- 订单事实无法支持该商品进入质保流程；
- 人工核实发现当前请求不具备基础申请资格。

该操作定义为终止性人工裁决。客服如需进一步解释，应先通过 HUMAN Message 与用户沟通，再提交核实不通过操作。

结果：

```text
不创建 AfterSalesCase
→ 记录人工核实理由
→ resolution_summary = 人工核实结果
→ HandoffTicket = CLOSED
→ Conversation = CLOSED
```

关闭操作与人工核实不通过应作为一个受控事务完成，避免出现“已经人工拒绝，但 Ticket 仍处于 PROCESSING，之后又可以被 approve”的无状态歧义。

这里不创建：

```text
WARRANTY_SERVICE / REJECTED
```

因为此前尚未正式建立质保申请，仅完成基础资格核实。

### 10.2 人工核实通过

人工可以直接创建：

```text
WARRANTY_SERVICE
status = PENDING
warranty_resolution = null
```

然后继续进入正常人工质保审核：

```text
PENDING / null
↓
PROCESSING / REPAIR
或
PROCESSING / REPLACEMENT
或
REJECTED / null
```

用户不需要重新返回 Agent，也不需要重新发起 Conversation。

### 10.3 人工创建路径必须独立

不得放宽现有：

```text
AfterSalesService.create_warranty_case()
```

建议由新的 Human Review 业务入口完成，例如概念上：

```text
HumanReviewService.approve_manual_warranty_eligibility(...)
```

该入口必须检查：

```text
Ticket.status == PROCESSING
Conversation.status == HUMAN_ACTIVE
Ticket.reason == MANUAL_REVIEW
Ticket.support_agent_id == 当前客服
Ticket.related_order_item_id != null
当前订单商品属于该 Conversation 用户
不存在有效 AfterSalesCase
```

然后在同一事务中：

```text
创建 WARRANTY_SERVICE / PENDING / null
→ 更新 ticket.related_after_sales_case_id
```

这是一条明确的人工授权路径，不复用或篡改自动资格结论。

---

## 11. 人工质保审核操作

对已经存在的 `WARRANTY_SERVICE / PENDING`，Human Review 提供两类确定性动作。

### 11.1 批准

输入：

```text
resolution = REPAIR | REPLACEMENT
review_note
```

前置条件：

```text
Conversation == HUMAN_ACTIVE
Ticket == PROCESSING
当前客服 == assignee
Ticket.related_after_sales_case_id == case.id
case.type == WARRANTY_SERVICE
case.status == PENDING
```

结果：

```text
case.status = PROCESSING
case.warranty_resolution = resolution
```

### 11.2 拒绝

输入：

```text
review_note
```

同样要求当前客服已经接管该 Handoff。

结果：

```text
case.status = REJECTED
case.warranty_resolution = null
```

### 11.3 review_note

人工审核必须提供非空审核说明。

第三阶段不一定单独为 AfterSalesCase 增加复杂审核历史表；审核说明可以先由 Human Review 流程记录在人工可见/用户可见消息以及最终 `resolution_summary` 中。

若后续出现审计、多次复核或申诉需求，再单独增加 ReviewRecord，而不是当前提前设计完整审批历史。

---

## 12. Handoff 与售后状态的关闭约束

人工可以在售后单已经进入：

```text
PROCESSING / REPAIR
PROCESSING / REPLACEMENT
REJECTED
```

之后关闭 Handoff。

此时：

```text
Conversation → CLOSED
HandoffTicket → CLOSED
```

但：

```text
PROCESSING
```

售后单保持不变。

对于关联了 `WARRANTY_SERVICE / PENDING` 的 Handoff，不允许在没有人工审核决定的情况下直接关闭，避免留下无人处理的正式质保申请。

对于没有 AfterSalesCase 的普通咨询或 `MANUAL_REVIEW` 核实不通过场景，可在记录明确 `resolution_summary` 后关闭。

---

## 13. HumanReviewService

第三阶段建议新增统一的人工编排层：

```text
HumanReviewService
```

它负责人工身份下的业务编排，不替代现有 Service。

建议契约：

```text
list_handoffs(...)
get_handoff(ticket_id, support_agent_id)

accept_handoff(ticket_id, support_agent_id)

list_conversation_messages(ticket_id, support_agent_id)
add_human_message(ticket_id, support_agent_id, content)

approve_manual_warranty_eligibility(
    ticket_id,
    support_agent_id,
    reason
)

reject_manual_warranty_eligibility(
    ticket_id,
    support_agent_id,
    review_note
)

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

close_handoff(
    ticket_id,
    support_agent_id,
    resolution_summary
)
```

其中 HumanReviewService 可以组合：

```text
HandoffService
ConversationService
AfterSalesService / AfterSalesRepository
OrderService
```

复杂跨对象修改必须由一个明确的外层事务保证一致性。

---

## 14. 与现有 Service 的关系

### HandoffService

继续负责：

- Handoff 状态机；
- Conversation/Handoff 状态同步；
- 并发接单保护。

第三阶段扩展为能够记录 `support_agent_id` 与 `resolution_summary`。

### ConversationService

继续负责：

- Message 写入；
- sender/state 校验；
- sequence_no；
- Conversation 生命周期。

Human Review 不绕过它直接写 Message。

### AfterSalesService

继续负责现有自动售后规则和普通售后能力。

现有：

```text
create_warranty_case()
```

保持只接受自动资格 `ALLOW`。

人工 `MANUAL_REVIEW` 通过后的特殊创建逻辑放在 Human Review 工作流中，不修改其自动规则语义。

---

## 15. 人工侧 REST API

建议使用独立前缀：

```text
/support
```

而不是混入普通用户 API。

最小接口：

```text
GET  /support/handoffs
GET  /support/handoffs/{ticket_id}

POST /support/handoffs/{ticket_id}/accept

GET  /support/handoffs/{ticket_id}/messages
POST /support/handoffs/{ticket_id}/messages

POST /support/handoffs/{ticket_id}/manual-warranty/approve
POST /support/handoffs/{ticket_id}/manual-warranty/reject

POST /support/handoffs/{ticket_id}/warranty/approve
POST /support/handoffs/{ticket_id}/warranty/reject

POST /support/handoffs/{ticket_id}/close
```

人工 API 不接收：

```text
user_id
conversation_id
support_agent_id
```

作为业务可信参数。

当前客服身份由：

```text
X-Support-Agent-Id
```

注入。

Ticket 自身决定 Conversation 和关联业务资源，避免客户端自行拼装跨用户资源 ID。

---

## 16. 并发与事务

### 16.1 并发接单

两个客服同时接受同一个 PENDING Ticket 时，只允许一个成功。

数据库锁或等价并发约束必须保证：

```text
PENDING → PROCESSING
```

只发生一次。

### 16.2 MANUAL_REVIEW 创建质保

以下必须原子完成：

```text
锁定 Ticket / Conversation
→ 校验 assignee
→ 校验订单商品
→ 校验不存在有效售后
→ 创建 WARRANTY_SERVICE / PENDING
→ 回填 ticket.related_after_sales_case_id
→ commit
```

任何一步失败不得留下孤立质保单。

### 16.3 人工审核

```text
PENDING warranty
→ PROCESSING / REPAIR|REPLACEMENT
```

或：

```text
PENDING warranty
→ REJECTED
```

需要锁定当前 Case，防止重复审核或并发产生两个不同结论。

### 16.4 关闭

关闭 Ticket 和 Conversation 必须继续在同一事务完成。

---

## 17. Pending Confirmation 与 Handoff

Conversation 进入 Handoff 后不能继续执行 Agent WRITE Confirmation。

如果请求人工时当前 Conversation 仍存在：

```text
ConfirmationRequest.PENDING
```

第三阶段应在进入 Handoff 的受控工作流中将其取消：

```text
PENDING → CANCELLED
```

然后再完成：

```text
AGENT_ACTIVE → HANDOFF_PENDING
```

避免前端长期保留一个实际上已经无法执行的待确认操作。

该取消和 Handoff 创建应位于同一受控事务边界。

---

## 18. 独立 Handoff Tool

当前只有质保提交工作流会创建 Handoff，尚未覆盖：

- 用户直接说“转人工”；
- Knowledge 不足；
- Agent 无法可靠完成任务；
- Tool 持续失败后的受控转人工。

第三阶段增加独立 CONTROL Tool：

```text
request_handoff
```

它不是普通业务 WRITE Tool，不走售后 Confirmation。

典型用途：

```text
用户明确要求人工
→ USER_REQUEST

Knowledge 无法支持可靠回答
→ KNOWLEDGE_INSUFFICIENT

Agent 无法可靠完成
→ AGENT_CANNOT_RESOLVE
```

技术故障产生的：

```text
TOOL_FAILURE
SYSTEM_ERROR
```

优先由 Runtime 自身选择，不要求 LLM 自由决定内部错误原因。

Handoff 成功后：

```text
Conversation = HANDOFF_PENDING
→ 写 SYSTEM Message
→ 当前 Agent Turn 立即结束
```

只有 Ticket 真正持久化成功后才能告诉用户已经转人工。

---

## 19. AgentRuntime 扩展边界

当前 Runtime 拒绝所有 CONTROL Tool。

第三阶段只为经过注册的安全 Handoff CONTROL Tool增加执行路径。

仍然保持：

- LLM 不能直接修改 Conversation ORM；
- LLM 不能直接调用 HandoffService；
- ToolContext 注入可信 `user_id`、`conversation_id`；
- Handoff Tool 只能通过 Service；
- terminal CONTROL Tool 成功后立即停止 Agent Loop；
- 不允许任意 CONTROL Tool 动态执行。

不借此阶段建设通用工作流引擎。

---

## 20. 用户可见行为

### 等待人工

```text
HANDOFF_PENDING
```

用户仍可发送补充消息。

这些消息持久化，但不再触发 Agent。

### 人工处理中

```text
HUMAN_ACTIVE
```

USER 与 HUMAN 继续在同一个 Conversation 中交流。

### 人工审核通过

允许明确告知：

```text
已经审核进入维修处理
已经审核进入换新处理
```

不得表述为：

```text
已经维修完成
已经完成换新
```

### 人工审核拒绝

需要给出人工记录的理由，但不让 Agent再次自行解释或改写成新的业务结论。

---

## 21. 典型完整流程

### 21.1 用户主动转人工

```text
USER: 转人工
→ request_handoff
→ HandoffTicket.PENDING
→ Conversation.HANDOFF_PENDING
→ SupportAgent accept
→ Ticket.PROCESSING
→ Conversation.HUMAN_ACTIVE
→ HUMAN / USER 对话
→ close_handoff(resolution_summary)
→ Ticket.CLOSED
→ Conversation.CLOSED
```

### 21.2 自动资格 ALLOW 的质保

```text
Agent
→ check eligibility = ALLOW
→ troubleshooting
→ user requests warranty
→ submit_warranty_service proposal
→ Confirmation
→ WARRANTY_SERVICE / PENDING / null
→ HandoffTicket.PENDING

SupportAgent accept
→ HUMAN_ACTIVE
→ 人工审核

批准维修：
AfterSalesCase = PROCESSING / REPAIR

或批准换新：
AfterSalesCase = PROCESSING / REPLACEMENT

或拒绝：
AfterSalesCase = REJECTED / null

→ 告知用户
→ close Handoff / Conversation
```

### 21.3 MANUAL_REVIEW 后通过

```text
Agent
→ check eligibility = MANUAL_REVIEW
→ HandoffTicket.PENDING
→ 不创建 AfterSalesCase

SupportAgent accept
→ 核实基础事实
→ 人工确认基础资格成立
→ 创建 WARRANTY_SERVICE / PENDING / null
→ ticket.related_after_sales_case_id = new case

→ 继续人工审核
→ PROCESSING / REPAIR
   或 PROCESSING / REPLACEMENT
   或 REJECTED
→ close Handoff
```

### 21.4 MANUAL_REVIEW 后不通过

```text
Agent
→ MANUAL_REVIEW
→ Handoff
→ 无 AfterSalesCase

SupportAgent accept
→ 核实
→ 不具备基础质保申请资格
→ 不创建 AfterSalesCase
→ 告知用户
→ resolution_summary
→ close Handoff
```

---

## 22. 测试重点

至少覆盖：

- 普通用户不能访问人工接口；
- 无效 SupportAgent 被拒绝；
- 两个客服并发接受同一 Ticket 只能一个成功；
- 非 assignee 不能发 HUMAN Message；
- 非 assignee 不能执行质保审核；
- HANDOFF_PENDING 不能发送 HUMAN Message；
- HUMAN_ACTIVE 不启动 Agent；
- MANUAL_REVIEW 人工拒绝不创建 AfterSalesCase；
- MANUAL_REVIEW 人工通过只创建一条 WARRANTY_SERVICE；
- 人工创建质保后 Ticket 正确关联新 Case；
- 已有有效售后时人工创建仍被重复约束拦截；
- WARRANTY_SERVICE/PENDING 可批准为 PROCESSING/REPAIR；
- WARRANTY_SERVICE/PENDING 可批准为 PROCESSING/REPLACEMENT；
- WARRANTY_SERVICE/PENDING 可拒绝为 REJECTED/null；
- 已审核 Case 不能重复审核；
- Human Review 不产生 COMPLETED；
- Handoff CLOSED 时允许关联 Case 仍为 PROCESSING；
- 关联 WARRANTY_SERVICE/PENDING 时不能直接关闭 Handoff；
- generic Handoff 无 Case 时可正常关闭；
- Handoff 创建时遗留 PENDING Confirmation 被 CANCELLED；
- Handoff 状态与 Conversation 状态始终一致；
- 跨用户关联 OrderItem / AfterSalesCase 被拒绝；
- PostgreSQL 下关键事务和并发约束成立。

---

## 23. 第三阶段不做

本阶段明确不建设：

- 完整客服工作台；
- 客服团队、技能组、班次；
- SLA、排队和自动分配；
- 复杂 RBAC；
- 多级审批；
- 申诉和复核历史；
- 实际退款；
- 退款到账；
- 退货物流；
- 维修履约；
- 换新发货；
- 品牌维修系统集成；
- AfterSalesCase `COMPLETED` 履约流程；
- Multi-Agent；
- 长期 Memory；
- AgentRun / ToolCall 持久化；
- RAG / 向量数据库；
- SSE / WebSocket。

这些能力都不是完成人机协同最小闭环的前置条件。

---

## 24. 第三阶段完成标准

第三阶段完成后，应能够真实跑通：

```text
用户提出问题
→ Agent 自动处理
→ 无法继续 / 用户主动要求人工 / 质保需要人工
→ Handoff

→ 客服看到待处理任务
→ 接受任务
→ 查看完整上下文
→ 与用户继续聊天

→ 必要时人工核实质保资格
→ 必要时创建 WARRANTY_SERVICE
→ 人工决定 REPAIR / REPLACEMENT / REJECTED

→ 告知用户
→ 关闭 Handoff
→ 关闭 Conversation
```

并保证：

```text
Agent 自动规则没有被人工路径偷偷放宽
用户不能伪造人工操作
人工操作有明确 assignee
售后审核与真实履约语义分离
Conversation / Handoff / AfterSalesCase 生命周期保持独立
跨对象写操作具有事务一致性
```

达到以上条件后，Afterflow 才从“Agent 能把问题交给人工”进入“Agent + Human-in-the-loop 售后闭环”阶段。
