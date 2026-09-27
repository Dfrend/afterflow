# T22 Phase 4 前置契约收口任务书

## 1. 背景

Phase 3 已冻结并通过完整验收。

当前已完成：

```text
业务 Service
Conversation Core
Agent Runtime
Confirmation
Handoff
Human Review
PostgreSQL 并发与事务验收
```

Phase 4 将开始建设用户端和客服端 Web 交互层。

在正式开始前端实现前，对以下交互设计文档进行了后端契约审核：

```text
docs/interaction/interaction-design.md
docs/interaction/user-interaction-design.md
docs/interaction/support-interaction-design.md
docs/interaction/frontend-state-design.md
```

审核发现当前主要业务写入流程已经具备对应 API，但存在少量会阻塞前端刷新恢复和客服工作台恢复的读取契约缺口。

本任务只解决这些 Phase 4 前置问题。

**本任务完成后冻结前后端交互契约，再进入正式 Phase 4 前端实现。**

---

# 2. 本任务目标

完成以下五件事：

```text
1. 用户刷新后能够从服务端恢复当前 PENDING Confirmation；
2. 客服刷新后能够重新找到自己正在处理的 Handoff；
3. 客服 Handoff 详情能够获得必要订单上下文；
4. 开发版前端能够可靠发现可选择的 User / SupportAgent；
5. 修正交互文档中超出现有系统边界或与最终契约不一致的描述。
```

除此之外不增加新业务能力。

---

# 3. 核心设计决策

本任务直接按以下决策实现，不重新讨论方案。

---

## 3.1 PENDING Confirmation 使用独立只读查询接口

新增：

```text
GET /conversations/{conversation_id}/pending-confirmation
```

语义：

```text
查询当前用户指定 Conversation 是否存在 PENDING ConfirmationRequest
```

返回统一包装结构：

```json
{
  "confirmation": null
}
```

或：

```json
{
  "confirmation": {
    "...": "ConfirmationRead"
  }
}
```

要求：

- Conversation 必须属于当前 `X-User-Id`；
- Conversation 不存在或不属于当前用户时沿用现有资源/权限异常语义；
- 没有 PENDING Confirmation 时返回成功响应且 `confirmation = null`；
- 不使用 404 表达“当前没有待确认项”；
- 一个 Conversation 最多一个 PENDING Confirmation，继续依赖现有数据库约束；
- 只读接口不得修改 Confirmation 状态。

建议新增：

```text
PendingConfirmationRead
```

Schema。

Service 增加明确方法，例如：

```text
get_pending_for_conversation(
    conversation_id,
    user_id
) -> ConfirmationRequest | None
```

Repository 只负责查询，不复制权限逻辑。

---

## 3.2 客服 Handoff 队列只返回“待接单 + 我的处理中”

现有：

```text
GET /support/handoffs
```

继续保留，不新增复杂筛选 API。

修改返回语义为：

```text
所有 PENDING Handoff
+
support_agent_id == 当前客服 且 status == PROCESSING 的 Handoff
```

不返回：

```text
其他客服正在 PROCESSING 的 Handoff
CLOSED Handoff
```

这样解决两个问题：

```text
客服刷新页面
→ 可以恢复自己的处理中工单

其他客服已经接单
→ 该工单从当前客服可操作队列消失
```

**不建设“查看其他客服处理中工单”的能力。**

如果客服 A 与客服 B 同时看到一个 PENDING Ticket：

```text
A 接单成功
B 接单失败
```

B 收到失败结果后：

```text
重新加载 Handoff 队列
```

该 Ticket 将不再出现。

前端可以提示：

```text
该工单已被其他客服接管
```

但不要求继续查询该 Ticket，也不要求知道具体是哪一个客服。

---

## 3.3 非 assignee 仍不能查看 PROCESSING Handoff 详情

保持当前安全边界。

对于：

```text
PROCESSING
```

Ticket：

```text
只有 assignee 可以读取和操作详情
```

不要为了满足旧交互文档而放宽权限。

因此：

```text
GET /support/handoffs/{ticket_id}
```

继续保持当前 assignee 权限规则。

交互文档需要同步修改。

---

## 3.4 Handoff 详情补充最小订单上下文

客服 Handoff 详情需要展示必要业务事实，但不允许客服绕过 Handoff 权限调用普通用户订单 API。

在：

```text
HandoffDetailRead
```

中增加只读订单上下文。

建议新增：

```text
HandoffOrderContextRead
```

至少包含：

```text
id
status
created_at
paid_at
shipped_at
delivered_at
```

如现有数据结构自然支持，也可以包含：

```text
total_amount
```

但不是本任务强制要求。

HandoffDetailRead 新增类似：

```text
related_order: HandoffOrderContextRead | None
```

数据来源：

```text
related_order_item
→ parent Order
```

只有在客服已经通过 Handoff 权限检查后才能返回。

不要新增：

```text
客服任意查询用户 Order 的通用 API
```

不要通过：

```text
X-User-Id
```

模拟用户身份读取订单。

---

## 3.5 不持久化 Agent 内部查询轨迹

当前系统不持久化：

```text
Turn
AgentRun
ToolCall
ToolResult
LLM Request
LLM Response
```

这一设计保持不变。

因此客服界面只能查看：

```text
USER / AGENT / SYSTEM / HUMAN Message
Handoff.summary
related OrderItem
related Order
related AfterSalesCase
```

不展示：

```text
Agent 调用了哪些 Tool
每个 Tool 的参数
ToolResult
内部重试
完整推理轨迹
```

不得为了满足旧交互文档新增 Agent 审计系统。

修改：

```text
docs/interaction/support-interaction-design.md
```

将类似：

```text
客服可以看到“已进行的 Agent 查询”
```

修改为：

```text
客服可以看到 Agent 已经向用户展示的最终回复、
Handoff 摘要以及关联的订单、商品和售后事实。
```

如果某些排查结果已经通过 AGENT Message 告知用户，则自然存在于 Conversation 历史中。

---

# 4. 开发身份发现接口

当前前端设计要求：

```text
选择 Seed User
选择 Seed SupportAgent
```

但 Seed 主键不是可靠固定值。

Phase 4 第一版不做正式登录，因此增加最小开发期身份发现能力。

---

## 4.1 新增开发身份 API

建议新增：

```text
GET /dev/identities
```

返回：

```json
{
  "users": [
    {
      "id": 1,
      "name": "Alice"
    }
  ],
  "support_agents": [
    {
      "id": 1,
      "name": "Agent A"
    }
  ]
}
```

该接口只提供：

```text
id
name
```

不得返回其他业务信息。

---

## 4.2 环境限制

该接口属于：

```text
开发 / 演示辅助接口
```

必须明确标记为非生产能力。

如果当前 Settings 已有环境字段，则只在开发环境启用。

如果当前没有可靠环境开关，**不要为了本任务建设完整环境体系**。

可以：

```text
保留 /dev 前缀
+
在 README / interaction docs 中明确其开发性质
```

但不得把它描述成正式身份认证 API。

---

## 4.3 实现边界

可以增加最小只读 Repository / Service 查询：

```text
list_users_for_dev()
list_support_agents_for_dev()
```

或者使用现有合理的 Repository 查询能力。

API 不直接查询 ORM。

不要修改：

```text
X-User-Id
X-Support-Agent-Id
```

现有身份解析机制。

---

# 5. Confirmation 执行后的前端契约

当前：

```text
POST /confirmations/{id}/confirm
```

返回：

```text
confirmation
output_messages
tool_result
```

不包含：

```text
conversation_status
```

本任务**不修改 Confirmation 执行响应结构**。

交互契约统一定义为：

```text
confirm / cancel 成功
↓
使用 confirmation.conversation_id
↓
GET /conversations/{conversation_id}
↓
重新读取真实 Conversation.status
```

如果页面还需要确认当前是否存在待确认项：

```text
GET /conversations/{conversation_id}/pending-confirmation
```

这样普通售后和质保确认使用统一刷新逻辑。

修改用户端和状态文档，删除：

```text
“根据 confirm API 返回的 Conversation 状态切换 UI”
```

改成明确的二次读取流程。

---

# 6. 交互文档修改要求

本任务必须同步修改以下四份文档。

---

## 6.1 `docs/interaction/interaction-design.md`

修改开发身份部分：

明确：

```text
前端通过 GET /dev/identities 获取开发用户与客服身份
```

然后选择身份并在后续请求携带：

```text
X-User-Id
X-Support-Agent-Id
```

强调：

```text
/dev/identities 不是生产认证
```

其余产品边界保持不变。

---

## 6.2 `docs/interaction/user-interaction-design.md`

修改 Confirmation 恢复部分。

刷新智能客服页面时：

```text
GET Conversation
GET Messages
GET /conversations/{id}/pending-confirmation
```

如果：

```text
confirmation != null
```

恢复 Confirmation Card。

确认/取消完成后：

```text
POST confirm/cancel
→ GET Conversation
→ GET pending-confirmation
→ 使用服务端最新状态重新渲染
```

不要再写：

```text
Confirmation confirm 响应直接返回 conversation_status
```

因为当前没有这个字段。

---

## 6.3 `docs/interaction/support-interaction-design.md`

修改 Handoff 队列语义。

原：

```text
PENDING
PROCESSING
CLOSED
以及可能查看其他客服处理中工单
```

改为：

```text
队列返回：
所有 PENDING
+
当前客服自己的 PROCESSING

不返回：
其他客服 PROCESSING
CLOSED
```

修改接单竞争流程：

```text
接单失败
→ 提示工单已被其他客服接管
→ 刷新队列
```

不要要求继续打开该 Ticket。

修改会话历史说明：

删除：

```text
展示 Agent 已执行的具体查询
```

改为：

```text
展示 Conversation 用户可见历史、
Handoff summary、
关联订单商品和售后事实。
```

补充：

```text
Handoff 详情直接提供 related_order
```

客服端不调用用户订单 API。

---

## 6.4 `docs/interaction/frontend-state-design.md`

将之前的“如果后端查询能力不足，需要增加接口”修改为确定契约。

明确：

```text
GET /conversations/{conversation_id}/pending-confirmation
```

是 PENDING Confirmation 恢复的正式接口。

明确客服恢复规则：

```text
GET /support/handoffs
→ PENDING + 当前客服 PROCESSING
```

确认操作后状态刷新规则：

```text
confirm/cancel
→ GET Conversation
→ GET pending-confirmation
```

客服接单失败：

```text
不尝试读取其他客服的 PROCESSING Ticket
→ 重新加载队列
```

---

# 7. 后端实现任务

按以下顺序完成。

---

## T22.1 PENDING Confirmation 查询

实现：

```text
GET /conversations/{conversation_id}/pending-confirmation
```

增加：

- Repository 查询；
- Service；
- Schema；
- API；
- 权限检查；
- 单元/API 测试。

至少测试：

```text
存在 PENDING → 返回 Confirmation
不存在 → confirmation=null
其他用户 Conversation → 拒绝
不存在 Conversation → 正确错误
EXECUTED 不返回
CANCELLED 不返回
FAILED 不返回
```

---

## T22.2 Handoff 队列恢复能力

修改：

```text
GET /support/handoffs
```

返回：

```text
PENDING
+
当前客服自己的 PROCESSING
```

不返回：

```text
其他客服 PROCESSING
CLOSED
```

至少测试：

```text
所有客服都能看到 PENDING
客服能看到自己的 PROCESSING
看不到其他客服 PROCESSING
看不到 CLOSED
接单后当前客服刷新仍能找到 Ticket
其他客服刷新后该 Ticket 消失
```

保持详情权限不变。

---

## T22.3 Handoff 订单上下文

增加：

```text
HandoffOrderContextRead
related_order
```

至少测试：

```text
有 related_order_item → 返回正确 Order
无 related_order_item → related_order=null
Order status 正确
created_at / paid_at / shipped_at / delivered_at 正确
非授权客服不能通过详情获得订单数据
```

不得开放通用客服订单查询。

---

## T22.4 开发身份发现

增加：

```text
GET /dev/identities
```

返回最小：

```text
users
support_agents
```

字段：

```text
id
name
```

至少测试：

```text
Seed/已有 User 可以列出
SupportAgent 可以列出
不暴露额外字段
接口不改变 Header 身份机制
```

如果仓库已有明确 dev/prod 环境开关，则验证生产模式禁用。

如果没有，不为此引入复杂环境系统，只通过 `/dev` 命名和文档明确边界。

---

# 8. 文档一致性收口

除四份交互文档外，检查以下现有权威文档：

```text
README.md
docs/architecture/architecture.md
docs/product/SERVICE_CONTRACTS.md
docs/architecture/data-flow.md
```

如果新增接口或响应字段影响这些文档，则同步更新。

尤其：

### SERVICE_CONTRACTS

补充：

```text
pending Confirmation 查询契约
support Handoff queue 新语义
Handoff detail related_order
dev identities
```

### architecture

只需描述：

```text
Phase 4 前端所需最小只读契约已经具备
```

不要提前把前端写成已实现。

### README

可以在“当前能力”中补一句：

```text
提供 Phase 4 前端所需的待确认恢复、人工处理中队列恢复和开发身份发现只读接口
```

但仍要明确：

```text
正式 Web 前端尚未实现
```

---

# 9. 不修改的内容

本任务禁止顺手修改：

```text
Agent Runtime 主循环
ContextBuilder
Prompt
Tool Registry 语义
WRITE Tool
request_handoff Tool
Confirmation 执行语义
Warranty Workflow
Human Review 业务规则
Conversation 状态机
AfterSales 状态机
```

除非现有实现存在明确 bug 且会阻塞本任务，否则不要重构这些模块。

---

# 10. 明确不做

本任务不实现：

```text
React / Vue 前端
任何 HTML 页面

SSE
WebSocket
Token Streaming

正式认证
JWT
OAuth
RBAC

其他客服 PROCESSING Ticket 可见性
客服团队
队列分配
SLA

ToolCall 持久化
AgentRun
Agent 查询轨迹
Prompt 审计
LLM Trace

RAG
Vector DB
长期 Memory

真实退款
维修履约
换新物流
AfterSales COMPLETED 新流程
```

---

# 11. 测试要求

完成代码和文档后执行：

```text
python -m pytest -q
```

必须保证现有完整测试无回归。

然后使用 PostgreSQL 16 执行现有专项验收：

```text
AFTERFLOW_RUN_POSTGRES_ACCEPTANCE=1
python -m pytest
```

或按照仓库现有 PowerShell / 环境变量方式执行等价完整 PostgreSQL 验收。

本任务新增的主要能力虽然以只读为主，但仍必须确认：

```text
Phase 3 并发
Confirmation
Handoff
Human Review
Agent Runtime
```

全部无回归。

无需新增真实 LLM Smoke，除非本任务意外修改了 Agent Runtime；正常情况下不应修改。

---

# 12. 契约验收

代码测试通过后，再进行一次“交互设计 → 后端契约”静态复核。

逐项验证：

```text
用户订单页
用户售后页
Conversation 创建/恢复
Message
PENDING Confirmation 恢复
confirm / cancel
Handoff 等待
客服队列恢复
客服接单
HUMAN Message
MANUAL_REVIEW
Warranty Review
Handoff close
页面刷新恢复
开发身份选择
```

每一项必须明确：

```text
对应 API
返回数据
状态来源
刷新恢复方法
```

不得留下：

```text
“前端实现时再决定”
“可能需要接口”
“建议增加”
```

等未冻结描述。

---

# 13. 验收报告

新增：

```text
docs/reports/t22-phase4-contract-readiness-2026-09-27.md
```

至少包含：

## 实现内容

```text
PENDING Confirmation restore
Support queue restore
Handoff order context
Dev identity discovery
Interaction docs sync
```

## 测试结果

记录：

```text
默认 pytest
PostgreSQL pytest
```

## 契约复核结果

逐项说明四份交互设计文档是否已经全部有后端支持。

## 剩余限制

明确仍未实现：

```text
前端
实时通信
生产认证
Agent trace
真实履约
```

## 最终结论

只能给出以下之一：

```text
允许正式进入 Phase 4 前端实现
```

或：

```text
存在阻塞项，不允许开始 Phase 4
```

如果存在阻塞项，必须具体列出，不允许带着已知契约缺口直接开始前端。

---

# 14. 完成标准

满足以下条件后 T22 才算完成：

```text
1. 用户刷新后可恢复 PENDING Confirmation；
2. 客服刷新后可恢复自己的 PROCESSING Handoff；
3. 客服不会看到其他客服 PROCESSING Ticket；
4. Handoff Detail 提供必要订单上下文；
5. 不新增 Agent ToolCall / Trace 持久化；
6. 开发身份选择不依赖硬编码数据库 ID；
7. Confirmation 执行后的 Conversation 状态刷新契约明确；
8. 四份交互设计文档与实际 API 完全一致；
9. SERVICE_CONTRACTS 等权威文档同步；
10. 默认测试与 PostgreSQL 完整回归通过；
11. 新增 Phase 4 contract readiness 验收报告。
```

---

# 15. T22 完成之后

T22 通过后冻结：

```text
Phase 3 后端业务语义
+
Phase 4 前后端交互契约
```

之后才正式进入 Phase 4。

下一步应先设计：

```text
前端技术方案
+
Phase 4 实现任务拆分
```

然后再开始真正的用户端和客服端前端代码。

在前端真实运行暴露问题之前，不继续增加新的后端业务能力。