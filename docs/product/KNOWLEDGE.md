# 知识文档体系

知识正文和 metadata 以仓库根目录 `knowledge/` 下的 Markdown 文件为唯一文件来源。`KnowledgeService` 扫描和校验文档并提供确定性 metadata 查询；当前没有 Embedding、向量数据库、RAG、LLM 或政策冲突合并。

## 目录

```text
knowledge/
├── general/
├── categories/
├── brands/
└── products/
```

现有目录包括通用规则、类别知识、Xiaomi 品牌示例和 Seed 耳机商品知识；细目见下文。

## 类型与范围

`KnowledgeType`：`RETURN_POLICY`、`WARRANTY_POLICY`、`PRODUCT_MANUAL`、`TROUBLESHOOTING`、`FAQ`。

`KnowledgeScope`：`GENERAL`、`CATEGORY`、`BRAND`、`PRODUCT`。

每篇文件以 YAML Front Matter 开始：

```yaml
---
id: general_warranty_policy
title: 通用质保申请参考规则
type: WARRANTY_POLICY
scope: GENERAL
---
```

支持字段：`id`、`title`、`type`、`scope`、`category`、`brand`、`product_id`。`id` 全局唯一；`id`、`title`、`type`、`scope` 必填，正文不得为空。

- `GENERAL` 不得设置 `category`、`brand`、`product_id`。
- `CATEGORY` 必须提供 `category`。
- `BRAND` 必须提供 `brand`。
- `PRODUCT` 必须提供正整数 `product_id`。
- CATEGORY/BRAND/PRODUCT 文档还可提供其他有效匹配 metadata；例如商品级耳机文档同时标记了品牌和类别。
- type/scope 必须是上述 Enum 值；不支持额外 metadata。Front Matter YAML、重复 id 或 Markdown 解析失败均明确报错，不会静默跳过。

## 查询方式

`KnowledgeService.list_documents(type, scope, category, brand, product_id)` 按传入字段组合过滤。`get_document(id)` 返回单篇。`get_related_knowledge(category, brand, product_id, type)` 返回类型可选过滤的全部 GENERAL 文档，以及精确匹配商品类别、品牌和商品 id 的类别级、品牌级、商品级文档；按 GENERAL → CATEGORY → BRAND → PRODUCT 排序。此排序仅为展示顺序，不表示自动覆盖或法律优先级。

API：`GET /knowledge` 支持 `type`、`scope`、`category`、`brand`、`product_id`；`GET /knowledge/{document_id}` 返回单篇内容。Service 每次构造时扫描并校验文件。

## 当前测试知识

- `general/`：七天退换参考规则、通用质保参考规则。
- `categories/food/`：Food 特殊退换申请参考规则。
- `categories/electronics/`：电子产品质保申请说明。
- `brands/xiaomi/`：Xiaomi 送保流程示例。
- `products/seed_wireless_earbuds/`：Seed Wireless Earbuds 使用说明、质保信息及少量故障排查，现覆盖单侧无声/断连、无法充电、无法配对/频繁断连。Front Matter 当前 `product_id: 2`。当前 PostgreSQL Seed 商品 ID 为 2，单元验收 fixture 也使用 2；但 `seed.py` 依赖数据库自增主键，并未显式固定商品 ID，因此全新/重建数据库不保证仍为 2。运行 `get_related_knowledge()` 前应确认本地 Seed 商品 ID 与 Front Matter 一致；不一致时需同步更新知识 metadata。PostgreSQL 验收测试会读取实际商品 ID。
- `categories/furniture/`：升降椅安装说明（类别级，而非独立商品级文档）。

以上文件均为开发/测试知识。尤其 Xiaomi 品牌政策不代表 Xiaomi 的真实商业承诺或正式质保规则；上线前须由业务与合规方核实替换。知识查询不执行售后资格判断，业务规则仍由 `AfterSalesService` 负责。
