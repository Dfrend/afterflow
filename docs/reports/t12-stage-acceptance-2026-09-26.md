# T12 第二阶段整体验收（2026-09-26）

## 结论

第二阶段可冻结。现有能力已形成只读咨询、普通售后确认写入、质保申请确认后转人工的闭环；本轮未发现阻塞下一阶段的代码缺陷。人工最终审核、客服工作台和流式交互仍不在当前范围。

## 自动化与 PostgreSQL

- 默认 `python -m pytest -q`：168 passed，7 skipped（PostgreSQL 专项默认跳过）。
- 设置 `AFTERFLOW_RUN_POSTGRES_ACCEPTANCE=1` 后运行 `tests/test_postgres_acceptance.py`：7 passed。
- 新增断言：质保 Handoff 成功后，后续 USER 消息只保存，不再次启动 Agent。
- 既有测试覆盖：LLM/只读 Tool 有限重试、multi-tool 整体拒绝、参数错误、业务异常、USER 消息先提交、两类 WRITE Tool 的冻结参数/越权/取消/重复确认/并发确认，以及质保 Handoff 失败时的整体回滚。

## 真实 DeepSeek / PostgreSQL Seed Smoke

| 场景 | 实际 Tool 路径 | 结果 |
|---|---|---|
| 最近订单 | `list_user_orders` | 成功 |
| 商品型号、订单详情 | `list_user_orders`、`get_order`、`get_product` | 成功 |
| 售后状态 | `list_after_sales_cases` | 成功 |
| 单侧无声排障 | `list_user_orders`、`get_related_knowledge` | 按文档回答，无明显外延 |
| 七天退换政策 | `get_related_knowledge` | 按现有参考资料回答，未称正式平台政策 |
| 耳机说明书 | `list_user_orders`、`get_related_knowledge` | 按说明书回答 |
| FAQ 缺失 | `list_user_orders`、`get_related_knowledge` | 明确说明无对应 FAQ 文档 |
| 退货退款、换货 | 订单 → 资格 → `create_self_service_case` 提议 | 确认前 0 售后单；确认后各 1 条 `PENDING`；重复确认 422 |
| 取消普通售后 | 订单 → 资格 → 提议 | `CANCELLED`，0 售后单 |
| 已有有效售后 | 订单 → 售后记录 → 资格 | `DENY`，无新 Confirmation/售后单 |
| 质保 | 订单 → 质保资格 → 排障知识 → 用户要求申请 → `submit_warranty_service` 提议 | 确认前 0 质保单/工单；确认后 `WARRANTY_SERVICE/PENDING`、`HandoffTicket/PENDING`、`HANDOFF_PENDING`、SYSTEM 通知 |

七个基础只读场景共 7/7 成功，17 次 LLM 请求无重试、多 Tool 或重复相同 Tool 调用；额外政策、说明书、FAQ 三场景均成功。四个普通售后场景均完成，已有申请场景遇到 2 次多 Tool 响应，Provider 整体拒绝，Runtime 重试后恢复；未执行无效响应中的 Tool。质保闭环复测成功，未出现多 Tool 响应。所有真实测试均核对本轮临时数据清理；只读 Seed 用户的 Conversation/Message 数量与活跃会话状态在测试前后相同。

## 安全与一致性

- Agent 的 `create_self_service_case`、`submit_warranty_service` 均只在提议阶段创建已校验固定参数的 `PENDING` Confirmation；业务写入仅由独立 confirm API 读取冻结参数执行。API 拒绝重新提交业务参数。
- cancel、已解决请求、越权请求和非 `AGENT_ACTIVE` 会话不能执行；普通售后并发确认只产生一条售后记录。WRITE Tool 不自动重试。
- 质保 `ALLOW` 创建质保单并转人工；`MANUAL_REVIEW` 只转人工；`DENY` 不建业务记录。建单后 Handoff 失败时外层事务回滚，测试确认没有孤立售后单或状态切换。
- Handoff 后的 Conversation 不再触发 Agent；人工接受/关闭状态转换由 HandoffService 测试覆盖。CLOSED 拒绝新普通消息。

## Grounding 与已知限制

质保期状态与申请资格取自 Service 的不同结构化字段；真实回答区分了“仍在质保期”和“已有售后，不能重复申请”。排障回答基于匹配知识，FAQ 缺失时未编造条目。一次质保 Smoke 初跑中，模型把文档建议写成用户已执行的排障步骤；收紧 System Prompt 与 Tool 描述后复测，确认摘要仅记录用户实际表述，首轮也先给出文档内安全步骤。该约束仍依赖模型遵循，未来应持续评测。

DeepSeek 偶发多 Tool 响应仍是 Provider 行为限制；现有安全策略为整体拒绝并最多重试一次，不支持并行/批量 Tool。当前无人工最终审核、`REPAIR/REPLACEMENT` 决策接口、客服账号/工作台、完整前端、SSE/WebSocket 或 RAG/向量数据库。知识库当前没有该耳机的 FAQ 文档。

## 下一阶段建议

优先建设人工接管后的最小审核与处理界面及可信身份机制，明确质保单和 HandoffTicket 的人工处理契约；之后再考虑异步/流式体验。多 Tool 支持、RAG 和长期记忆暂无阻塞当前第二阶段冻结的必要性。
