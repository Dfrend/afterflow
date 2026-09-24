# 当前系统架构

本文记录仓库当前已实现的系统边界。Conversation Core 和转人工状态机已实现；Agent Runtime、Tool、LLM、RAG 和完整人工客服系统尚未实现。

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
- **Conversation Core**：`ConversationService` 经 Repository 管理用户会话、USER/AGENT/SYSTEM/HUMAN 消息、所有权与状态校验。`HandoffService` 原子地推进 Conversation 与 HandoffTicket 状态。基础 `/conversations` REST API 只接受 USER 消息，不触发 Agent 或 LLM；Handoff 暂无 HTTP 管理接口。
- **Exception**：`app/core/exceptions.py` 定义业务异常；`app/core/exception_handlers.py` 集中处理业务、HTTP、知识加载和未知异常。
- **Database**：SQLAlchemy 2.x ORM、统一 Settings/环境变量、请求级 Session 和 PostgreSQL。`app/db/init_db.py` 使用 `Base.metadata.create_all()` 创建包含 Conversation Core 的表，并执行已有结构的兼容升级；项目当前没有 Alembic。
- **Tests**：pytest 覆盖模型、API、Service、异常、知识解析和端到端售后链路；真实 PostgreSQL Seed 验收由环境变量显式启用。

## 分层职责

- **API**：解析 HTTP 参数、获取开发环境当前用户、调用 Service，并以 Pydantic Schema 序列化响应；不承担售后规则。
- **Service**：组合 Repository/其他 Service，负责权限、业务规则和业务流程。售后资格由 `AfterSalesService.check_eligibility()` 判断；创建分别由 `create_self_service_case()` 和 `create_warranty_case()` 处理。
- **Repository**：封装 ORM 查询、关联加载和持久化，不作权限或业务决策。
- **Model**：描述 PostgreSQL 中的业务数据、约束和 ORM 关系，不放复杂业务逻辑。
- **Knowledge Markdown**：政策、说明书和排障知识的文件来源；正文不硬编码在 Python 服务中。
- **Exception Handler**：将业务异常统一映射到 HTTP 状态及 `{error: {code, message, details}}`。请求参数校验仍由框架处理。

当前身份机制仅用于开发和测试：受保护 API 从 `X-User-Id` 读取数据库用户。它不是正式认证，不能用于生产环境。

## 下一阶段 Agent / Tool 边界（尚未实现）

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

未来 Agent 只能通过 Tool 调用 Service，不直接访问数据库、ORM Model 或 Repository；不自行判断权限、不计算质保期限、不实现重复申请规则。确定性业务事实与规则继续由 Service 负责。以上是开发约束，不表示当前仓库已有 Agent 或 Tool。
