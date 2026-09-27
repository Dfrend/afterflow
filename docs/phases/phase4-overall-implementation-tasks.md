# Afterflow Phase 4 前端实现总任务书

## 1. 阶段目标

Phase 4 基于已经冻结的后端业务能力和前后端契约，实现 Afterflow 的最小 Web 产品。

本阶段需要形成：

```text
用户端
+
智能客服
+
Confirmation
+
人工客服工作台
+
人工质保审核
```

最终能够通过浏览器完整演示已有的售后 Agent 闭环。

本阶段不继续扩展新的后端业务能力。

---

# 2. 实现原则

Phase 4 遵循以下规则：

1. 后端持久化状态是唯一业务事实来源；
2. 前端不重新实现售后、质保、Handoff 等业务规则；
3. 服务端数据统一使用 TanStack Query 管理；
4. 第一版使用 REST + polling；
5. 不引入 Redux / Zustand；
6. 不实现 SSE / WebSocket / Token Streaming；
7. 不实现生产认证；
8. 不为了视觉效果扩大业务范围；
9. 每一轮完成后必须可以独立运行和验收。

前端技术栈：

```text
React
TypeScript
Vite
React Router
TanStack Query
Ant Design
```

具体架构见：

```text
docs/architecture/frontend-architecture.md
```

---

# 3. Phase 4 任务划分

整个 Phase 4 分为五轮。

```text
Round 1
前端工程基础

Round 2
用户结构化业务页面

Round 3
用户 Agent 交互闭环

Round 4
客服人工处理闭环

Round 5
端到端验收与阶段收口
```

---

# 4. Round 1：前端工程基础

## 目标

建立可以持续开发的 React 前端骨架，并打通前后端基础通信。

## 主要任务

### T23 前端工程初始化

完成：

```text
React + TypeScript + Vite
React Router
TanStack Query
Ant Design
```

建立基本目录：

```text
api
pages
components
hooks
types
layouts
router
```

完成开发和生产构建配置。

---

### T24 API Client、身份与基础布局

完成：

```text
统一 API Client
统一错误结构
X-User-Id 注入
X-Support-Agent-Id 注入
GET /dev/identities
开发身份选择
sessionStorage
```

建立两个区域：

```text
/user/*
/support/*
```

实现基础导航和空页面骨架。

---

## Round 1 验收

至少能够：

```text
启动前端
→ 读取 /dev/identities
→ 选择 User
→ 请求一个用户 API

切换 SupportAgent
→ 请求 /support/handoffs
```

并保证：

```text
npm build
```

成功。

---

# 5. Round 2：用户结构化业务页面

## 目标

先完成不依赖 Agent 的用户业务页面。

---

### T25 用户订单与售后页面

实现：

```text
我的订单
订单详情
售后记录
售后详情
普通售后申请
```

支持：

```text
REFUND
EXCHANGE
RETURN_REFUND
```

不提供：

```text
WARRANTY_SERVICE
```

直接提交入口。

订单详情提供：

```text
咨询智能客服
```

入口。

---

## Round 2 验收

浏览器完成：

```text
选择 User
→ 查看订单
→ 查看订单详情
→ 提交普通售后
→ 查看售后记录
```

并验证：

```text
其他用户数据不可访问
业务规则拒绝能够正确显示
页面刷新后数据能够恢复
```

---

# 6. Round 3：用户 Agent 交互闭环

本轮将 Conversation、Confirmation 和用户侧 Handoff 放在一起完成，因为三者属于同一个连续交互流程。

---

### T26 Conversation 基础聊天

实现：

```text
智能客服入口
active Conversation 恢复
Conversation 创建
Message 历史
USER Message
AGENT Message
SYSTEM Message
```

支持：

```text
AGENT_ACTIVE
```

阶段的正常多轮交互。

---

### T27 Confirmation

实现：

```text
Confirmation Card
confirm
cancel
pending-confirmation 恢复
```

覆盖：

```text
PENDING
EXECUTED
CANCELLED
FAILED
```

确认操作后重新读取：

```text
Conversation
pending-confirmation
相关业务数据
```

---

### T28 用户侧 Handoff 与人工等待

实现：

```text
HANDOFF_PENDING
HUMAN_ACTIVE
CLOSED
```

用户端 UI。

人工阶段启用 polling：

```text
Conversation
Messages
```

支持：

```text
等待人工
人工客服已接入
HUMAN Message
服务结束
```

---

## Round 3 验收

至少跑通三个场景。

### Agent 政策咨询

```text
USER
→ AGENT
```

### Agent 普通售后

```text
USER
→ AGENT
→ Confirmation
→ Confirm
→ AfterSalesCase
```

### 转人工

```text
USER
→ request_handoff
→ HANDOFF_PENDING
```

页面刷新后：

```text
Conversation
Messages
Pending Confirmation
Handoff 状态
```

必须可以恢复。

---

# 7. Round 4：客服人工处理闭环

本轮集中实现整个 Support App。

---

### T29 Handoff 工作台

实现：

```text
Handoff Queue
Handoff Detail
业务上下文
接单
```

队列展示：

```text
全部 PENDING
+
当前客服自己的 PROCESSING
```

详情展示：

```text
Conversation
OrderItem
Order Context
AfterSalesCase
Handoff Summary
```

---

### T30 HUMAN 对话

实现：

```text
HUMAN Message
USER Message polling
```

支持：

```text
Handoff accept
→ Conversation HUMAN_ACTIVE
→ USER / HUMAN 同一 Conversation
```

---

### T31 人工审核

实现：

```text
MANUAL_REVIEW approve
MANUAL_REVIEW reject

Warranty REPAIR
Warranty REPLACEMENT
Warranty reject

resolution_summary
Handoff close
```

人工操作区根据服务端状态动态展示。

---

## Round 4 验收

至少跑通：

### 普通转人工

```text
用户要求人工
→ 客服队列出现 Ticket
→ 客服接单
→ HUMAN 对话
→ close
```

### Warranty ALLOW

```text
Agent
→ Confirmation
→ WARRANTY_SERVICE / PENDING
→ Handoff
→ 客服接单
→ REPAIR / REPLACEMENT
→ close
```

### MANUAL_REVIEW

至少验证：

```text
approve
reject
```

两条路径。

同时验证两个客服竞争接单时只有一个成功。

---

# 8. Round 5：端到端验收与阶段收口

---

### T32 Phase 4 整体验收

完成五条核心 Demo。

#### D1 页面普通售后

```text
订单
→ 普通售后
→ 售后记录
```

#### D2 Agent 政策咨询

```text
USER
→ Agent Knowledge
→ Answer
```

#### D3 Agent 普通售后

```text
Agent
→ Confirmation
→ AfterSalesCase
```

#### D4 Warranty + Human Review

```text
Agent
→ Confirmation
→ Handoff
→ HUMAN
→ Warranty Review
→ Close
```

#### D5 用户主动转人工

```text
request_handoff
→ SupportAgent
→ HUMAN
→ Close
```

---

### T32 同时完成基础 UI 收口

统一：

```text
Loading
Empty
Error
Status Tag
Message 样式
Confirmation Card
表单错误
按钮禁用
```

仅进行必要的界面整理。

不进行大规模视觉重构。

---

### T33 Phase 4 文档收口

更新：

```text
README.md
docs/architecture/frontend-architecture.md
docs/interaction/interaction-design.md
docs/interaction/user-interaction-design.md
docs/interaction/support-interaction-design.md
docs/interaction/frontend-state-design.md
```

如实现过程中没有改变设计，则只更新实际完成状态。

新增：

```text
docs/reports/phase4-acceptance-2026-xx-xx.md
```

记录：

```text
前端构建结果
后端 pytest
PostgreSQL acceptance
核心 Demo
已知限制
Phase 4 最终状态
```

---

# 9. 每轮共同测试要求

每轮完成后至少执行：

## 前端

```text
npm run build
```

如果已经建立自动测试，则运行现有前端测试。

## 后端

涉及 API 集成时至少运行相关后端测试。

Round 5 再执行完整：

```text
python -m pytest -q
```

以及 PostgreSQL acceptance。

---

# 10. 后端修改原则

Phase 4 原则上不增加新的后端业务功能。

如果前端实现中发现：

```text
已有 API 与冻结文档不一致
已有契约存在明确 bug
无法完成已经冻结的交互
```

则：

```text
停止该局部功能继续堆前端 workaround
→ 明确记录契约缺口
→ 做最小后端修复
→ 补测试
```

不得为了前端方便：

```text
复制业务规则到 TypeScript
绕过权限
自行修改业务状态
硬编码 Seed 数据
```

---

# 11. Phase 4 不做

整个 Phase 4 都不实现：

```text
SSE
WebSocket
Token Streaming

生产认证
JWT
OAuth
复杂 RBAC

完整电商商城
支付
物流
真实退款
维修履约
换新履约

客服团队
自动派单
SLA

Agent ToolCall Trace
LLM Observability

RAG
Vector Database
Multi-Agent
```

---

# 12. 阶段完成标准

满足以下条件后 Phase 4 才可以冻结：

1. 用户可以通过浏览器完成订单与普通售后；
2. 用户可以使用 Agent 进行多轮咨询；
3. Confirmation 可以正确确认、取消和刷新恢复；
4. Agent 可以转人工；
5. 用户可以看到人工接入和 HUMAN Message；
6. 客服可以恢复自己的处理中 Handoff；
7. 客服可以进行人工质保审核；
8. MANUAL_REVIEW 两条路径可运行；
9. Handoff 与 Conversation 可以正确关闭；
10. 页面刷新不会丢失关键服务端状态；
11. 五条核心 Demo 全部通过；
12. 前端 build 和后端完整测试通过；
13. 文档与实际实现一致。

Phase 4 完成后，再根据真实使用体验决定是否进入：

```text
实时通信
生产认证
RAG
可观测性
真实履约
```

等后续阶段。