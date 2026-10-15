# 确定性售后业务规则

Phase 3 转人工、人工资格核实及人工质保裁决已实现；关闭会话不改变售后单的履约状态。

规则以 `app/services/after_sales.py` 和售后 Service 测试为准。资格判断由 Python 代码完成，不调用 LLM，也不读取知识正文来计算结果。

## Eligibility Decision

- **`ALLOW`**：当前数据库事实满足已实现的基础自动规则，可进入售后流程；不等于退款已执行、申请已批准或具体故障责任已确认。
- **`DENY`**：存在确定的禁止条件，例如未签收、订单取消、质保为零或已过质保期、已有有效售后。
- **`MANUAL_REVIEW`**：普通售后超过自动处理范围，或基础数据不足以判断质保资格。它不等于自动批准。

`check_eligibility()` 返回 `EligibilityResult(decision, reason, warranty_period_status, warranty_expires_at)`。普通售后仅使用前两项；质保售后还返回独立的基础质保期状态 `ACTIVE` / `EXPIRED` / `UNKNOWN` 和可确定时的到期时刻。`decision` 是当前能否再次创建申请的结果，与基础质保期状态分开。

## 普通售后

`REFUND`、`EXCHANGE`、`RETURN_REFUND` 共用同一套 V1 判断，不区分不同类型的时间窗口：

1. 当前用户不存在/无权访问订单商品时，资格检查返回 `DENY`；创建 API 会分别以 404/403 业务错误拒绝。
2. 订单 `CANCELLED` 时 `DENY`。
3. 订单状态不是 `DELIVERED` 或 `COMPLETED` 时 `DENY`，原因是商品尚未签收。
4. 已签收但 `delivered_at` 缺失、签收时间晚于检查时间时 `MANUAL_REVIEW`。
5. 从 `delivered_at` 到检查时刻经过 **不超过 7×24 小时**时 `ALLOW`。恰好 7 天仍在窗口内；严格超过 7 天则 `MANUAL_REVIEW`，要求人工审核，不是自动 `DENY`。

时间比较会将无时区的测试/数据库时间按 UTC 解释，将有时区值转换为 UTC。

## 质保售后

适用于 `WARRANTY_SERVICE`；资格检查只使用数据库中的确定性事实，不接收故障描述：

- 取消订单或订单尚未签收：`DENY`；缺失签收时间：`MANUAL_REVIEW`。
- 订单项不存在、订单不属于用户或已有有效售后：`DENY`；订单项缺少质保责任主体或期限：`MANUAL_REVIEW`；`warranty_provider=NONE` 或期限为 0：`DENY`。
- 使用已验证 OrderItem 的 `warranty_provider` 与 `warranty_months`；质保从订单 `delivered_at` 起算，不使用下单、付款或发货时间。
- OrderItem 未记录质保期限：`MANUAL_REVIEW`；`warranty_provider=NONE` 或 0 个月：`DENY`；负值按无效数据转人工（数据库约束正常情况下不允许保存负值）。
- 期限按**日历月**增加；目标月份没有对应日时夹到该月最后一天。例如月末日期加月会按目标月份日历长度截断。
- 检查时刻 `>=` 起算时刻加质保月数，即认为已经到期并 `DENY`；严格早于到期时刻才仍在基础质保期内。
- 满足基础条件时返回 `ALLOW`，表示可以继续故障排查和申请前流程；不表示故障责任已确认、免费维修或维修/换新已获批准。
- 即使已有有效售后导致申请资格 `DENY`，Service 仍独立计算基础质保期状态；此时可能同时返回 `warranty_period_status=ACTIVE`。订单项不存在、越权、未签收或关键数据不足时状态为 `UNKNOWN`，不得由调用方根据订单日期重新推断。
- 具体故障责任、人为损坏/进水、品牌特殊条款、个人送保以及维修/换新选择不由当前规则强行判断。

正式质保请求统一使用 `WARRANTY_SERVICE`。创建时 `warranty_resolution=null`。自动 `ALLOW` 路径仍只能由 `AfterSalesService.create_warranty_case()` 创建 `PENDING` 申请；进入人工接管后，客服可将其审核为 `PROCESSING / REPAIR`、`PROCESSING / REPLACEMENT` 或 `REJECTED / null`。审核决定会写入 Conversation SYSTEM 消息，不代表实际维修、换新履约已完成。

`MANUAL_REVIEW` 不会由自动创建入口建单。当前客服在接管对应 Handoff 后核实通过，可通过独立 HumanReviewService 路径创建 `WARRANTY_SERVICE / PENDING / null` 并在同一事务回填 Ticket 关联；核实不通过则记录理由并原子关闭 Ticket 与 Conversation，不创建 AfterSalesCase。该人工路径仍检查订单商品归属和有效售后重复约束，不改变自动资格规则。

## 重复申请与售后创建

同一 `OrderItem` 已有状态为 `PENDING`、`PROCESSING` 或 `COMPLETED` 的售后记录时，资格检查为 `DENY`，不能再次申请。`REJECTED`、`CANCELLED` 历史记录不阻止重试。`list_open_cases_for_order_item()` 的“进行中”口径更窄，只返回 `PENDING` 和 `PROCESSING`。

普通用户通过 `POST /after-sales` 自助提交 `REFUND`、`EXCHANGE`、`RETURN_REFUND`，由 `create_self_service_case()` 处理：`ALLOW`、`MANUAL_REVIEW` 均创建 `PENDING`，`DENY` 不创建。该公开接口拒绝 `WARRANTY_SERVICE`。

受控的 `create_warranty_case()` 仅在基础资格为 `ALLOW` 时创建 `WARRANTY_SERVICE / PENDING / warranty_resolution=null`；`MANUAL_REVIEW`、`DENY` 均不创建。当前 Agent 的 `submit_warranty_service` 仅在独立 Confirmation API 确认后调用工作流：`ALLOW` 创建质保单并转人工，`MANUAL_REVIEW` 只转人工核实，`DENY` 不写业务记录。当前没有普通用户质保创建 API。两种售后创建均校验订单商品与归属、调用资格检查并防重复；已有有效记录时抛 `DuplicateRequest`，其他资格拒绝时抛 `BusinessRuleViolation`。

创建使用订单商品行锁串行化同项申请，PostgreSQL 部分唯一索引作为数据库最终防线；Service 在事务中写入并提交。唯一索引覆盖 `PENDING`、`PROCESSING`、`COMPLETED`。

## 明确不属于当前规则

Markdown 知识内容只提供检索，不参与资格合并、覆盖或冲突裁决；未实现政策引擎、退款执行、售后审核、维修/换新履约和 LLM 判定。
# Conversation Core 规则

每个用户最多保留一个非 CLOSED Conversation；关闭后可新建，会话不能重开。用户只可读取自己的会话/消息、发送 USER 消息，并直接关闭自己的 AGENT_ACTIVE 会话。内部 AGENT、HUMAN、SYSTEM 消息按 `docs/architecture/conversation-design.md` 的 sender/状态表校验，CLOSED 会话拒绝所有新消息。

转人工仅允许 `AGENT_ACTIVE → HANDOFF_PENDING → HUMAN_ACTIVE → CLOSED`，HandoffTicket 同步 `PENDING → PROCESSING → CLOSED`。每个会话最多一个 Ticket；转人工摘要非空，关联业务资源必须存在并属于会话用户。Conversation 与 Ticket 状态变更在同一事务提交。 Agent 侧仅开放 `request_handoff` CONTROL Tool，原因限于 `USER_REQUEST`、`KNOWLEDGE_INSUFFICIENT`、`AGENT_CANNOT_RESOLVE`。统一 Handoff Workflow 在同一事务取消旧 `PENDING` Confirmation、创建 Ticket、切换 Conversation 并写入 SYSTEM 通知；由确认触发的质保 Handoff 会保留当前 Confirmation，交由外层工作流标记为 `EXECUTED`。

Phase 3 人工闭环已实现。客服通过开发期 `X-Support-Agent-Id` 识别；该 Header 不是生产认证。关闭 Handoff 只结束本次会话，不把 AfterSalesCase 改为 `COMPLETED`，也不代表真实退款、维修或换新已履约。
