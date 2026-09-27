# Afterflow 当前前端架构

## 1. 文档目的

本文记录 Afterflow Phase 4 已实现并冻结的前端工程结构和边界。以当前代码为准，产品交互规则见下方列出的交互文档。

产品功能、用户交互、客服交互和状态语义已经由以下文档确定：

```text
docs/interaction/interaction-design.md
docs/interaction/user-interaction-design.md
docs/interaction/support-interaction-design.md
docs/interaction/frontend-state-design.md
```

本文不重新定义业务规则，只说明这些交互在前端工程中如何组织和实现。

---

## 2. 技术栈

当前实际技术栈：

```text
React
TypeScript
Vite
React Router
TanStack Query
Ant Design
```

职责：

- **React**：页面和组件；
- **TypeScript**：前端类型约束；
- **Vite**：开发与构建；
- **React Router**：页面路由；
- **TanStack Query**：服务端数据查询、缓存、刷新、Mutation 和 polling；
- **Ant Design**：基础 UI 组件。

当前未引入：

```text
Redux
Zustand
WebSocket
SSE
SSR
Next.js
```

除非后续出现明确需求。

---

## 3. 架构原则

### 3.1 服务端状态是唯一业务事实来源

以下状态不在前端维护独立副本：

```text
Order
AfterSalesCase
Conversation
Message
ConfirmationRequest
HandoffTicket
```

统一通过 API 和 TanStack Query 获取。

前端本地状态只用于：

```text
表单输入
Modal 开关
当前选中项
Tab
Loading UI
开发身份选择
```

不得使用本地状态替代服务端业务状态。

---

### 3.2 前端不实现业务规则

前端不得自行判断：

```text
售后资格
质保期限
是否允许创建 Case
是否成功 Handoff
是否允许人工审核
```

前端只根据后端返回结果决定展示。

按钮隐藏或禁用仅用于改善 UX，后端仍负责最终校验。

---

## 4. 前端模块

前端分为两个主要业务区域：

```text
User App
Support App
```

属于同一个 Vite / React 工程。

### User App

负责：

```text
订单
售后
智能客服
Confirmation
人工等待与人工会话
```

### Support App

负责：

```text
Handoff Queue
Handoff Detail
HUMAN Message
MANUAL_REVIEW
Warranty Review
Handoff Close
```

两者共享：

```text
API Client
类型定义
错误处理
通用布局
通用 UI 组件
```

---

## 5. 路由

当前支持以下路由：

```text
/user
/user/orders
/user/orders/:orderId
/user/after-sales
/user/after-sales/:caseId
/user/support

/support
/support/handoffs
/support/handoffs/:ticketId
```

`UserLayout` 与 `SupportLayout` 在对应身份缺失或不可用时显示开发身份选择；选择有效身份后进入对应应用区域。

---

## 6. 当前目录结构

```text
frontend/
├─ src/
│  ├─ api/
│  │  ├─ client.ts
│  │  ├─ orders.ts
│  │  ├─ after-sales.ts
│  │  ├─ conversations.ts
│  │  ├─ confirmations.ts
│  │  ├─ support.ts
│  │  ├─ dev.ts
│  │  ├─ identity-storage.ts
│  │  └─ support-storage.ts
│  ├─ app/                 query-client.ts, identity-context.tsx
│  ├─ components/          shared UI, identity, API status, labels, query states
│  │  └─ conversation/     ConversationStatus, ConversationMessage, ConfirmationCard
│  ├─ hooks/               queries.ts
│  ├─ layouts/             UserLayout, SupportLayout
│  ├─ pages/
│  │  ├─ user/             orders, order detail, after-sales, support
│  │  └─ support/          queue, detail, human review operations
│  ├─ router/              AppRouter.tsx
│  ├─ types/               api.ts
│  ├─ main.tsx
│  └─ styles.css
├─ .env.example
├─ package.json
└─ vite.config.ts
```

目录保持轻量；页面、API、Query hooks、布局和共享组件按实际职责组织。

---

## 7. API Client

所有 HTTP 请求统一经过：

```text
api/client.ts
```

负责：

- API Base URL；
- JSON 请求；
- 统一错误解析；
- `X-User-Id`；
- `X-Support-Agent-Id`。

业务页面不得直接散落使用 `fetch()`。

开发模式下 Client 使用 `/api` 前缀并由 Vite proxy 转发到 `VITE_API_BASE_URL`（缺省 `http://127.0.0.1:8000`）。生产构建使用已配置的 `VITE_API_BASE_URL`，未配置时使用同源 `/api`。错误统一表示为 ApiError（status、code、message、details）。

API 模块按请求所需身份声明 `user` 或 `support`。API Client 每次请求时从 `sessionStorage` 读取当前身份，并注入对应 Header：

```text
User API request (`identity: "user"`)
→ X-User-Id

Support API request (`identity: "support"`)
→ X-Support-Agent-Id
```

---

## 8. 开发身份

开发身份通过：

```text
GET /dev/identities
```

获取。

前端保存当前选择：

```text
userId
supportAgentId
```

当前实现使用：

```text
sessionStorage
```

保存当前浏览器会话期间的开发身份。

它只是开发辅助状态，不属于正式认证系统。身份保存在 sessionStorage 的 `afterflow.userId` 与 `afterflow.supportAgentId` 键中；API Client 在每次请求时读取当前选择，并分别注入 `X-User-Id`、`X-Support-Agent-Id`。

---

## 9. 服务端状态管理

TanStack Query 统一管理以下查询：

```text
orders
order detail
after-sales cases
conversation
messages
pending confirmation
handoff queue
handoff detail
```

Mutation 包括：

```text
create after-sales
send message
confirm
cancel
accept handoff
send HUMAN message
manual review
warranty review
close handoff
```

Mutation 成功后通过 invalidateQueries 或重新获取相关 Query，使页面回到服务端真实状态；关键列表和详情按需更新缓存，避免复制长期业务状态或复杂 optimistic update。

QueryClient 默认 GET 有限重试一次、窗口聚焦不自动刷新；所有副作用 Mutation 均不自动重试。用户侧创建/确认/取消和客服接单、发消息、审核、关闭均通过 hooks 集中管理。

---

## 10. Conversation 数据

智能客服页主要依赖：

```text
Conversation
Messages
Pending Confirmation
```

进入页面时：

```text
读取 active Conversation
→ 没有则创建
→ 获取 Messages
→ 获取 pending-confirmation
```

用户发送消息后：

```text
POST Message
→ 使用响应更新当前交互
→ 重新获取必要 Query
```

如果 Agent 请求失败：

```text
重新获取 Messages
```

避免错误地删除已经持久化的 USER Message。

---

## 11. Polling

第一版只在人工阶段使用 polling。

当 Conversation 为：

```text
HANDOFF_PENDING
HUMAN_ACTIVE
```

用户端周期刷新：

```text
Conversation
Messages
```

客服端仅在当前 Ticket 为 PROCESSING 且 Conversation 为 HUMAN_ACTIVE 时，对该详情和消息以 3 秒间隔 polling；客服队列不后台轮询，在操作后失效刷新或由客服手动刷新。失去访问权限或关闭会话后停止详情/消息 polling。

进入：

```text
CLOSED
```

后停止对应 polling。

polling 逻辑应封装在 Query / Hook 中，不散落在页面组件中。

---

## 12. Confirmation

Confirmation Card 独立组件处理：

```text
PENDING
EXECUTED
CANCELLED
FAILED
```

Confirm / Cancel 成功后：

```text
重新获取 Conversation
重新获取 pending-confirmation
重新获取必要业务数据
```

不要假设 confirm API 本身返回最新 Conversation 状态。

---

## 13. 客服端状态

Handoff Queue 使用：

```text
GET /support/handoffs
```

返回：

```text
全部 PENDING
+
当前客服自己的 PROCESSING
```

Handoff Detail 页面只根据服务端数据决定当前可执行操作。

例如：

```text
PENDING
→ 接单

PROCESSING + 当前客服
→ HUMAN Message

WARRANTY_SERVICE / PENDING
→ Warranty Review

MANUAL_REVIEW + no Case
→ Manual Review
```

不要在前端重新复制完整业务状态机。

---

## 14. UI 组件

页面当前复用 Ant Design 的基础组件：

```text
Layout
Menu
Table
Card
Form
Modal
Button
Tag
Alert
Spin
Input
```

当前封装的共享与业务组件包括：

```text
ConversationMessage
ConversationStatus
ConfirmationCard
AfterSalesLabels
ApiConnectionStatus
IdentitySelection
QueryState
```

避免一开始建设完整 Design System。

---

## 15. 错误处理

统一区分：

```text
网络 / 服务不可用
业务规则拒绝
权限错误
Agent Interaction Failure
副作用操作失败
```

读取失败可以提供：

```text
重新加载
```

涉及副作用的操作：

```text
确认售后
接单
人工审核
关闭 Handoff
```

不得自动重试。

失败后先重新同步服务端状态。

---

## 16. Phase 4 第一版不做

前端架构暂不考虑：

```text
SSR
微前端
复杂全局状态管理
WebSocket
SSE
Token Streaming
离线模式
Service Worker
国际化
复杂主题系统
移动 App
完整响应式适配
```

当前目标是稳定跑通已有业务闭环，而不是建设通用前端平台。

---

## 17. 已完成的能力交付顺序

Phase 4 已按以下依赖顺序交付；此列表描述能力之间的关系，不是未完成任务清单：

```text
前端工程初始化
↓
API Client + 开发身份
↓
用户订单 / 售后页面
↓
Conversation 基础聊天
↓
Confirmation
↓
Handoff 用户状态
↓
客服 Handoff 工作台
↓
HUMAN 对话
↓
人工质保审核
↓
核心 Demo 场景验收
```

---

## 18. 架构完成标准

前端实现应满足：

1. 所有业务请求统一经过 API Client；
2. 服务端数据统一由 TanStack Query 管理；
3. 不使用前端状态复制后端业务事实；
4. User / Support 两个区域职责清晰；
5. polling 只在需要的人工阶段启用；
6. 副作用操作不自动重试；
7. 页面刷新后可以从后端恢复核心业务状态；
8. 前端不复制后端业务规则。
