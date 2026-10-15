# Afterflow Warranty Domain Decision

## 1. 目的

本文冻结 Afterflow 中“普通售后”和“质保服务”的业务语义与责任边界，为后续 Knowledge、Retrieval、Grounding Evaluation 设计提供稳定前提。

Afterflow 不试图完整还原淘宝、拼多多、京东等现实平台的售后体系，而采用一个能够覆盖代表性场景的简化模型。

---

## 2. 平台定位

Afterflow 被视为一个统一售后入口。

系统涉及三个外部责任主体：

```text
PLATFORM
BRAND
STORE
```

但当前系统内部只实现一套 User / Support 工作流，不分别实现平台客服、品牌客服和店铺客服系统。

`SupportAgent` 表示 Afterflow 内部统一的人工售后处理角色，可以协助用户判断下一步处理路径，但不代表现实中的特定平台、品牌或店铺客服。

---

## 3. 普通售后

普通售后包括：

```text
REFUND
EXCHANGE
RETURN_REFUND
```

当前统一视为平台侧自助售后能力。

流程为：

```text
用户提出普通售后需求
→ Service 判断资格
→ Agent 提议操作
→ 用户 Confirmation
→ 系统创建 AfterSalesCase
```

普通售后资格属于确定性业务规则，不由 LLM 或 Knowledge 文档决定。

例如：

```text
订单状态
签收时间
商品类别
是否已有售后
特殊排除条件
```

均由结构化业务数据和 Service 判断。

---

## 4. WARRANTY_SERVICE 的定义

`WARRANTY_SERVICE` 表示：

> 用户针对商品故障发起了一个质保服务请求，并进入质保处理流程。

它不表示：

```text
平台承担维修责任
维修已经批准
换新已经批准
品牌已经接受申请
店铺已经接受申请
真实维修或换新已经完成
```

因此：

```text
AfterSalesCase.type = WARRANTY_SERVICE
```

表示请求类型，而不是质保责任主体。

---

## 5. 质保责任主体

每个具有质保能力的商品或订单项需要有明确的质保责任主体：

```text
BRAND
STORE
NONE
```

概念字段：

```text
warranty_provider
```

语义：

### BRAND

商品主要由品牌售后体系承担质保。

可能对应现实中的：

```text
品牌服务热线
品牌线上售后
线下服务网点
SN / Serial Number 质保流程
```

品牌服务热线、品牌线上售后和线下服务网点等具体处理渠道属于 `SERVICE_INFO` Knowledge，不属于 `warranty_provider`。`warranty_provider` 只表示结构化业务数据中的质保责任主体，不表达联系渠道或 Store Identity。

### STORE

商品主要由销售店铺承担质保。

可能对应：

```text
店铺换新
寄回店铺维修
店铺代为处理
```

具体联系渠道和处理方式属于 `SERVICE_INFO` Knowledge。

### NONE

系统没有记录可用的长期质保能力。

此状态不代表现实世界中绝对不存在任何消费者权益，只表示 Afterflow 当前业务模型没有可执行的质保流程。

---

## 6. 质保期限

质保期限属于结构化业务数据，而不是 Knowledge 推理结果。

质保业务的唯一权威结构化字段为：

```text
warranty_months
warranty_provider
warranty_period_status
application_eligibility
```

其中 `warranty_months` 和 `warranty_provider` 是业务数据，`warranty_period_status` 与 `application_eligibility` 是 Service Fact。Knowledge 可以包含相同内容作为说明文本，但不得覆盖或替代上述字段和 Service 结论；LLM 与 Retrieval 不决定业务资格。

Service 根据：

```text
购买 / 签收时间
+
warranty_months
+
已有售后状态
```

产生结构化判断，例如：

```text
warranty_period_status

ACTIVE
EXPIRED
UNKNOWN
```

以及：

```text
application_eligibility

ALLOW
DENY
MANUAL_REVIEW
```

LLM 不自行计算质保期限，也不根据 Knowledge 文档自行决定是否允许申请。

---

## 7. Product 与 OrderItem 的边界

现实中同一个商品可能因为销售店铺不同而拥有不同质保政策。

例如：

```text
同一型号显卡

店铺 A：
STORE warranty / 12 months

店铺 B：
BRAND warranty / 36 months
```

Phase 6 的代表性 STORE 场景以已验证 Order / OrderItem 业务数据中的以下购买时事实为最小结构化来源：

```text
OrderItem.store_key
OrderItem.warranty_provider
OrderItem.warranty_months
```

`OrderItem.store_key` 是稳定业务键，可用于 `scope = STORE`、`scope_key = <store_key>`。LLM 不得自行构造可信 Store Identity。质保责任与期限优先视为 OrderItem 级购买事实，以表达同一商品不同销售来源具有不同质保；Product 继续保存商品本身信息和 `knowledge_key`。

Phase 6 不新增 Store 表、店铺账号、店铺权限或完整 Seller / Marketplace 模型，也不引入 Offer / Seller Policy Domain。不得为了模拟现实平台完整性提前引入复杂 Seller Domain。

---

## 8. 质保处理流程

当前统一流程定义为：

```text
用户报告商品故障
        ↓
Agent 查询已验证的订单 / OrderItem 购买事实
        ↓
必要时查询 Troubleshooting Knowledge
        ↓
Service 基于结构化事实判断 WARRANTY_SERVICE 资格并返回期限状态、资格和责任主体
        ↓
需要 STORE Knowledge 时，以已验证的 OrderItem.store_key 作为 STORE scope_key
        ↓
必要时获取 SERVICE_INFO 服务渠道 Knowledge
        ↓
Agent 提议 submit_warranty_service
        ↓
用户 Confirmation
        ↓
创建 WARRANTY_SERVICE
        ↓
创建 HandoffTicket
        ↓
进入人工处理
```

`submit_warranty_service` 仍然表示：

```text
创建质保服务请求
+
进入人工售后处理
```

而不是：

```text
直接向品牌或店铺真实提交外部质保申请
```

---

## 9. Human Support 的职责

当前人工工作台承担统一的质保协调职责。

人工可以根据：

```text
Service 资格结果
warranty_provider
Knowledge
用户补充信息
```

确认下一步路径。

可能的业务含义包括：

```text
由品牌渠道继续处理
由店铺继续处理
需要进一步人工审核
拒绝当前质保请求
```

当前不实现：

```text
品牌客服账号体系
店铺客服账号体系
真实外部品牌工单
真实店铺工单
线下服务中心系统
自动跨组织派单
```

---

## 10. Business Rule 与 Knowledge 的边界

### Business Data / Rule

用于回答：

> 系统应该做什么？

包括：

```text
订单状态
签收时间
已有售后状态

是否支持普通售后
warranty_months
warranty_provider
warranty_period_status
application_eligibility

食品拆封是否排除退货
激活设备是否排除某类普通售后
```

这些信息必须由结构化数据和 Service 提供。质保相关字段 `warranty_months`、`warranty_provider`、`warranty_period_status`、`application_eligibility` 是唯一权威业务来源；即使 Knowledge 出现相同描述，也不能覆盖或替代这些数据和 Service 结论。

LLM 不负责最终判断。

### Knowledge

用于回答：

> 为什么？
> 怎么做？
> 去哪里处理？
> 有哪些安全操作步骤？

包括：

```text
产品说明
使用教程
Troubleshooting
政策解释
品牌服务渠道（`SERVICE_INFO`）
店铺联系渠道与服务说明（`SERVICE_INFO`）
品牌线下网点、品牌热线（`SERVICE_INFO`）
SN 查询与申请说明
所需材料说明
质保政策解释（说明性文本，不是权威业务事实）
```

Knowledge 可以辅助解释和导航，但不能替代 Service 的业务资格判断；渠道和联系方式不属于 `warranty_provider`。

---

## 11. Knowledge Scope

Phase 6 的 Knowledge 至少允许表达以下来源 / 适用范围：

```text
PLATFORM
CATEGORY
BRAND
PRODUCT
STORE
```

它们表示知识适用范围，而不是业务决策优先级。

例如：

```text
PLATFORM
七天退货政策解释

CATEGORY
食品相关退货说明

BRAND
品牌质保服务渠道

PRODUCT
具体型号排障文档

STORE
使用已验证 `OrderItem.store_key` 作为 `scope_key`，适用于该销售来源的 `SERVICE_INFO` / 店铺服务说明
```

STORE Scope Key 来自已验证 Order / OrderItem 业务数据；LLM 不得自行构造可信 Store Identity。

当知识之间存在覆盖或冲突时，不能单纯依靠 Scope 顺序让 LLM决定最终业务资格。

如果冲突涉及“能不能执行售后”，最终结论必须来自 Service。

---

## 12. 代表性场景

Afterflow 只需要覆盖能够验证架构的少量代表场景。

建议至少保留：

### 场景 A：普通商品

```text
普通售后 → PLATFORM
长期质保 → NONE
```

### 场景 B：品牌电子产品

```text
普通售后 → PLATFORM
质保 → BRAND
知识 → Troubleshooting + Brand Service Channel
```

### 场景 C：店铺质保商品

```text
普通售后 → PLATFORM
质保购买事实 → OrderItem.store_key / OrderItem.warranty_provider / OrderItem.warranty_months
STORE Knowledge scope_key → 已验证的 OrderItem.store_key
知识 → Store SERVICE_INFO / Service Instructions
```

### 场景 D：特殊类别商品

例如：

```text
食品拆封
设备激活
```

用于验证 Business Rule 与 Knowledge Explanation 的边界。

不需要覆盖现实世界全部平台、品牌和店铺规则。

---

## 13. 非目标

当前不建模：

```text
真实淘宝 / 拼多多 / 京东规则
完整 Seller Marketplace
旗舰店与第三方店的完整权限差异
品牌与平台之间的真实责任协议
消费者法律体系
真实物流履约
真实维修网络
SN 系统集成
跨组织客服系统
复杂 Policy Rule Engine
```

这些现实复杂性只作为设计背景，不属于 Afterflow 当前产品范围。

---

## 14. 冻结原则

后续 Phase 6 设计遵循以下原则：

1. `WARRANTY_SERVICE` 是质保请求，不代表质保责任方。
2. 普通售后当前统一由 PLATFORM 处理。
3. 质保责任主体只抽象为 `BRAND / STORE / NONE`，由 `warranty_provider` 表达。
4. `warranty_months`、`warranty_provider`、`warranty_period_status`、`application_eligibility` 是质保业务的唯一权威结构化 Business Data / Service Fact。
5. Knowledge 可以解释这些事实，但不能覆盖 Service 结论；服务渠道和联系方式属于 `SERVICE_INFO` Knowledge，不属于 `warranty_provider`。
6. 代表性 STORE 购买事实来自已验证的 `OrderItem.store_key`、`OrderItem.warranty_provider`、`OrderItem.warranty_months`；`store_key` 可作为 STORE Knowledge Scope Key，LLM 不得自行构造可信 Store Identity。
7. Product 保存商品本身信息和 `knowledge_key`；质保责任和期限优先为 OrderItem 级购买事实。
8. 不新增 Store 表、店铺账号、店铺权限或完整 Seller / Marketplace 模型。
9. Knowledge 不能决定有副作用业务操作是否允许执行。
10. 当前只建模代表性场景，不追求完整还原现实电商生态。
11. Human Support 是统一售后协调角色，不拆平台、品牌和店铺三套客服系统。