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

售后 Service 使用确定性代码读取订单、商品和售后记录；不调用 Agent/LLM。`check_eligibility()` 只判断基础资格，不接收故障描述。公开 `POST /after-sales` 经 `create_self_service_case()` 仅创建 `REFUND`、`EXCHANGE`、`RETURN_REFUND`；`create_warranty_case()` 是未来 Agent / 人工辅助流程调用的受控 Service 入口，仅在基础资格 `ALLOW` 时创建 `WARRANTY_SERVICE / PENDING / warranty_resolution=null`。读取列表/详情可序列化人工最终处理方式 `REPAIR` / `REPLACEMENT`；当前尚无人工审核或修改接口。详见 [ARCHITECTURE.md](architecture.md) 与 [SERVICE_CONTRACTS.md](SERVICE_CONTRACTS.md)。

## 下一阶段设想（尚未实现）

未来可由 `User → Agent → Tool Layer → Service` 调用现有订单、商品、售后和知识能力。Tool 应作为参数/结果适配层，不能复制权限、质保期或重复申请规则；Agent 不得直接访问 Repository 或数据库。当前仓库没有 Agent Loop、Tool Registry、确认流程、会话存储或 Handoff 实现。
