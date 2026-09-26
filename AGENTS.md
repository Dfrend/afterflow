# 项目开发约定

- 遵守 `API → Service → Repository → Database`；Service 承担权限、业务规则与流程，Repository 只访问数据。KnowledgeService 直接读取 Markdown 文件。
- API 和其他调用方通过 Service 使用业务能力；不要绕过 Service 直接查询数据库。
- Agent 通过 Tool 调用 Service；不得直接访问 ORM、Repository 或 PostgreSQL，也不得把确定性权限、质保期限或重复申请规则复制到 Prompt/LLM 判断。
- 修改前先阅读相关 Service、测试和文档；新增业务行为必须补测试，避免无关重构。
- 修改业务规则时同步更新 `docs/BUSINESS_RULES.md`；修改 Service 契约时更新 `docs/SERVICE_CONTRACTS.md`；修改数据模型时更新当前权威文档 `docs/data-model.md`；修改知识 metadata/目录/查询约定时更新 `docs/KNOWLEDGE.md`。
- Conversation Core、HandoffService、Confirmation Core、LLMClient 抽象、ContextBuilder、ToolRegistry、只读 Tool、普通售后和质保提交 WRITE Tool、AgentRuntime、DeepSeek Provider 与 Conversation API 集成已实现。普通售后与质保写入须由用户经独立 Confirmation API 确认；质保工作流在一个外层事务中组合售后创建和转人工，`MANUAL_REVIEW` 只转人工。默认测试使用 Fake LLM，显式 Smoke 入口可调用真实模型。不要把尚未实现的其他 WRITE/CONTROL Tool、完整 Handoff Tool、人工最终审核、RAG/向量数据库、SSE/WebSocket、完整人工客服系统或 PolicyService 写成当前能力。DeepSeek 偶发多 Tool Call 必须整体拒绝，不能只执行第一个。
