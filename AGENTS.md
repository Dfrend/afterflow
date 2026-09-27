# 项目开发约定

- 遵守 `API → Service → Repository → Database`；Service 承担权限、业务规则与流程，Repository 只访问数据。KnowledgeService 直接读取 Markdown 文件。
- API 和其他调用方通过 Service 使用业务能力；不要绕过 Service 直接查询数据库。
- Agent 通过 Tool 调用 Service；不得直接访问 ORM、Repository 或 PostgreSQL，也不得把确定性权限、质保期限或重复申请规则复制到 Prompt/LLM 判断。
- 修改前先阅读相关 Service、测试和文档；新增业务行为必须补测试，避免无关重构。
- 修改业务规则时同步更新 `docs/product/BUSINESS_RULES.md`；修改 Service 契约时更新 `docs/product/SERVICE_CONTRACTS.md`；修改数据模型时更新当前权威文档 `docs/architecture/data-model.md`；修改知识 metadata/目录/查询约定时更新 `docs/product/KNOWLEDGE.md`。
- 已实现 Conversation Core、Handoff 状态机、Confirmation Core、Agent Runtime、Fake/DeepSeek LLM、七个只读 Tool、普通售后与质保提交 WRITE Tool，以及唯一 Agent CONTROL Tool `request_handoff`。所有售后/质保写入仍须经独立 Confirmation API。`ALLOW` 质保在外层事务中创建待审申请并转人工；`MANUAL_REVIEW` 只转人工，人工可单独批准基础资格或终止拒绝。HumanReviewService 和 `/support/handoffs` 提供最小队列、接单、HUMAN 对话、质保审核与工单关闭能力。开发身份头 `X-User-Id`、`X-Support-Agent-Id` 不是生产认证。默认测试使用 Fake LLM，显式 Smoke 可调用真实模型。不要把其他 WRITE/CONTROL Tool、生产认证、完整客服平台、真实退款/维修/换新履约、RAG/向量数据库、SSE/WebSocket 或 PolicyService 写成当前能力。DeepSeek 多 Tool Call 必须整体拒绝，不能只执行第一个。
