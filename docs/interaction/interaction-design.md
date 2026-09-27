# Afterflow 产品交互设计

## 1. 文档目的

本文定义 Afterflow Phase 4 的产品交互总览，回答“系统由哪些交互入口组成、用户和客服分别做什么、传统页面与 Agent 如何分工、核心流程如何衔接”。

本文只描述产品级交互边界，不展开具体按钮状态、轮询策略、异常恢复等实现细节。详细规则分别见：

- `user-interaction-design.md`：用户端页面与交互；
- `support-interaction-design.md`：客服端工作台与人工审核交互；
- `frontend-state-design.md`：前端状态机、后端状态映射、加载/错误/刷新恢复规则。

当前系统已完成订单/商品/基础售后、Conversation Core、Agent Runtime、Knowledge 查询、Confirmation、Handoff、人工客服接管与质保审核。Phase 4 Web Interaction 已完成并冻结：用户端和客服端已把这些能力组织成可实际操作和演示的 Web 产品。

---

## 2. 产品形态

Afterflow 当前定义为：

```text
轻量电商售后 Web 系统
+
智能售后 Agent
+
最小人工客服工作台
```

它不是纯聊天机器人，也不是完整电商平台。

系统提供两类交互入口：

```text
结构化页面
+
自然语言 Conversation
```

其中：

- 结构化页面负责确定性、高频、信息结构明确的操作；
- Agent 负责自然语言理解、多轮补问、知识检索、复杂售后流程编排；
- 人工客服负责 Agent 无法可靠处理的场景和质保最终人工裁决。

---

## 3. 用户角色

### 3.1 User

User 可以：

- 查看自己的订单；
- 查看订单商品；
- 查看自己的售后记录；
- 通过页面提交普通售后；
- 使用智能客服；
- 对 Agent 提出的副作用操作进行显式确认或取消；
- 等待人工客服接入；
- 与人工客服继续交流。

User 不能：

- 伪造 AGENT、HUMAN、SYSTEM Message；
- 调用人工审核接口；
- 通过普通自助入口直接创建 `WARRANTY_SERVICE`；
- 直接修改 Conversation、Handoff 或 AfterSalesCase 状态；
- 通过聊天文本绕过 Confirmation。

### 3.2 SupportAgent

SupportAgent 可以：

- 查看 Handoff 队列；
- 查看 Handoff 上下文；
- 接受待处理 Handoff；
- 查看完整 Conversation 历史；
- 发送 HUMAN Message；
- 处理 MANUAL_REVIEW；
- 审核已经创建的质保申请；
- 记录处理结果；
- 关闭 Handoff。

SupportAgent 不负责真实退款、物流退回、真实维修、真实换新物流，也不能把“审核通过”直接视为售后履约完成。

---

## 4. 当前身份模型

Phase 4 第一版使用开发身份 Header：

- X-User-Id
- X-Support-Agent-Id

前端调用 `GET /dev/identities` 获取可选 User 与 SupportAgent 的 `id`、`name`，用户/客服选择身份后，后续请求分别携带对应 Header。该接口只在 `APP_ENV=development` 时可用，仅用于本地开发、测试和演示，不属于正式身份认证。

当前阶段仍不实现注册、登录、JWT、OAuth、Session 服务、复杂 RBAC、客服团队或技能组。

## 5. 传统页面与 Agent 的职责边界

### 5.1 默认使用结构化页面

以下功能默认通过传统页面完成：

| 功能 | 默认入口 |
|---|---|
| 查看订单列表 | 页面 |
| 查看订单详情 | 页面 |
| 查看商品信息 | 页面 |
| 查看售后记录 | 页面 |
| 查看售后详情 | 页面 |
| `REFUND` | 页面 |
| `EXCHANGE` | 页面 |
| `RETURN_REFUND` | 页面 |

这些功能不要求经过 Agent。

### 5.2 默认使用 Agent

以下功能默认通过 Conversation 完成：

| 功能 | Agent 职责 |
|---|---|
| 自然语言售后咨询 | 理解诉求并定位任务 |
| 政策/规则查询 | 查询 Knowledge 并提取相关内容 |
| 商品说明书查询 | 查询商品相关 Knowledge |
| 故障排查 | 基于现有知识进行安全基础排查 |
| 自然语言普通售后 | 定位订单商品并提议申请 |
| 质保咨询 | 查询基础质保资格 |
| 质保申请 | 收集必要信息并提议申请 |
| 用户主动找人工 | 请求 Handoff |
| Agent 无法可靠处理 | 请求 Handoff |

核心原则：

> 确定性业务判断仍由后端 Service 完成，Agent 不自行计算权限、售后资格、质保期限或重复申请规则。

---

## 6. 前端总体结构

当前前端在同一个 React/Vite 工程中提供两个产品区域：

```text
/user
/support
```

两个区域共享 API Client、身份选择和服务端状态管理；当前作为同一个前端工程构建。

### 6.1 用户端

最小导航：

```text
用户端
├─ 我的订单
├─ 售后记录
└─ 智能客服
```

### 6.2 客服端

最小导航：

```text
客服工作台
├─ Handoff 队列
└─ Handoff 处理页
```

当前不建设完整商城、支付、物流中心、运营后台或完整客服平台。

---

## 7. Conversation 产品语义

一个 Conversation 表示一次持续的售后咨询。

当前后端约束一个用户最多存在一个非 `CLOSED` Conversation，因此前端也采用相同产品模型：

```text
进入智能客服
→ 存在 active Conversation
   → 继续原会话
→ 不存在
   → 创建新 Conversation
```

用户端不提供同时创建多个活动会话的能力。

Conversation 状态：

```text
AGENT_ACTIVE
HANDOFF_PENDING
HUMAN_ACTIVE
CLOSED
```

产品语义：

| 状态 | 含义 |
|---|---|
| `AGENT_ACTIVE` | 当前由智能客服处理 |
| `HANDOFF_PENDING` | 已成功转人工，等待客服接单 |
| `HUMAN_ACTIVE` | 客服已接管当前会话 |
| `CLOSED` | 本次客服会话结束 |

详细 UI 行为见 `frontend-state-design.md`。

---

## 8. Confirmation 产品语义

Confirmation 是独立的用户授权机制，不属于聊天文本语义。

当 Agent 提议普通售后或正式质保申请时：

```text
Agent 说明准备执行的操作
→ 创建 PENDING ConfirmationRequest
→ 前端展示 Confirmation Card
→ 用户点击“确认”或“取消”
```

以下聊天内容不能代替显式确认：

```text
“确认”
“可以”
“提交吧”
```

用户确认后执行的是服务端已经冻结的 Tool 参数，而不是重新让 LLM 生成参数。

---

## 9. Handoff 产品语义

Handoff 分为两个明确阶段：

```text
HANDOFF_PENDING
= 已创建人工工单，但客服尚未接单

HUMAN_ACTIVE
= 客服已经接单并接管 Conversation
```

前端不得混淆二者。

只有服务端真正创建 HandoffTicket 后，界面才能显示“正在等待人工客服”。

人工接管以后，Agent 不再继续当前 Conversation 的业务决策。

---

## 10. 核心业务交互流程

### 10.1 页面普通售后

```text
订单详情
→ 选择订单商品
→ 选择 REFUND / EXCHANGE / RETURN_REFUND
→ 填写原因
→ 提交
→ 后端确定性校验
→ 创建 AfterSalesCase 或返回业务拒绝
```

该路径不经过 Agent Confirmation。

### 10.2 Agent 普通售后

```text
自然语言提出诉求
→ Agent 定位订单商品
→ 查询资格
→ 必要时补问
→ 创建 Confirmation
→ 用户点击确认
→ 创建普通售后
```

### 10.3 质保流程

```text
用户描述故障
→ Agent 定位商品
→ 查询基础质保资格
→ Knowledge / Troubleshooting
→ 必要基础排查
```

如果问题解决，则结束，不创建售后。

如果用户需要正式质保：

```text
Agent 提议申请
→ Confirmation
→ 用户确认
```

`ALLOW`：

```text
创建 WARRANTY_SERVICE / PENDING
→ 创建 HandoffTicket
→ HANDOFF_PENDING
→ 人工审核
```

`MANUAL_REVIEW`：

```text
不创建 AfterSalesCase
→ 创建 HandoffTicket
→ HANDOFF_PENDING
→ 人工核实资格
```

### 10.4 用户主动转人工

```text
用户明确要求人工
→ Agent request_handoff
→ Handoff 创建成功
→ HANDOFF_PENDING
→ 客服接单
→ HUMAN_ACTIVE
```

Handoff 创建失败时不得向用户展示“已转人工”。

---

## 11. Phase 4 核心演示场景

第一版前端至少跑通以下五条路径：

### D1 页面普通售后

```text
选择开发用户
→ 查看订单
→ 查看订单商品
→ 创建普通售后
→ 查看售后记录
```

### D2 Agent 政策咨询

```text
进入智能客服
→ 提问政策
→ Agent 查询 Knowledge
→ 返回相关解释
```

### D3 Agent 普通售后

```text
自然语言提出退换货
→ Agent 定位商品
→ Confirmation
→ 点击确认
→ 创建 AfterSalesCase
```

### D4 质保 + 人工审核

```text
描述故障
→ Agent 排查
→ 质保 Confirmation
→ 用户确认
→ Handoff
→ 客服接单
→ HUMAN 对话
→ REPAIR / REPLACEMENT / REJECT
→ 关闭 Handoff
```

### D5 用户主动转人工

```text
用户要求人工
→ Agent request_handoff
→ 客服接单
→ HUMAN 对话
→ 关闭
```

---

## 12. Phase 4 已实现范围

Phase 4 已实现并冻结：

- 用户订单与售后页面；
- 智能客服页面；
- Confirmation Card；
- Handoff 等待状态；
- 人工客服工作台；
- HUMAN 对话；
- 人工质保审核；
- 页面刷新后的状态恢复；
- REST + polling 的最小通信方式。

本阶段不实现：

```text
完整商城
购物车
支付
真实退款
真实物流
真实维修/换新履约

生产认证
复杂 RBAC

客服团队
自动分配
SLA
客服在线状态

SSE
WebSocket
Token Streaming
消息已读
typing indicator

RAG / Vector DB
长期 Memory
Multi-Agent
AgentRun / ToolCall 可视化
```

---

## 13. 交互细则文档

### 用户端

见：

```text
docs/interaction/user-interaction-design.md
```

负责：

- 订单/售后页面；
- 智能客服页面；
- Message 展示；
- Confirmation；
- Handoff 等待；
- 人工会话；
- 用户端异常反馈。

### 客服端

见：

```text
docs/interaction/support-interaction-design.md
```

负责：

- Handoff 队列；
- 接单；
- 会话历史；
- 人工消息；
- MANUAL_REVIEW；
- Warranty 审核；
- Handoff 关闭。

### 前端状态契约

见：

```text
docs/interaction/frontend-state-design.md
```

负责：

- Conversation 状态与 UI 映射；
- Confirmation 状态；
- Handoff 状态；
- AfterSalesCase 状态；
- loading/error；
- polling；
- 页面刷新恢复；
- 服务端状态作为唯一事实来源。

## Phase 4 前端读取契约

当前前端使用已实现的服务端读取契约恢复状态：

1. Conversation 可查询当前 `PENDING` Confirmation；
2. 客服 Handoff 队列返回全部 `PENDING` 和当前客服自己的 `PROCESSING`；
3. Handoff Detail 向有权客服提供人工处理所需的最小订单上下文。

这些接口只用于恢复和展示现有业务状态，不新增业务流程；完整 Service 与 HTTP 契约见 `../product/SERVICE_CONTRACTS.md`。
