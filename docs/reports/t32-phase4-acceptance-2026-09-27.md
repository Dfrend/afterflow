# T32 Phase 4 整体验收

日期：2026-09-27
范围：T23-T31 前端与服务端现有能力；本轮没有新增业务能力或修改业务代码。

## 验收结论

**Phase 4 核心实现验收通过，可以进入 T33 文档收口。**

五条核心 Demo、MANUAL_REVIEW 两个分支、双客服接单竞争，以及关键刷新恢复均已跑通。未发现阻塞核心演示的缺陷。

## 核心 Demo

| Demo | 结果 | 浏览器验收记录 |
| --- | --- | --- |
| D1 普通售后 | 通过 | Alice 查看订单 #8、打开商品详情并提交 EXCHANGE，售后 Case #5 出现在售后记录；刷新后仍存在。取消订单 #5 的普通售后被后端以 AFTER_SALES_NOT_ELIGIBLE 拒绝，页面显示安全业务原因，未创建 Case。切换 Bob 后列表数据随 X-User-Id 隔离。表单只提供退款、换货、退货退款，没有 WARRANTY_SERVICE 入口。 |
| D2 政策咨询 | 通过 | Bob 的 Conversation #4 由页面恢复；询问退货期限后，Agent 查询 Knowledge 并回复，用户和 Agent 消息正常展示。刷新后恢复相同 Conversation 和消息历史。 |
| D3 Agent 普通售后与 Confirmation | 通过 | Agent 为订单商品创建 RETURN_REFUND 的 PENDING Confirmation；显式 Card 确认创建 Case #6。发送普通聊天文本“确认”没有执行确认 API，也没有重复建 Case。刷新恢复 PENDING Card；显式取消后标记 CANCELLED 且无 Case。已执行 Confirmation 刷新后不再提供可重复确认入口。期间一次 Agent 请求返回 503，前端重新读取会话并显示安全提示，没有自动重发 USER 消息。 |
| D4 Warranty + Human Review | 通过 | 用户描述耳机故障，Agent 查询 Knowledge 并给出文档内排查建议；正式质保请求经 Confirmation 后创建 Case #7（WARRANTY_SERVICE/PENDING）和 Handoff #5。客服接单后进入 HUMAN_ACTIVE，用户与客服双向消息经 polling 显示。客服批准 REPAIR，Case 进入 PROCESSING，页面明确显示“已决定进入维修处理”；继续说明并关闭 Handoff 后，Conversation/Handoff 为 CLOSED，Case 仍为 PROCESSING/REPAIR。售后记录显示处理中，不显示维修完成。 |
| D5 用户主动转人工 | 通过 | 用户发送“转人工”后 Ticket #4 进入 HANDOFF_PENDING；等待期间的 USER 消息持久化且没有 Agent 回复。客服接单后进入 HUMAN_ACTIVE，双方消息通过 polling 互相可见；关闭后用户输入区消失并显示服务结束。用户端和客服端刷新后均恢复 CLOSED 只读状态。 |

## MANUAL_REVIEW 与接单竞争

- **Approve：通过。** Ticket #1 的客服核实通过操作创建 Case #8 WARRANTY_SERVICE/PENDING，不关闭工单；刷新后页面恢复 Warranty Review 操作。随后批准 REPLACEMENT，Case 显示 PROCESSING / 已决定进入换新处理；刷新后仍显示该决定和独立的关闭操作，没有展示成换新完成。
- **Reject：通过。** Ticket #2 发送 HUMAN 说明后执行核实不通过；创建 Case 数量不变，Conversation/Handoff 关闭并只读。刷新后拒绝结果和说明恢复。
- **双客服竞争：通过。** Maya 和 Li 在各自工作台同时打开 Ticket #3 并并发接单。Maya 成功成为 assignee，Li 收到“该工单已被其他客服接管”提示并刷新队列，可见 Ticket 数为 0；失败侧没有继续读取其他客服的 PROCESSING 工单。
- PostgreSQL acceptance 另覆盖双客服并发接单，竞争结果恰好一个接受、一个拒绝；也覆盖质保 approve/reject 竞争仅一个获胜。

## 刷新恢复与异常处理

- AGENT_ACTIVE、USER/AGENT 历史：D2 刷新恢复同一 Conversation 与消息。
- PENDING Confirmation：D3 刷新后 Card 恢复；CANCELLED/EXECUTED 不再作为 PENDING Card 操作。
- HANDOFF_PENDING：D4、D5 的用户页面刷新恢复等待状态。
- HUMAN_ACTIVE 与 Warranty Review 前：Ticket 接单后客服页刷新，仍显示 HUMAN_ACTIVE 和待审 Case 的可用审核操作。
- Warranty Review 后：PROCESSING/REPLACEMENT 刷新恢复；D4 的 PROCESSING/REPAIR 语义在售后记录及 Handoff 详情中均未显示为完成。
- CLOSED：用户服务结束状态和客服只读详情刷新恢复。
- 浏览器验证了普通售后业务拒绝、Agent 503 和接单冲突。前端 Query/Mutation 配置检查确认副作用 mutation 均 retry: false；写失败会重新读取相关服务端数据。Confirmation、HUMAN Message、Warranty Review 的额外写失败没有在 UI 中逐个注入故障；其后端拒绝/事务与重复操作用例由回归测试覆盖。

## 契约与检查结果

- 浏览器流程实际调用用户端订单/售后/Conversation/Confirmation API，以及客服端 Handoff/消息/审核/关闭 API；成功读取到 API Client 注入的身份 Header。服务端结果驱动状态，业务拒绝按安全错误呈现。
- frontend/package.json 的 build 执行 tsc --noEmit && vite build：**通过**。Vite 提示主 bundle 约 1.25 MB，超过 500 KB 默认阈值；当前只作为体积优化提示，不影响构建或演示。
- 前端未定义 lint 或 test 脚本，因此没有对应命令可执行。
- python -m pytest -q：**200 passed, 11 skipped**。
- AFTERFLOW_RUN_POSTGRES_ACCEPTANCE=1 python -m pytest tests/test_postgres_acceptance.py -q：**11 passed**。
- PostgreSQL 测试事务回滚；浏览器联调用一次性 SQLite Seed 数据库，避免浏览器演示记录写入验收 PostgreSQL。

## 修复与剩余限制

- 本轮没有发现需要修复的核心流程缺陷，因此没有修改业务代码。
- 浏览器 Agent Demo 依赖当前可用的 DeepSeek 配置和固定测试语料；模型输出可能有差异。浏览器演示使用本地 Seed/合成订单数据，PostgreSQL acceptance 单独验证持久化和并发规则。
- 前端没有独立 lint/test 脚本。浏览器工具未提供可读的开发者控制台日志接口，因此运行时控制台内容未作为独立机器检查项；流程页面未出现可见异常，且 TypeScript/Vite 构建通过。
- 除已观察到的 Agent 503、普通业务拒绝和接单冲突外，确认提交、人工消息及审核写操作的 UI 故障提示没有逐个做网络故障注入；相关 mutation 禁止自动重试并在失败后刷新状态，后端回归覆盖相应失败/权限/重复操作路径。

**最终结论：Phase 4 核心实现验收通过，可以进入 T33 文档收口。**
