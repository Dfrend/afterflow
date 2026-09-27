# 当前系统架构

本文记录仓库当前已实现的系统边界。Phase 1–4 的确定性售后、Conversation / Agent、Handoff / Human Review 和 Web User / Support UI 已完成；Phase 5 Agent Quality Engineering 已完成并冻结。T41 验收确认 Phase 1–4 业务回归通过，但真实模型自然语言质量仍存在已知问题。开发 Header 不构成生产认证，系统不执行真实售后履约；RAG 和完整人工客服平台尚未实现。

## 总体结构

```text
Browser
├─ User App
└─ Support App
       ↓
React + TypeScript + Vite
React Router + TanStack Query + Ant Design
       ↓
FastAPI API
       ↓
Service Layer
       ↓
Agent Runtime / Business Services
       ↓
Repository
       ↓
PostgreSQL
```

知识查询使用独立的文件链路，不经过数据库 Repository：

```text
knowledge/**/*.md
    ↓
KnowledgeService
    ↓
/knowledge API 或其他 Service 调用方
```

售后、订单和商品 API 返回 Pydantic Schema；Service 调用 Repository 读取或写入 ORM Model。知识 Service 扫描、校验并查询 Markdown 文件。业务异常由 Service 表达，再由 FastAPI 全局处理器映射为统一 HTTP 错误响应。

## 当前模块

- **Frontend**：`frontend/` 是单一 React + TypeScript + Vite 工程，包含 React Router 的 User/Support 路由、Ant Design 页面、统一 API Client 与 ApiError、基于 sessionStorage 的开发身份、TanStack Query 查询/Mutation。用户端在 HANDOFF_PENDING/HUMAN_ACTIVE 时轮询 Conversation 与 Messages；客服端只在当前 PROCESSING/HUMAN_ACTIVE Ticket 详情和消息上轮询。副作用 Mutation 不自动重试。
- **Order**：`/orders`、`OrderService` 和 `OrderRepository` 提供用户订单列表、订单详情及所有权校验。订单查询会预加载订单项和商品。
- **Product**：`/products/{product_id}`、`ProductService` 和 `ProductRepository` 提供商品基础信息，包括品牌、型号、类别和质保月数。
- **AfterSales**：`AfterSalesService` 负责确定性基础资格、普通售后自助创建、受控的 `WARRANTY_SERVICE` 创建、用户售后列表/详情及订单项进行中售后查询。`POST /after-sales` 仅接受 `REFUND`、`EXCHANGE`、`RETURN_REFUND`。质保创建时 `warranty_resolution=null`；HumanReviewService 可将待审质保记录批准为 `PROCESSING / REPAIR|REPLACEMENT` 或拒绝为 `REJECTED / null`，不执行实际履约。
- **Knowledge / Policy**：当前真实名称是 `KnowledgeService`，不是独立的 `PolicyService`。它读取根目录 `knowledge/` 中带 YAML Front Matter 的 Markdown，支持 metadata 过滤和商品相关知识查询，不判断政策适用结果。
- **Conversation Core**：`ConversationService` 经 Repository 管理用户会话、USER/AGENT/SYSTEM/HUMAN 消息、所有权与状态校验。`HandoffService` 原子地推进 Conversation 与 HandoffTicket 状态。`ConversationInteractionService` 先提交 USER 消息，再按会话状态决定是否启动 Agent；`request_handoff` 经 HandoffWorkflowService 原子清理旧待确认项、创建 Ticket、写 SYSTEM 通知并终止 Agent。`/support/handoffs` 提供所有待接单 Ticket 和当前客服自己的处理中 Ticket；详情、消息、审核及关闭继续检查 assignee 权限。Handoff 详情只向获授权客服返回关联父订单的状态和时间上下文。
- **Confirmation**：`ConfirmationService` 经 Repository 持久化经 Tool Schema 校验的固定参数，管理每个会话最多一个 `PENDING` 请求及取消/终态转换。`GET /conversations/{id}/pending-confirmation` 按 Conversation 所有权返回该请求或 `confirmation=null`，只读且不改变状态。`ConfirmationExecutionService` 在独立外层事务中执行冻结的普通售后或质保 Tool；质保成功时原子提交售后记录、HandoffTicket、会话状态、`EXECUTED` 和 SYSTEM 消息。读取、确认和取消 API 均校验所有权。
- **Warranty Workflow**：`WarrantyWorkflowService` 组合现有 AfterSalesService 与 HandoffService。`ALLOW` 创建正式质保单并转人工；`MANUAL_REVIEW` 只创建 HandoffTicket；`DENY` 不写入。建单后转人工失败强制回滚确认执行的整个外层事务。
- **Agent**：`LLMClient` 抽象、`ContextBuilder`、`AgentRuntime`、`ToolRegistry`、七个只读 Tool、两个需确认 WRITE Tool 和唯一 CONTROL Tool `request_handoff` 组成单 Tool Call 循环。Runtime 在 WRITE 提议时只创建 ConfirmationRequest；成功的 terminal Handoff Tool 返回已持久化 SYSTEM 通知并停止 LLM。DeepSeek Provider 实现真实 LLM 适配，默认测试使用 Fake LLM。
- **Agent Quality / Observability**：一次 Turn 持久化为可查询的 AgentRun / AgentStep，并记录 Provider Attempt、Tool Validation / Execution、Guard 和结构化错误；Trace 关联触发 USER Message、最终消息、Confirmation 与 Handoff。Proposal、Confirmation Execution 和业务结果分别记录，Agent CONTROL Handoff 与 Confirmation Workflow Handoff 可区分。观测写入失败不改变原业务结果，也不保存 `reasoning_content` 或凭据。
- **Agent Evaluation**：`evals/` 提供版本化 Dataset / Fixture、显式真实模型 Eval Runner、Tool / Runtime / Confirmation / Handoff / Business State / Grounding 等核心 Evaluator、JSON / Markdown 指标报告及离线 Baseline / Candidate Regression。Real-model Eval 不进入默认 pytest；自然语言 Grounding 的部分结果为 `NEEDS_REVIEW`，不是 PASS。
- **Exception**：`app/core/exceptions.py` 定义业务异常；`app/core/exception_handlers.py` 集中处理业务、HTTP、知识加载和未知异常。
- **Database**：SQLAlchemy 2.x ORM、统一 Settings/环境变量、请求级 Session 和 PostgreSQL。`app/db/init_db.py` 使用 `Base.metadata.create_all()` 创建包含 Conversation 与 Confirmation Core 的表，并执行已有结构的兼容升级；项目当前没有 Alembic。
- **Tests**：pytest 覆盖模型、API、Service、异常、知识解析和端到端售后链路；真实 PostgreSQL Seed 验收由环境变量显式启用。

- **DevIdentity**：开发期 `GET /dev/identities` 经 DevIdentityService 和 Repository 返回 User/SupportAgent 的 `id`、`name`；只在 `APP_ENV=development` 提供，不是认证 API。

## Phase 状态

| 阶段 | 能力 | 状态 |
| --- | --- | --- |
| Phase 1 | 基础确定性售后业务 | 完成 |
| Phase 2 | Conversation + Agent Runtime | 完成 |
| Phase 3 | Handoff + Human Review | 完成 |
| Phase 4 | Web Interaction | 完成并冻结 |
| Phase 5 | Agent Quality Engineering | 完成并冻结；验收见 [T41 报告](../reports/t41-phase5-acceptance-2026-09-27.md) |

## 分层职责

- **API**：解析 HTTP 参数、获取开发环境当前用户、调用 Service，并以 Pydantic Schema 序列化响应；不承担售后规则。
- **Service**：组合 Repository/其他 Service，负责权限、业务规则和业务流程。售后资格由 `AfterSalesService.check_eligibility()` 判断；创建分别由 `create_self_service_case()` 和 `create_warranty_case()` 处理。
- **Repository**：封装 ORM 查询、关联加载和持久化，不作权限或业务决策。
- **Model**：描述 PostgreSQL 中的业务数据、约束和 ORM 关系，不放复杂业务逻辑。
- **Knowledge Markdown**：政策、说明书和排障知识的文件来源；正文不硬编码在 Python 服务中。
- **Exception Handler**：将业务异常统一映射到 HTTP 状态及 `{error: {code, message, details}}`。请求参数校验仍由框架处理。

当前身份机制仅用于开发和测试：受保护 API 从 `X-User-Id` 读取数据库用户，人工 API 使用独立的 `X-Support-Agent-Id`。`GET /dev/identities` 只提供开发身份选择数据，不会改变 Header 身份校验，也不能用于生产认证。

## Agent / Tool 边界

```text
User
  ↓
Agent
  ↓
Tool Layer
  ↓
Service
  ↓
Repository
  ↓
PostgreSQL
```

当前 Agent 只能通过 Tool 调用 Service，不直接访问数据库、ORM Model 或 Repository；不自行判断权限、不计算质保期限、不实现重复申请规则。普通售后与质保 WRITE Tool 必须经独立 Confirmation API 执行。除 `request_handoff` 外的其他 WRITE/CONTROL Tool、生产身份认证、真实退款/维修/换新履约、RAG/向量数据库、SSE/WebSocket 和完整人工客服系统尚未实现。

DeepSeek 偶发返回多个 Tool Call 时，Provider 拒绝整个响应，Runtime 安全重试后仍失败则 fail-closed，不执行任何被拒绝调用。T41 真实 DeepSeek Eval 为 `0 PASS / 1 FAIL / 0 INVALID / 13 NEEDS_REVIEW`：质保提案有 Knowledge 使用缺口；部分自然语言 Grounding 需人工复核。Knowledge Front Matter 数值 `product_id` 与 Seed 存在耦合，Eval Fixture 要求与已有活跃 Conversation 隔离；未配置价格时 Estimated Cost 为 unknown。详细指标和限制见 [T41 Phase 5 验收报告](../reports/t41-phase5-acceptance-2026-09-27.md)。这些结果不表示所有 Agent Case 通过或系统达到生产级。
