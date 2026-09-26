# T21 Phase 3 验收报告（2026-09-26）

## 验收范围

本轮按顺序完成 T20 验收与 T21 文档收口，没有实现 T22 及之后的能力。验收覆盖 T13–T19 已交付的 Handoff、客服接单、人工会话与人工质保裁决。

## 测试结果

- 默认完整 pytest：`194 passed, 11 skipped`。PostgreSQL 专项测试因默认未设置 `AFTERFLOW_RUN_POSTGRES_ACCEPTANCE=1` 而跳过；其余套件全部通过。
- PostgreSQL 专项完整 pytest：PostgreSQL `16.15`，`205 passed`，没有跳过项。
- 两次运行均有 1 条既有 Starlette/AnyIO `BlockingPortal` 弃用警告，无失败。
- 额外执行 Smoke 脚本 `py_compile` 检查通过。

## 端到端场景

1. **S9 用户主动转人工**：Fake LLM 触发 `request_handoff`，检查系统通知和 `HANDOFF_PENDING`；客服接单后进入 `HUMAN_ACTIVE`，USER/HUMAN 消息写入同一 Conversation 并可关闭。覆盖 `tests/test_handoff_control_tool.py`。
2. **ALLOW 质保**：Agent 提议并由用户确认；创建 `WARRANTY_SERVICE / PENDING` 与 Handoff；客服接单后批准维修并关闭会话。售后单保持 `PROCESSING / REPAIR`，未伪造履约完成。覆盖 `tests/test_warranty_workflow.py` 和 PostgreSQL 专项。
3. **MANUAL_REVIEW 通过**：客服核实后原子创建关联的 `WARRANTY_SERVICE / PENDING`，再批准维修并关闭；Case 保持 `PROCESSING`。覆盖 `tests/test_human_review.py`。
4. **MANUAL_REVIEW 不通过**：客服先发送 HUMAN 说明，再终止拒绝；不创建 AfterSalesCase，Ticket 与 Conversation 关闭。覆盖 `tests/test_human_review.py`。

## 权限、并发与事务

- SQLite/API 测试覆盖非 assignee 消息和审核、客服身份边界、跨用户订单商品、重复人工创建、重复审核及待审质保单禁止关闭。
- PostgreSQL 16 独立会话并发测试覆盖两客服争抢同一 Ticket、质保批准与拒绝竞争、MANUAL_REVIEW 重复建单竞争；只允许一个成功结果。
- PostgreSQL 专项验证待确认请求与 Handoff 一起清理、质保创建失败整体回滚、待审 Case 不能关闭，以及审核后关闭不改变 AfterSalesCase 履约状态。
- 第二阶段只读 Agent、普通售后确认、ALLOW 质保确认、Fake LLM 默认测试与 DeepSeek Provider 回归均包含在完整 pytest 运行内并通过。

## 真实模型 Smoke

使用项目显式 Smoke 入口 `python -m app.scripts.agent_smoke_test --scenario F`，连接 PostgreSQL 16.15 和已配置的 DeepSeek。真实模型以 `USER_REQUEST` 调用 `request_handoff`；随后客服接单，用户追加消息没有 Agent 输出，LLM 调用步数没有增加。Smoke 通过。开发数据库先执行幂等 seed；Smoke 结束时关闭本轮 Conversation/Handoff。

## 已知限制

- `X-User-Id` 与 `X-Support-Agent-Id` 是开发/测试 Header，不是生产身份认证。
- 人工 API 只是最小接管与审核能力，没有客服团队、排队、分配、SLA、复杂 RBAC、流式通信或完整工作台。
- `request_handoff` 的模型可选原因限于 `USER_REQUEST`、`KNOWLEDGE_INSUFFICIENT`、`AGENT_CANNOT_RESOLVE`；`MANUAL_REVIEW` 由质保工作流产生。工具故障与系统故障当前不会自动转人工。
- 审核只记录资格与决定。真实退款、退货物流、维修或换新履约以及 AfterSalesCase `COMPLETED` 流程未实现；关闭 Ticket/Conversation 不改变售后单状态。

## 冻结结论

**允许冻结 Phase 3。** 任务书十项冻结标准均通过：安全转人工、客服独立开发身份、唯一客服接单、同一会话 USER/HUMAN 对话、ALLOW 质保处理、MANUAL_REVIEW 通过/终止拒绝、关闭不伪造履约、权限测试、PostgreSQL 并发与事务、第二阶段回归全部通过。
