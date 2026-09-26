# 当前系统架构

本文记录仓库当前已实现的系统边界。Conversation Core、转人工状态机、Agent Runtime、只读 Tool、普通售后和质保提交 WRITE Tool、DeepSeek Provider 与 Confirmation 执行链路已实现；RAG 和完整人工客服系统尚未实现。

## 总体结构

```text
HTTP Client
    ↓
FastAPI API
    ↓
Service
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

- **Order**：`/orders`、`OrderService` 和 `OrderRepository` 提供用户订单列表、订单详情及所有权校验。订单查询会预加载订单项和商品。
- **Product**：`/products/{product_id}`、`ProductService` 和 `ProductRepository` 提供商品基础信息，包括品牌、型号、类别和质保月数。
- **AfterSales**：`AfterSalesService` 负责确定性基础资格、普通售后自助创建、受控的 `WARRANTY_SERVICE` 创建、用户售后列表/详情及订单项进行中售后查询。`POST /after-sales` 仅接受 `REFUND`、`EXCHANGE`、`RETURN_REFUND`。质保创建时 `warranty_resolution=null`；`REPAIR` / `REPLACEMENT` 表示人工最终处理方式，当前未实现人工审核流程。
- **Knowledge / Policy**：当前真实名称是 `KnowledgeService`，不是独立的 `PolicyService`。它读取根目录 `knowledge/` 中带 YAML Front Matter 的 Markdown，支持 metadata 过滤和商品相关知识查询，不判断政策适用结果。
- **Conversation Core**：`ConversationService` 经 Repository 管理用户会话、USER/AGENT/SYSTEM/HUMAN 消息、所有权与状态校验。`HandoffService` 原子地推进 Conversation 与 HandoffTicket 状态。`ConversationInteractionService` 先提交 USER 消息，再按会话状态决定是否启动 Agent；Handoff 暂无 HTTP 管理接口。
- **Confirmation**：`ConfirmationService` 经 Repository 持久化经 Tool Schema 校验的固定参数，管理每个会话最多一个 `PENDING` 请求及取消/终态转换。`ConfirmationExecutionService` 在独立外层事务中执行冻结的普通售后或质保 Tool；质保成功时原子提交售后记录、HandoffTicket、会话状态、`EXECUTED` 和 SYSTEM 消息。读取、确认和取消 API 均校验所有权。
- **Warranty Workflow**：`WarrantyWorkflowService` 组合现有 AfterSalesService 与 HandoffService。`ALLOW` 创建正式质保单并转人工；`MANUAL_REVIEW` 只创建 HandoffTicket；`DENY` 不写入。建单后转人工失败强制回滚确认执行的整个外层事务。
- **Agent**：`LLMClient` 抽象、`ContextBuilder`、`AgentRuntime`、`ToolRegistry`、七个只读 Tool 与 `create_self_service_case`、`submit_warranty_service` 两个 WRITE Tool 组成单 Tool Call 循环。Runtime 在 WRITE 提议时只创建 ConfirmationRequest 和提示，不立即执行。DeepSeek Provider 实现真实 LLM 适配，默认测试使用 Fake LLM。转人工状态只保存 USER 消息。
- **Exception**：`app/core/exceptions.py` 定义业务异常；`app/core/exception_handlers.py` 集中处理业务、HTTP、知识加载和未知异常。
- **Database**：SQLAlchemy 2.x ORM、统一 Settings/环境变量、请求级 Session 和 PostgreSQL。`app/db/init_db.py` 使用 `Base.metadata.create_all()` 创建包含 Conversation 与 Confirmation Core 的表，并执行已有结构的兼容升级；项目当前没有 Alembic。
- **Tests**：pytest 覆盖模型、API、Service、异常、知识解析和端到端售后链路；真实 PostgreSQL Seed 验收由环境变量显式启用。

## 分层职责

- **API**：解析 HTTP 参数、获取开发环境当前用户、调用 Service，并以 Pydantic Schema 序列化响应；不承担售后规则。
- **Service**：组合 Repository/其他 Service，负责权限、业务规则和业务流程。售后资格由 `AfterSalesService.check_eligibility()` 判断；创建分别由 `create_self_service_case()` 和 `create_warranty_case()` 处理。
- **Repository**：封装 ORM 查询、关联加载和持久化，不作权限或业务决策。
- **Model**：描述 PostgreSQL 中的业务数据、约束和 ORM 关系，不放复杂业务逻辑。
- **Knowledge Markdown**：政策、说明书和排障知识的文件来源；正文不硬编码在 Python 服务中。
- **Exception Handler**：将业务异常统一映射到 HTTP 状态及 `{error: {code, message, details}}`。请求参数校验仍由框架处理。

当前身份机制仅用于开发和测试：受保护 API 从 `X-User-Id` 读取数据库用户。它不是正式认证，不能用于生产环境。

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

当前 Agent 只能通过 Tool 调用 Service，不直接访问数据库、ORM Model 或 Repository；不自行判断权限、不计算质保期限、不实现重复申请规则。确定性业务事实与规则继续由 Service 负责。普通售后与质保 WRITE Tool 必须通过独立 Confirmation API 执行；其他 WRITE/CONTROL Tool、完整 Handoff Tool、人工最终审核、RAG/向量数据库、SSE/WebSocket、完整人工客服系统尚未实现。

DeepSeek 偶发返回多个 Tool Call 时，Provider 拒绝整个响应，Runtime 安全重试一次后失败返回，不执行任何并行调用。System Prompt 对当前能力、显式确认和知识引用设边界，模型回答仍需按实际 ToolResult 核对；Seed 耳机排障文档现含单侧无声条目。
