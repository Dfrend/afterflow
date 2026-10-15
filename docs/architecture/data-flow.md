# 数据流说明

## 当前已实现数据流

业务 API 采用：

```text
HTTP Request → API → Service → Repository → PostgreSQL
```

知识 API 采用：

```text
HTTP Request → Knowledge API → KnowledgeService → knowledge/**/*.md
```

售后 Service 使用确定性代码读取订单、商品和售后记录；不调用 Agent/LLM。`check_eligibility()` 只判断基础资格，不接收故障描述。公开 `POST /after-sales` 经 `create_self_service_case()` 仅创建 `REFUND`、`EXCHANGE`、`RETURN_REFUND`；受控的 `create_warranty_case()` 由已确认的 Agent 质保工作流调用，仅在基础资格 `ALLOW` 时创建 `WARRANTY_SERVICE / PENDING / warranty_resolution=null`。HumanReviewService 可审核为 `PROCESSING / REPAIR|REPLACEMENT` 或 `REJECTED / null`，不会执行真实履约。详见 [architecture.md](architecture.md) 与 [SERVICE_CONTRACTS.md](../product/SERVICE_CONTRACTS.md)。

Conversation 消息 POST 流程为 `X-User-Id → Conversation API → ConversationInteractionService → ConversationService → Repository → PostgreSQL`。USER 消息先独立提交；若状态为 `AGENT_ACTIVE`，再通过 `AgentRuntime → ContextBuilder / DeepSeek LLM / ToolRegistry → 只读 Tool → 业务 Service` 生成回复，最终经 ConversationService 独立提交 AGENT 消息。`HANDOFF_PENDING` 和 `HUMAN_ACTIVE` 只保存 USER 消息，不运行 Agent；`CLOSED` 拒绝写入。Agent 失败不回滚 USER 消息。Agent 的 `request_handoff` 经 HandoffWorkflowService 在一个事务内取消旧待确认项、创建 Ticket、切换 Conversation 并写 SYSTEM 通知；客服通过 `/support/handoffs` 接单，在相同 Conversation 写 HUMAN 消息并执行人工审核/关闭。

普通售后写入链路为 `LLM Tool Call → AgentRuntime 参数校验 → CreateSelfServiceCaseTool 可信摘要 → ConfirmationService`，只创建 `PENDING` 请求和 AGENT 确认提示，不立即执行 Tool。`POST /confirmations/{id}/confirm` 经 `ConfirmationExecutionService` 锁定会话和请求，读取冻结参数，再执行 `ToolRegistry → CreateSelfServiceCaseTool → AfterSalesService`；售后记录、Confirmation 终态和最终 AGENT Message 在外层事务中一起提交。成功为 `EXECUTED`，业务失败为 `FAILED`；结果消息确定性生成，不在业务写入期间调用 LLM。取消将 `PENDING` 改为 `CANCELLED`，不执行 Tool。所有确认 API 均校验会话所有权，确认/取消请求不能重交业务参数。

质保链路为 `LLM 只读查询订单/资格/排障知识 → submit_warranty_service 提议 → PENDING ConfirmationRequest`。确认后，`ConfirmationExecutionService` 在同一外层事务内调用 `WarrantyWorkflowService → AfterSalesService + HandoffService`。`ALLOW` 创建 `WARRANTY_SERVICE / PENDING`、`HandoffTicket / PENDING` 并切换会话为 `HANDOFF_PENDING`；`MANUAL_REVIEW` 只转人工，不创建正式质保单；`DENY` 不写业务记录。成功时确认状态为 `EXECUTED`，结果由 SYSTEM Message 确定性告知，不再调用 LLM；任一步失败时外层事务回滚，避免售后单与转人工状态不一致。

## Phase 4 Web 交互数据流（已实现并冻结）

浏览器中 User App 与 Support App 位于同一个 React/Vite 前端；两者通过统一 API Client 调用 FastAPI，再由 Service、Repository 访问 PostgreSQL。KnowledgeService 仍直接读取 Knowledge Markdown；AgentRuntime 使用 DeepSeek Provider（测试可替换 Fake LLM）。

```text
User → /user/* → X-User-Id → FastAPI → User Services
SupportAgent → /support/* → X-Support-Agent-Id → FastAPI → HumanReviewService
```

当前主流程：

- **User → Agent**：Conversation 处于 AGENT_ACTIVE 时，USER Message 持久化后触发 AgentRuntime；读取 Tool 可访问订单、售后及 Knowledge Service。HANDOFF_PENDING/HUMAN_ACTIVE 仅保存 USER Message，不再启动 Agent。
- **Agent → Confirmation**：普通售后或正式质保 WRITE Tool 先生成 PENDING Confirmation 与 frozen arguments；用户只能经 Confirmation Card 显式 confirm/cancel。Confirm 由 ConfirmationExecutionService 执行冻结参数并刷新服务端状态。
- **Agent → Handoff**：Agent 的 request_handoff 或已确认的质保工作流通过 HandoffWorkflow 创建 Ticket、写 SYSTEM Message 并将 Conversation 置为 HANDOFF_PENDING。
- **SupportAgent → Human Review**：客服读取 Handoff Queue、接单、在同一 Conversation 发送 HUMAN Message；MANUAL_REVIEW 可创建待审质保 Case 或终止拒绝，Warranty Review 决定 REPAIR/REPLACEMENT 或拒绝，之后单独关闭会话。
- **USER ↔ HUMAN**：Conversation 为 HUMAN_ACTIVE 时两端通过 HUMAN/USER Message API 通信。用户端在 HANDOFF_PENDING 与 HUMAN_ACTIVE 轮询 Conversation 和 Messages；客服端仅在当前 Ticket 为 PROCESSING 且 Conversation 为 HUMAN_ACTIVE 时轮询详情和 Messages，离开详情、失去访问权限或会话关闭后停止。

确认、接单、人工消息、审核和关闭的业务事实都由服务端状态决定；消息和副作用写入不由 Agent 以外的客户端绕过相应 API。

## Phase 4 冻结时的剩余限制

未实现生产认证、SSE/WebSocket/Token Streaming、真实退款/维修/换新履约、Agent ToolCall/LLM Trace 与完整可观测性、RAG/Vector DB、Multi-Agent，以及客服团队/自动派单/SLA。PROCESSING 表示售后正在处理或已决定维修/换新方式，不表示真实履约完成。


## Phase 6冻结后的Knowledge / Evidence流（2026-10-15）

上节是Phase4冻结时的历史限制；当前已实现Trace与PostgreSQL派生向量检索。

```text
Markdown → KnowledgeService(metadata验证) → KnowledgeChunker(H2/稳定ID)
         → KnowledgeIndexPipeline(Embedding + lexicalize) → Repository → PostgreSQL FTS/pgvector
Business Tool → Service验证身份 → Runtime当前Turn Scope
             → Knowledge Tool → RetrievalService(非空Scope过滤/三路Ranking)
             → KnowledgeEvidence[] → Agent answer/used_evidence_ids
             → Runtime当前Turn子集校验 → Trace → Retrieval/Evidence/Grounding Eval
```

get_related_knowledge保留直接Markdown metadata路径。CONTEXT/STORE缺失可信身份明确失败；PLATFORM显式固定平台，空Scope不退化全库。Confirmation/Handoff仍走既有独立事务，不由Knowledge推理驱动写入。冻结决定、R2–R4及Agent质量限制见T51报告。
