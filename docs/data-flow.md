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

售后 Service 使用确定性代码读取订单、商品和售后记录；不调用 Agent/LLM。当前售后资格判断仅通过 Service 暴露，API 提供申请创建及售后记录查询。详见 [ARCHITECTURE.md](architecture.md) 与 [SERVICE_CONTRACTS.md](SERVICE_CONTRACTS.md)。

## 下一阶段设想（尚未实现）

未来可由 `User → Agent → Tool Layer → Service` 调用现有订单、商品、售后和知识能力。Tool 应作为参数/结果适配层，不能复制权限、质保期或重复申请规则；Agent 不得直接访问 Repository 或数据库。当前仓库没有 Agent Loop、Tool Registry、确认流程、会话存储或 Handoff 实现。
