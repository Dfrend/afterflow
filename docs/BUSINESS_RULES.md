# 确定性售后业务规则

规则以 `app/services/after_sales.py` 和售后 Service 测试为准。资格判断由 Python 代码完成，不调用 LLM，也不读取知识正文来计算结果。

## Eligibility Decision

- **`ALLOW`**：当前数据库事实满足已实现的基础自动规则，可进入售后流程；不等于退款已执行、申请已批准或具体故障责任已确认。
- **`DENY`**：存在确定的禁止条件，例如未签收、订单取消、质保为零或已过质保期、已有有效售后。
- **`MANUAL_REVIEW`**：超过自动处理范围，或数据/故障事实不足以安全决定。它不等于自动批准。

`check_eligibility()` 返回 `EligibilityResult(decision, reason)`，每种结果带可读原因。

## 普通售后

`REFUND`、`EXCHANGE`、`RETURN_REFUND` 共用同一套 V1 判断，不区分不同类型的时间窗口：

1. 当前用户不存在/无权访问订单商品时，资格检查返回 `DENY`；创建 API 会分别以 404/403 业务错误拒绝。
2. 订单 `CANCELLED` 时 `DENY`。
3. 订单状态不是 `DELIVERED` 或 `COMPLETED` 时 `DENY`，原因是商品尚未签收。
4. 已签收但 `delivered_at` 缺失、签收时间晚于检查时间时 `MANUAL_REVIEW`。
5. 从 `delivered_at` 到检查时刻经过 **不超过 7×24 小时**时 `ALLOW`。恰好 7 天仍在窗口内；严格超过 7 天则 `MANUAL_REVIEW`，要求人工审核，不是自动 `DENY`。

时间比较会将无时区的测试/数据库时间按 UTC 解释，将有时区值转换为 UTC。

## 质保售后

适用于 `WARRANTY_REPAIR`、`WARRANTY_REPLACEMENT`：

- 取消订单或订单尚未签收：`DENY`；缺失签收时间：`MANUAL_REVIEW`。
- 使用商品 `warranty_months`；质保从订单 `delivered_at` 起算，不使用下单、付款或发货时间。
- 未记录质保月数：`MANUAL_REVIEW`；0 个月：`DENY`；负值按无效数据转人工（数据库约束正常情况下不允许保存负值）。
- 期限按**日历月**增加；目标月份没有对应日时夹到该月最后一天。例如月末日期加月会按目标月份日历长度截断。
- 检查时刻 `>=` 起算时刻加质保月数，即认为已经到期并 `DENY`；严格早于到期时刻才仍在基础质保期内。
- 仍在保但请求带有非空故障描述时，返回 `MANUAL_REVIEW`，因为故障范围/责任尚需核实。没有故障描述时可 `ALLOW` 进入基础流程，但原因明确说明仍需核实故障范围。
- 具体故障责任、人为损坏/进水、品牌特殊条款、个人送保以及维修/换新选择不由当前规则强行判断。

售后创建请求中的 `reason` 会作为故障描述传入资格检查；因此在质保期内提交通常进入 `MANUAL_REVIEW`，随后可创建待处理记录。

## 重复申请与售后创建

同一 `OrderItem` 已有状态为 `PENDING`、`PROCESSING` 或 `COMPLETED` 的售后记录时，资格检查为 `DENY`，不能再次申请。`REJECTED`、`CANCELLED` 历史记录不阻止重试。`list_open_cases_for_order_item()` 的“进行中”口径更窄，只返回 `PENDING` 和 `PROCESSING`。

创建流程由 Service 完成：检查订单商品存在、订单所有权和商品 → 调用 `check_eligibility()` → 检查重复 → 持久化。`DENY` 转业务错误（已有有效记录时为 `DuplicateRequest`，其他不符合条件时为 `BusinessRuleViolation`）；`ALLOW` 和 `MANUAL_REVIEW` 都可创建记录，初始状态均为 `PENDING`。待处理状态不表示自动批准。

创建使用订单商品行锁串行化同项申请，PostgreSQL 部分唯一索引作为数据库最终防线；Service 在事务中写入并提交。唯一索引覆盖 `PENDING`、`PROCESSING`、`COMPLETED`。

## 明确不属于当前规则

Markdown 知识内容只提供检索，不参与资格合并、覆盖或冲突裁决；未实现政策引擎、退款执行、售后审核、维修/换新履约和 LLM 判定。
