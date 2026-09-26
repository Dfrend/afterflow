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

售后 Service 使用确定性代码读取订单、商品和售后记录；不调用 Agent/LLM。`check_eligibility()` 只判断基础资格，不接收故障描述。公开 `POST /after-sales` 经 `create_self_service_case()` 仅创建 `REFUND`、`EXCHANGE`、`RETURN_REFUND`；受控的 `create_warranty_case()` 由已确认的 Agent 质保工作流调用，仅在基础资格 `ALLOW` 时创建 `WARRANTY_SERVICE / PENDING / warranty_resolution=null`。HumanReviewService 可审核为 `PROCESSING / REPAIR|REPLACEMENT` 或 `REJECTED / null`，不会执行真实履约。详见 [architecture.md](architecture.md) 与 [SERVICE_CONTRACTS.md](SERVICE_CONTRACTS.md)。

Conversation 消息 POST 流程为 `X-User-Id → Conversation API → ConversationInteractionService → ConversationService → Repository → PostgreSQL`。USER 消息先独立提交；若状态为 `AGENT_ACTIVE`，再通过 `AgentRuntime → ContextBuilder / DeepSeek LLM / ToolRegistry → 只读 Tool → 业务 Service` 生成回复，最终经 ConversationService 独立提交 AGENT 消息。`HANDOFF_PENDING` 和 `HUMAN_ACTIVE` 只保存 USER 消息，不运行 Agent；`CLOSED` 拒绝写入。Agent 失败不回滚 USER 消息。Agent 的 `request_handoff` 经 HandoffWorkflowService 在一个事务内取消旧待确认项、创建 Ticket、切换 Conversation 并写 SYSTEM 通知；客服通过 `/support/handoffs` 接单，在相同 Conversation 写 HUMAN 消息并执行人工审核/关闭。

普通售后写入链路为 `LLM Tool Call → AgentRuntime 参数校验 → CreateSelfServiceCaseTool 可信摘要 → ConfirmationService`，只创建 `PENDING` 请求和 AGENT 确认提示，不立即执行 Tool。`POST /confirmations/{id}/confirm` 经 `ConfirmationExecutionService` 锁定会话和请求，读取冻结参数，再执行 `ToolRegistry → CreateSelfServiceCaseTool → AfterSalesService`；售后记录、Confirmation 终态和最终 AGENT Message 在外层事务中一起提交。成功为 `EXECUTED`，业务失败为 `FAILED`；结果消息确定性生成，不在业务写入期间调用 LLM。取消将 `PENDING` 改为 `CANCELLED`，不执行 Tool。所有确认 API 均校验会话所有权，确认/取消请求不能重交业务参数。

质保链路为 `LLM 只读查询订单/资格/排障知识 → submit_warranty_service 提议 → PENDING ConfirmationRequest`。确认后，`ConfirmationExecutionService` 在同一外层事务内调用 `WarrantyWorkflowService → AfterSalesService + HandoffService`。`ALLOW` 创建 `WARRANTY_SERVICE / PENDING`、`HandoffTicket / PENDING` 并切换会话为 `HANDOFF_PENDING`；`MANUAL_REVIEW` 只转人工，不创建正式质保单；`DENY` 不写业务记录。成功时确认状态为 `EXECUTED`，结果由 SYSTEM Message 确定性告知，不再调用 LLM；任一步失败时外层事务回滚，避免售后单与转人工状态不一致。

## 后续能力（尚未实现）

当前 Agent 注册七个只读 Tool、两个需确认的 WRITE Tool 和唯一的 `request_handoff` CONTROL Tool；人工 REST API 提供最小接管与审核闭环。Tool 不复制权限、质保期或重复申请规则。`LLMClient` 抽象提供 Fake LLM 和 DeepSeek Provider，ToolResult 不持久化。尚未实现生产认证、其他 WRITE/CONTROL Tool、完整客服平台、真实退款/维修/换新履约、RAG/向量数据库、SSE 和 WebSocket。
