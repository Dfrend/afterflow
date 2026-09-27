# T22 Phase 4 前置契约就绪验收报告

日期：2026-09-27

## 实现内容

- 新增 `GET /conversations/{conversation_id}/pending-confirmation`。按当前用户校验 Conversation 所有权，返回 `{"confirmation": null}` 或 `ConfirmationRead`，只查询 PENDING 请求，不改变状态。
- `GET /support/handoffs` 返回全部 PENDING Ticket 与当前客服自己的 PROCESSING Ticket；不返回其他客服的 PROCESSING 或 CLOSED Ticket。详情继续受当前权限边界保护。
- Handoff 详情增加 `related_order`，只暴露订单 ID、状态及创建/支付/发货/签收时间，并且随已授权 Handoff 详情返回。
- 新增开发期 `GET /dev/identities`，仅返回 User、SupportAgent 的 ID 和名称，只在 `APP_ENV=development` 可用；不改变现有 Header 身份机制。
- 同步四份交互文档及 README、架构、Service Contracts、数据流文档。Confirmation 成功后的状态恢复统一为重新读取 Conversation 和 pending-confirmation；客服端不展示未持久化的 Agent 内部调用轨迹。用户端 HUMAN_ACTIVE 只展示“人工客服已接入”，因为用户侧读取接口不暴露当前 assignee。

## 测试结果

- 默认完整测试：`python -m pytest -q` —— **200 passed, 11 skipped, 1 warning**（17.61 秒）。11 个跳过项为默认关闭的 PostgreSQL 专项验收。
- PostgreSQL 16 专项验收：设置 `AFTERFLOW_RUN_POSTGRES_ACCEPTANCE=1` 后运行 `python -m pytest tests/test_postgres_acceptance.py -q` —— **11 passed, 1 warning**（2.19 秒）。
- 唯一警告为依赖库 Starlette 对 AnyIO `BlockingPortal` 别名的弃用警告；无测试失败。
- 新增接口专项测试此前通过：`tests/test_confirmations.py`、`tests/test_human_review.py`、`tests/test_dev_identities.py` 共 **33 passed**。
- `git diff --check` 通过。

## 交互设计 → 后端契约复核

四份交互文档中涉及后端数据与业务状态的交互均有现有 API 支持；不存在要求展示其他客服处理中工单、依赖未实现的通用客服订单 API、Agent Tool/LLM 轨迹或由确认响应提供 Conversation 状态的契约。页面布局、loading、表单草稿等由前端管理，不作为后端业务事实。

| 交互 | API 与返回数据 | 权威状态来源 | 刷新恢复方式 |
|---|---|---|---|
| 用户订单页 | `GET /orders`、`GET /orders/{order_id}` → `OrderRead`（订单、OrderItem、商品上下文） | Order / OrderItem 持久化记录 | 重新请求列表或详情 |
| 用户售后页 | `GET /after-sales`、`GET /after-sales/{case_id}` → 售后列表/详情；创建走 `POST /after-sales` | AfterSalesCase 持久化状态 | 重新请求列表及当前记录详情 |
| Conversation 创建/恢复 | `GET /conversations` → 用户会话列表；`POST /conversations` → 新 `ConversationRead`；`GET /conversations/{id}` → 当前状态 | Conversation.status | 列表中选择唯一非 CLOSED 会话，再读取详情；无活动会话时创建 |
| Message | `POST /conversations/{id}/messages` → `user_message`、`output_messages`、`conversation_status`、可空 confirmation；`GET .../messages` → 持久化历史 | Conversation / Message 记录 | 结果不确定或刷新时重新 GET Conversation 和 Messages；Agent 失败时不丢弃已保存 USER 消息 |
| PENDING Confirmation 恢复 | `GET /conversations/{id}/pending-confirmation` → 包装后的 ConfirmationRead 或 null | ConfirmationRequest.status | 刷新会话页时读取该接口；仅 PENDING 会恢复为卡片 |
| confirm / cancel | `POST /confirmations/{id}/confirm` → Confirmation、输出消息、tool_result；`POST .../cancel` → ConfirmationRead；两者均不返回 Conversation 状态 | Confirmation、Conversation 及业务结果持久化记录 | 成功后用 `confirmation.conversation_id` 重新 GET Conversation 与 pending-confirmation |
| Handoff 等待 | Conversation / Message API → ConversationRead、MessageRead；没有面向用户的 Handoff 详情 API | Conversation.status 与 SYSTEM Message | polling / 刷新读取 Conversation 和 Messages，识别 HANDOFF_PENDING、HUMAN_ACTIVE、CLOSED |
| 客服队列恢复 | `GET /support/handoffs` → HandoffQueueRead 列表 | HandoffTicket.status 与 assignee | 刷新队列；结果仅含全部 PENDING 和当前客服自己的 PROCESSING |
| 客服接单 | `POST /support/handoffs/{id}/accept` → HandoffDetailRead；冲突失败由队列反映结果 | Ticket 与 Conversation 状态、support_agent_id | 失败或响应不确定时重载队列；Ticket 消失时不查他人详情 |
| HUMAN Message | `GET /support/handoffs/{id}/messages`、`POST .../messages` → MessageRead；详情包含 Conversation 可见消息 | Message 持久化记录和 HUMAN_ACTIVE/PROCESSING 状态 | 重新 GET 消息或 Handoff 详情；写入仅允许当前 assignee |
| MANUAL_REVIEW | `POST .../manual-warranty/approve` → Case + SYSTEM Message；`POST .../manual-warranty/reject` → HandoffDetailRead | Case、Ticket、Conversation 持久化状态 | 操作成功读取返回结果；刷新时重载队列及有权访问的详情 |
| Warranty Review | `POST .../warranty/approve`、`POST .../warranty/reject` → Case + SYSTEM Message | Case.status / warranty_resolution | 读取操作响应并刷新 Handoff 详情；HUMAN 对话继续由消息 API 获取 |
| Handoff close | `POST /support/handoffs/{id}/close` → HandoffDetailRead；MANUAL_REVIEW 终止拒绝也返回详情 | Ticket 与 Conversation 的 CLOSED 状态；Case 不因此变 COMPLETED | 使用操作响应，刷新时从 Handoff 队列/当前有权详情恢复；关闭状态由服务端字段决定 |
| 页面刷新恢复 | 用户会话：Conversation、Messages、pending-confirmation；客服：Handoff 队列和选中 Ticket 详情 | 服务端持久化业务实体 | 按各自读取 API 重建状态，不依赖组件内存 |
| 开发身份选择 | `GET /dev/identities` → `users`、`support_agents`，每项仅 ID 和 name | 当前开发数据库用户和客服记录 | 页面重载后重新请求；只在 development 环境提供，非认证 API |

复核覆盖 `docs/interaction/interaction-design.md`、`docs/interaction/user-interaction-design.md`、`docs/interaction/support-interaction-design.md` 和 `docs/interaction/frontend-state-design.md`。用户与客服 API 均沿用现有 Service 权限边界；客服订单上下文只随已授权 Handoff 详情返回。

## 剩余限制

- 用户端和客服端 Web 前端尚未实现。
- 当前人工阶段使用 REST polling；SSE、WebSocket 和 Token Streaming 尚未实现。
- `X-User-Id`、`X-Support-Agent-Id` 是开发/测试身份，不是生产认证。
- Agent 内部 ToolCall、ToolResult、LLM 请求/响应和推理轨迹不持久化，客服不可查看。
- 退款、维修和换新真实履约流程尚未实现；`PROCESSING` 不代表履约完成。

## 最终结论

**允许正式进入 Phase 4 前端实现**


\r\n