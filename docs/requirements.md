# Afterflow 核心需求

## 1. 项目目标

Afterflow 是一个面向电商售后场景的轻量智能客服系统。

系统不是完整电商平台，也不是完整人工客服平台。目标是在已有订单、商品、售后和知识能力基础上，为用户提供：

* 订单、商品和售后信息查询；
* 普通售后自助申请；
* 售后规则、政策、说明书和故障排查知识查询；
* Agent 辅助的复杂售后处理；
* 必要时转人工客服。

当前仓库已完成最小确定性售后业务系统、Conversation/Agent 工作流、需确认的普通售后与质保转人工，以及最小 HumanReviewService 和人工 REST API。客服身份仅为开发 Header，人工功能不等于完整客服平台。

---

## 2. 用户能力

用户可以自行：

* 查询自己的订单和商品；
* 查询售后记录和处理状态；
* 查询规则、政策、说明书和故障排查资料；
* 自助提交 `REFUND`、`EXCHANGE`、`RETURN_REFUND`。

普通售后不强制经过 Agent。

用户不能通过普通自助入口直接创建 `WARRANTY_SERVICE`。

---

## 3. Agent 职责

当前 Agent 处理需要理解、检索和多轮交互的场景，包括：

* 理解用户自然语言诉求；
* 定位相关订单和商品；
* 查询业务事实；
* 从规则、政策、说明书和 Troubleshooting 中提取相关信息；
* 补问完成当前任务所需的信息；
* 指导安全的基础故障排查；
* 辅助创建普通售后；
* 经显式确认辅助提交质保申请，并在工作流内转人工；
* 对基础资格需要人工核实的质保问题只转人工，不创建申请。

Agent 通过 Tool 调用现有 Service，不直接访问 Repository、ORM 或数据库。

权限、售后资格、质保期限、重复申请等确定性规则仍由 Service 判断，不交给 LLM。

---

## 4. 质保流程

正式质保申请统一使用：

```text
WARRANTY_SERVICE
```

它表示用户已经正式提出质保服务请求，不表示已经批准维修或换新。

基本流程：

```text
用户提出故障
→ 定位订单商品
→ 检查基础质保资格
→ 查询说明书 / Troubleshooting
→ 必要故障排查
→ 用户确认申请
→ 创建 WARRANTY_SERVICE
→ 转人工审核
```

如果基础资格本身无法确定，则直接转人工，不创建 `AfterSalesCase`。

人工最终确定：

```text
warranty_resolution = REPAIR
```

或：

```text
warranty_resolution = REPLACEMENT
```

人工审核最小流程已实现：关联质保申请可批准为 `PROCESSING / REPAIR|REPLACEMENT` 或拒绝为 `REJECTED`；`MANUAL_REVIEW` 可先核实并创建 `PENDING` 质保申请，再进入相同审核流程。它们只记录资格和审核决定，不执行售后履约。

---

## 5. 人工接管

以下情况需要支持转人工：

* 用户明确要求人工；
* 基础业务事实不足，需要人工核实；
* 已创建质保申请，需要人工判断故障责任和处理方式；
* Agent 无法可靠处理；
* Knowledge 无法支持可靠回答；
* 必要 Tool 或系统发生无法自动恢复的异常。

转人工时应保留当前 Conversation、相关订单/商品/售后信息、已完成的故障排查和必要摘要，避免人工重新从头询问。

当前实现限制：Agent Handoff Tool 只接受 `USER_REQUEST`、`KNOWLEDGE_INSUFFICIENT`、`AGENT_CANNOT_RESOLVE`；`MANUAL_REVIEW` 由确认后的质保工作流产生。工具持续失败或系统异常目前不会自动转人工。客服身份仍是开发 Header。

---

当前人工闭环支持用户/Agent 创建 Handoff、客服接单、同一会话 USER/HUMAN 消息、资格核实、质保审核和明确关闭。客服身份使用 `X-Support-Agent-Id` 开发 Header；生产认证、队列分配和完整客服工作台不在当前实现中。

## 6. 核心对象边界

后续系统中的三个概念保持独立：

```text
Conversation
= 用户与系统的客服交互过程

AfterSalesCase
= 实际售后业务申请

HandoffTicket
= 需要人工继续处理的问题
```

Conversation 可以不产生售后申请。

HandoffTicket 可以在尚未创建 AfterSalesCase 时存在。

---

## 7. 当前阶段不做

当前阶段不建设：

* 完整电商后台；
* 支付、真实退款、物流和仓储；
* 真实维修履约系统；
* 完整人工客服工作台；
* 复杂工单、客服分组、排队、SLA 和升级体系；
* Multi-Agent；
* 复杂审批流；
* 完整 RAG 平台；
* 图片、视频或语音客服；
* 第三方品牌售后系统集成；
* 自动判断复杂故障责任。

遇到超出自动能力范围的问题，优先转人工，而不是继续扩大当前系统范围。
