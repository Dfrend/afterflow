# 项目开发约定

- 遵守 `API → Service → Repository → Database`；Service 承担权限、业务规则与流程，Repository 只访问数据。KnowledgeService 直接读取 Markdown 文件。
- API 和其他调用方通过 Service 使用业务能力；不要绕过 Service 直接查询数据库。
- 未来 Agent 通过 Tool 调用 Service；不得直接访问 ORM、Repository 或 PostgreSQL，也不得把确定性权限、质保期限或重复申请规则复制到 Prompt/LLM 判断。
- 修改前先阅读相关 Service、测试和文档；新增业务行为必须补测试，避免无关重构。
- 修改业务规则时同步更新 `docs/BUSINESS_RULES.md`；修改 Service 契约时更新 `docs/SERVICE_CONTRACTS.md`；修改数据模型时更新当前权威文档 `docs/data-model.md`；修改知识 metadata/目录/查询约定时更新 `docs/KNOWLEDGE.md`。
- 不要把未实现的 Agent Runtime、Tool、LLM、RAG、完整人工客服系统或 PolicyService 写成当前能力；Conversation Core 和 HandoffService 已实现。
