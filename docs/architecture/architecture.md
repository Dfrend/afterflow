# 当前系统架构

本文记录仓库当前已实现的系统边界。Phase 1–4 的确定性售后、Conversation / Agent、Handoff / Human Review 和 Web User / Support UI 已完成；Phase 5 Agent Quality Engineering 已完成并冻结。Phase 6于2026-10-15完成T51验收并以PASS WITH KNOWN LIMITATIONS冻结，当前Turn Evidence及检索/评测链路已实现；真实模型自然语言质量仍有已知问题。开发 Header 不构成生产认证，系统不执行真实售后履约；Knowledge 已建立 PostgreSQL FTS / pgvector 派生索引和独立 Retrieval Core；T46 已通过两个统一 Knowledge Tool 接入 Agent，T47已实现当前Turn的Evidence Attribution，T48/T49提供独立检索及Grounding评测；完整人工客服平台仍未实现。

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

Knowledge 的正文与 metadata 查询从 Markdown Source 读取；T44 建立的 Lexical / Vector Index 是可重建派生数据，经 Service 和 Repository 写入 PostgreSQL。T45 的独立 Retrieval Core 可读取这两类索引；T46 的 `search_knowledge` 通过 Tool 接入 Agent Runtime：

```text
knowledge/**/*.md ─→ KnowledgeService ─→ /knowledge API
        │
        └─→ KnowledgeChunk[] ─→ KnowledgeIndexPipeline ─→ PostgreSQL FTS + pgvector
                                                          ↑
                                     KnowledgeRetrievalService ──┘
                                                   ↑
                                      search_knowledge Tool / Agent Runtime
```

售后、订单和商品 API 返回 Pydantic Schema；Service 调用 Repository 读取或写入 ORM Model。知识 Service 扫描、校验并查询 Markdown 文件。业务异常由 Service 表达，再由 FastAPI 全局处理器映射为统一 HTTP 错误响应。

## 当前模块

- **Frontend**：`frontend/` 是单一 React + TypeScript + Vite 工程，包含 React Router 的 User/Support 路由、Ant Design 页面、统一 API Client 与 ApiError、基于 sessionStorage 的开发身份、TanStack Query 查询/Mutation。用户端在 HANDOFF_PENDING/HUMAN_ACTIVE 时轮询 Conversation 与 Messages；客服端只在当前 PROCESSING/HUMAN_ACTIVE Ticket 详情和消息上轮询。副作用 Mutation 不自动重试。
- **Order**：`/orders`、`OrderService` 和 `OrderRepository` 提供用户订单列表、订单详情及所有权校验。订单查询会预加载订单项和商品。
- **Product**：`/products/{product_id}`、`ProductService` 和 `ProductRepository` 提供商品基础信息，包括稳定 `knowledge_key`、品牌、型号和类别；购买时质保事实由订单项保存。
- **AfterSales**：`AfterSalesService` 负责确定性基础资格、普通售后自助创建、受控的 `WARRANTY_SERVICE` 创建、用户售后列表/详情及订单项进行中售后查询。`POST /after-sales` 仅接受 `REFUND`、`EXCHANGE`、`RETURN_REFUND`。质保创建时 `warranty_resolution=null`；HumanReviewService 可将待审质保记录批准为 `PROCESSING / REPAIR|REPLACEMENT` 或拒绝为 `REJECTED / null`，不执行实际履约。
- **Knowledge / Policy**：当前真实名称是 `KnowledgeService`，不是独立的 `PolicyService`。它读取根目录 `knowledge/` 中带 YAML Front Matter 的 Markdown，支持 metadata 过滤和商品相关知识查询，不判断政策适用结果。`KnowledgeIndexPipeline` 可从稳定 `KnowledgeChunk[]` 全量重建 PostgreSQL FTS / pgvector 索引；T45 增加独立 `KnowledgeRetrievalService` 和可观察的简单 Hybrid Ranking；T46 由 `get_related_knowledge` 与 `search_knowledge` 输出统一 `KnowledgeEvidence[]`，不判断政策适用结果。
- **Conversation Core**：`ConversationService` 经 Repository 管理用户会话、USER/AGENT/SYSTEM/HUMAN 消息、所有权与状态校验。`HandoffService` 原子地推进 Conversation 与 HandoffTicket 状态。`ConversationInteractionService` 先提交 USER 消息，再按会话状态决定是否启动 Agent；`request_handoff` 经 HandoffWorkflowService 原子清理旧待确认项、创建 Ticket、写 SYSTEM 通知并终止 Agent。`/support/handoffs` 提供所有待接单 Ticket 和当前客服自己的处理中 Ticket；详情、消息、审核及关闭继续检查 assignee 权限。Handoff 详情只向获授权客服返回关联父订单的状态和时间上下文。
- **Confirmation**：`ConfirmationService` 经 Repository 持久化经 Tool Schema 校验的固定参数，管理每个会话最多一个 `PENDING` 请求及取消/终态转换。`GET /conversations/{id}/pending-confirmation` 按 Conversation 所有权返回该请求或 `confirmation=null`，只读且不改变状态。`ConfirmationExecutionService` 在独立外层事务中执行冻结的普通售后或质保 Tool；质保成功时原子提交售后记录、HandoffTicket、会话状态、`EXECUTED` 和 SYSTEM 消息。读取、确认和取消 API 均校验所有权。
- **Warranty Workflow**：`WarrantyWorkflowService` 组合现有 AfterSalesService 与 HandoffService。`ALLOW` 创建正式质保单并转人工；`MANUAL_REVIEW` 只创建 HandoffTicket；`DENY` 不写入。建单后转人工失败强制回滚确认执行的整个外层事务。
- **Agent**：`LLMClient` 抽象、`ContextBuilder`、`AgentRuntime`、`ToolRegistry`、八个只读 Tool（含两个 Knowledge Tool）、两个需确认 WRITE Tool 和唯一 CONTROL Tool `request_handoff` 组成单 Tool Call 循环。Runtime 在 WRITE 提议时只创建 ConfirmationRequest；成功的 terminal Handoff Tool 返回已持久化 SYSTEM 通知并停止 LLM。DeepSeek Provider 实现真实 LLM 适配，默认测试使用 Fake LLM。
- **Agent Quality / Observability**：一次 Turn 持久化为可查询的 AgentRun / AgentStep，并记录 Provider Attempt、Tool Validation / Execution、Guard 和结构化错误；Trace 关联触发 USER Message、最终消息、Confirmation 与 Handoff。Proposal、Confirmation Execution 和业务结果分别记录，Agent CONTROL Handoff 与 Confirmation Workflow Handoff 可区分。观测写入失败不改变原业务结果，也不保存 `reasoning_content` 或凭据。
- **Agent Evaluation**：`evals/` 提供版本化 Dataset / Fixture、显式真实模型 Eval Runner、Tool / Runtime / Confirmation / Handoff / Business State / Grounding 等核心 Evaluator、JSON / Markdown 指标报告及离线 Baseline / Candidate Regression。Real-model Eval 不进入默认 pytest；自然语言 Grounding 的部分结果为 `NEEDS_REVIEW`，不是 PASS。
- **Exception**：`app/core/exceptions.py` 定义业务异常；`app/core/exception_handlers.py` 集中处理业务、HTTP、知识加载和未知异常。
- **Database**：SQLAlchemy 2.x ORM、统一 Settings/环境变量、请求级 Session 和 PostgreSQL。`app/db/init_db.py` 使用 `Base.metadata.create_all()` 创建业务、Conversation / Confirmation Core 与 KnowledgeChunkIndex 表；PostgreSQL 安装 pgvector 并建立 Lexical GIN、Vector HNSW 索引，然后执行已有结构的兼容升级；项目当前没有 Alembic。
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
| Phase 6 | Knowledge Retrieval / Evidence / Grounding | Frozen — PASS WITH KNOWN LIMITATIONS，见[T51](../reports/phase6-final-acceptance-2026-10-15.md) |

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

当前 Agent 只能通过 Tool 调用 Service，不直接访问数据库、ORM Model 或 Repository；不自行判断权限、不计算质保期限、不实现重复申请规则。普通售后与质保 WRITE Tool 必须经独立 Confirmation API 执行。除 `request_handoff` 外的其他 WRITE/CONTROL Tool、生产身份认证、真实退款/维修/换新履约、独立向量数据库、SSE/WebSocket 和完整人工客服系统尚未实现。

DeepSeek 偶发返回多个 Tool Call 时，Provider 拒绝整个响应，Runtime 安全重试后仍失败则 fail-closed，不执行任何被拒绝调用。T41 真实 DeepSeek Eval 为 `0 PASS / 1 FAIL / 0 INVALID / 13 NEEDS_REVIEW`：质保提案有 Knowledge 使用缺口；部分自然语言 Grounding 需人工复核。T41 验收时记录了 Knowledge Front Matter 数值 `product_id` 与 Seed 的耦合（T42 已迁移为稳定 Key）；未配置价格时 Estimated Cost 为 unknown。详细指标和限制见 [T41 Phase 5 验收报告](../reports/t41-phase5-acceptance-2026-09-27.md)。这些结果不表示所有 Agent Case 通过或系统达到生产级。


## Phase 6 集成数据流与查询边界

Markdown是知识正文和metadata的唯一编辑源。KnowledgeService解析六种KnowledgeType、五种Scope和稳定业务Key，KnowledgeChunker按H2分段、保留H3子段并使用稳定document_id:chunk_id；IndexPipeline调用EmbeddingProvider与Repository全量替换派生索引。PostgreSQL同时容纳FTS、pgvector和业务数据，实验Corpus使用独立schema，不引入独立Vector DB。

Business Tool经Service验证商品/本人订单 → Runtime建立一组一致的本轮Scope → search_knowledge选择CONTEXT/PLATFORM/STORE → KnowledgeRetrievalService进行非空精确过滤和Lexical/Vector/Hybrid查询 → KnowledgeEvidence[] → Agent返回answer/used_evidence_ids → Runtime验证当前Turn子集 → Trace → 确定性Retrieval/Evidence/Business Evaluator及自然语言NEEDS_REVIEW。

平台模式固定PLATFORM afterflow；商品/店铺缺少身份时返回Scope不足。切换、失败、Retry和跨Conversation不继承无关Scope，Knowledge正文不授予业务身份。get_related_knowledge保留经Service解析ID的确定性metadata路径。详情见Knowledge与Service Contracts文档。

当前简单Hybrid不具备可靠的无答案判定，仍有相似候选污染及长段词频偏置。Evidence引用合法也不等于自然语言答案已被自动验证。R2/R3/R4按T50.5保留；生产认证、履约、Streaming、LLM Judge、Memory、Multi-Agent均不在当前阶段。
