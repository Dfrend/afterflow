# Knowledge 文档体系

仓库根目录 `knowledge/` 下的 Markdown 文件是正文和 metadata 的唯一来源。`KnowledgeService` 将其解析为稳定的 `KnowledgeDocument` 和 `KnowledgeChunk`；`KnowledgeIndexPipeline` 将 Chunk 派生写入 PostgreSQL 的 Lexical / Vector Index；独立 `KnowledgeRetrievalService` 提供元数据过滤、词法/向量召回和简单融合排序。索引可从 Markdown 完整重建。Agent 的 `get_related_knowledge` 与 `search_knowledge` 均将结果映射为统一的 Chunk 级 `KnowledgeEvidence[]`；底层仍复用确定性 Metadata Lookup 与独立 Retrieval Core。

## 文档目录

```text
knowledge/
├── general/
├── categories/
├── brands/
└── products/
```

目录仅用于文件组织，知识适用范围由 Front Matter 的 `scope` 与 `scope_key` 决定。

## 类型与范围

`KnowledgeType`：`POLICY`、`PRODUCT_INFO`、`USER_GUIDE`、`TROUBLESHOOTING`、`SERVICE_INFO`、`FAQ`。主题通过可选 `topic` 表示，例如 `RETURN`、`WARRANTY`、`PAIRING`、`AUDIO`。

`KnowledgeScope`：`PLATFORM`、`CATEGORY`、`BRAND`、`STORE`、`PRODUCT`。

每篇文档使用以下 Front Matter：

```yaml
---
id: seed_wireless_earbuds_manual
title: Seed Wireless Earbuds 使用说明
knowledge_type: USER_GUIDE
scope: PRODUCT
scope_key: seed_wireless_earbuds
---
```

支持字段：`id`、`title`、`knowledge_type`、可选 `topic`、`scope`、`scope_key`、`version`。`id` 映射为领域模型的 `document_id`。`id` 全局唯一且迁移时保持稳定；`id`、`title`、`knowledge_type`、`scope`、`scope_key` 必填，正文不得为空。枚举值必须符合目标模型，未知 metadata、无效 YAML/Markdown 或重复 ID 会报错，不会静默跳过。

Scope Key 约定：

- PLATFORM 使用平台稳定键，例如 `afterflow`。
- CATEGORY 和 BRAND 使用小写 snake_case 键，例如 `electronics`、`xiaomi`。
- PRODUCT 必须使用 `Product.knowledge_key`，例如 `seed_wireless_earbuds`；不得使用数据库数值 `product_id`。
- STORE 使用已验证 `OrderItem.store_key`。LLM/Tool 输入中的自由文本不是可信 Store Key。

`Product.knowledge_key` 唯一且持久；Seed 明确提供可重复使用的键，Eval Fixture 通过该键验证 Product Scope 文档关联。`OrderItem.store_key` 是购买事实来源，不建模独立 Store 实体。

## Document / Chunk Pipeline

`KnowledgeService.load_documents()` 按相对路径顺序加载全部 Markdown；`parse_document(path)` 校验 Front Matter 并生成 `KnowledgeDocument`。模型包含 `document_id`、标题、目标枚举 metadata、可选 `version`、`source_path` 和完整 Markdown 正文。`document_id` 来自 Front Matter `id`，跨目录全局唯一；重复时加载失败，并报告当前与冲突文档的路径。

`KnowledgeService.chunk_document(document)`、`build_chunks()` 和 `list_chunks(document_id=None)` 提供分块入口与结果查询。`KnowledgeChunk` 带有 `document_id`、局部 `chunk_id`、`heading`、section 正文、继承的 Knowledge metadata 和 `source_path`；`evidence_id` 为 `{document_id}:{chunk_id}`。这些是内存领域模型，不创建数据库表。

以 H2（`##`）作为 Section 边界；更深层标题保留在所属 Section 正文里。H2 之前的非空引言形成 `intro` Chunk。没有 H2 的文档形成一个 Chunk，H1 用作 heading，正文不重复包含该 H1。空 Section 作为边界但不生成空 Chunk；正文只有空 Section 时该文档返回空列表。

Chunk ID 优先取 Heading 末尾的显式标记，例如 `## 左耳无声 {#left_ear_no_sound}`。显式 ID 只接受小写字母、数字、下划线和连字符，且同一 Document 内不得重复。未显式指定时，将 Heading 做大小写折叠和标点归一化为稳定 slug；Unicode 字母（包括中文）保留。重复 Heading 生成 `_2`、`_3` 等局部后缀。Chunk 不按列表序号命名，所以无关 Section 的插入或正文修改不会改变其他 Section 的 ID；Heading 本身更名时，如需保持 ID，应使用显式标记。

Chunking 跳过空 Section，不做 Token Window 或排序。解析和分块错误会带 `source_path`、`document_id`（无法读取 Front Matter 时标为 unknown）和具体原因。

## Index Pipeline

`KnowledgeIndexPipeline.rebuild_all()` 每次从 Markdown 重新加载文档并构建 Chunk，校验稳定身份后生成 lexical representation 和 Embedding，最后通过单个 Repository 事务完整替换索引。解析、Embedding 或数据库写入失败时不会静默跳过；发生在提交前的失败会保留上一版索引。空知识集会清空派生索引，文档删除和身份变化会在重建后反映到表中。入口：`python -m app.scripts.rebuild_knowledge_index`。

PostgreSQL 表 `knowledge_chunk_indexes` 使用 `(document_id, chunk_id)` 复合主键；`evidence_id` 仍是 `document_id:chunk_id`。表保存文档标题、Chunk 正文与 metadata、`lexical_text`、`AFTERFLOW_EMBEDDING_DIMENSION` 维 Embedding（默认 1536）。Lexical Index 使用 PostgreSQL `to_tsvector('simple', lexical_text)` GIN 表达式索引；构建 lexical representation 时保留英文/型号/SN token，并为连续中文生成单字和相邻双字 token。查询时忽略单字中文词，降低常见字造成的误命中。Vector Index 使用 pgvector `VECTOR(AFTERFLOW_EMBEDDING_DIMENSION)` 与 HNSW cosine 索引；Repository 用 `<=>` 执行 Top-K cosine 查询。该配置必须在 PostgreSQL 初始化前设置，范围为 1–2000。维度变化时初始化会删除旧派生 Index 表，随后从 Markdown 全量 rebuild；不迁移旧向量。Metadata B-tree 索引覆盖 Knowledge Type、Scope 和 Scope Key。

初始化会安装 PostgreSQL `vector` extension 并确保相关索引存在；Compose 使用包含 pgvector 的 PostgreSQL 16 镜像。`AFTERFLOW_EMBEDDING_DIMENSION` 是 Embedding Provider、Index Schema、rebuild 与 Retrieval 共用的唯一维度配置；Provider 返回维度不符会在写入前失败。

`EmbeddingProvider` 与 Chat LLM 独立。默认 `deterministic` Provider 仅用于测试/离线验证，不具备语义质量；需要真实向量时，将 `KNOWLEDGE_EMBEDDING_PROVIDER=http` 并配置 `KNOWLEDGE_EMBEDDING_BASE_URL`、`KNOWLEDGE_EMBEDDING_MODEL` 和可选 `KNOWLEDGE_EMBEDDING_API_KEY`，服务端需兼容 `/embeddings` JSON API。pytest 使用 Fake/Deterministic Provider，不调用外部模型。

Index 表是 Markdown 的派生缓存，不能作为知识编辑源。为 T44 已存在的索引表补加标题列后，应运行 `python -m app.scripts.rebuild_knowledge_index` 以从 Markdown 恢复完整派生数据。

## 独立 Retrieval Core

`KnowledgeRetrievalService.search(KnowledgeRetrievalRequest)` 可脱离 Agent Runtime 使用，返回 `KnowledgeRetrievalResponse{results, observation}`。Request 接收 query、必须非空的 `scope_filters`、可选 `knowledge_type`、`topic` 和 `top_k`；每个 Scope Filter 是精确的 `(scope, scope_key)`，多个 Filter 采用 OR 关系，Knowledge Type 与 Topic 再以 AND 关系筛选。T50.6 起空 Scope Filter 抛 `KnowledgeScopeRequiredError`，在 Embedding/数据库调用前拒绝；不回退全库或平台。Service 原样使用调用方传入的可信 Scope 身份，不解析或推断业务身份。

PostgreSQL 使用 `to_tsquery('simple', ...)` 的词法候选与 pgvector cosine Top-K 候选。SQLite 只用于轻量测试，其词项重叠和内存 cosine 计算不是生产检索后端。默认候选数是 `min(max(top_k * 4, top_k), 100)`；最小向量 cosine similarity 默认 0.28，可在构造 Service 时配置。低于阈值的纯向量候选丢弃；词法命中仍可保留。

融合分数由词法 rank 对当前候选最大 rank 归一化、向量 cosine similarity 映射到 `[0, 1]`，再按默认各 0.5 权重相加。两路命中相同 `document_id:chunk_id` 时合并为一项 `HYBRID` 结果；单路分别为 `LEXICAL`、`VECTOR`。分数相同按 `document_id`、`chunk_id` 排序。空候选返回空 `results`。Observation 暴露请求过滤条件、候选数、返回身份、逐项分数与方法及耗时。

`DeterministicEmbeddingProvider` 仅用于可重复测试，不具备语义召回质量；验证同义表达时应使用真实 Embedding 模型或有意设计的 Fake Provider。Retrieval Core 本身不推断 Scope，也不做 Query Rewrite 或 LLM Reranking。Agent Tool 将结果转换为 `KnowledgeEvidence`，不改变 Service 业务结论。

## 查询方式

`KnowledgeService.list_documents(knowledge_type, topic, scope, scope_key)` 按字段组合筛选。`get_document(id)` 返回单篇。`get_related_knowledge(scope_keys, knowledge_type, topic)` 返回 `scope_keys` 所列 Scope 的精确匹配文档，包括 PLATFORM；Agent Tool 随后构建 Chunk 并返回 `KnowledgeEvidence[]`。展示顺序为 PLATFORM → CATEGORY → BRAND → STORE → PRODUCT；排序不是业务规则优先级，也不表示知识可覆盖 Service 结论。

Agent 的 `get_related_knowledge` Tool 可基于 Product 查询其稳定 `knowledge_key`；传入 `order_item_id` 时先经 `OrderService` 验证订单项归属，再从订单项获取可信 `store_key` 和商品关联信息。Tool 不接受调用方自行提供 `store_key`。`search_knowledge` 接受用户查询文本及类型/Topic/Top-K 条件，调用 `KnowledgeRetrievalService`；Scope Filter 仅来自先前成功的 Business Product/Order Tool 结果，Knowledge Evidence 不建立业务身份，不暴露给模型伪造。两种 Tool 的 `evidence_id` 均为 `{document_id}:{chunk_id}`，每项包含 metadata、内容和 `retrieval_method`；确定性查询标为 `METADATA`，自然语言搜索保留 `LEXICAL`、`VECTOR` 或 `HYBRID`。

质保期限、质保提供方、质保期状态和申请资格仍是结构化业务事实，必须由 Service / Business Tool 提供。Knowledge Evidence 中的相似文字不能覆盖这些结论。

HTTP API：`GET /knowledge` 支持 `knowledge_type`、`topic`、`scope`、`scope_key`；`GET /knowledge/{document_id}` 返回单篇内容。Service 每次构造时扫描并校验文件。

## 已迁移的九份文档

- `general/`：七天退换与通用质保政策说明，Scope 为 PLATFORM。
- `categories/food/`、`categories/electronics/`、`categories/furniture/`：类别说明与使用指南。
- `brands/xiaomi/`：品牌质保示例。
- `products/seed_wireless_earbuds/`：Seed 商品使用、质保说明与故障排查，Scope Key 固定为 `seed_wireless_earbuds`。

当前文档是开发/测试样例。知识中的质保期限或资格文字只能作为说明，权威质保事实来自已验证 OrderItem，资格和质保期状态来自 Service；知识正文不得覆盖结构化事实或 Service 结论。

## Evidence Attribution (T47)

Agent final responses use the structured contract `{ "answer": string, "used_evidence_ids": string[] }`. `used_evidence_ids` may contain only stable `document_id:chunk_id` identities returned by a successful Knowledge Tool during the same Agent turn. Runtime deduplicates retrieved identities, rejects repeated or unobserved IDs, and does not carry evidence across turns. An empty list is valid for greetings and answers based only on Business Tool facts.

AgentStep trace stores retrieved document IDs, chunk IDs, evidence IDs, used evidence IDs, and retrieval methods as minimal JSON facts; it does not store Knowledge content. Business facts such as warranty duration, provider, status, and eligibility remain authoritative Service results and never require Knowledge evidence IDs.

## Retrieval Evaluation (T48)

独立检索评测使用 evals/retrieval_dataset.json，不启动 Agent Runtime、不调用 Chat LLM。每个 Case 声明稳定的 document_id:chunk_id Required / Forbidden 身份、可信 Scope Context、可选 Knowledge Type / Topic 和 Top-K。加载器拒绝未知字段、重复 Case / Chunk 身份、相互冲突的期望和不存在于当前 Markdown 的 Chunk 引用。

从仓库根目录显式运行 PostgreSQL Eval：

~~~powershell
python -m app.evals.retrieval_runner
~~~

Runner 默认使用当前配置的真实 Embedding Provider，要求 PostgreSQL / pgvector 可访问，并先校验 PostgreSQL Index 的 Chunk 身份集合与当前 Markdown 完全一致。若 Knowledge Source 有变化，先运行 python -m app.scripts.rebuild_knowledge_index。离线诊断可以显式加 --allow-deterministic；Deterministic Embedding 不代表语义质量。

每次运行同时报告 lexical_only、vector_only 和 hybrid，三种模式使用同一阈值和候选数。额外的 vector_unthresholded_diagnostic 仅用于查看原始近邻分数，包括低于正式阈值而未进入结果的候选；它不作为已阈值检索质量的基线。Hybrid 默认 lexical / vector 权重各 0.5，向量阈值默认 0.28，可通过 CLI 明确覆盖。

Hit@K、Recall@K 和 MRR 在具有 Required Chunk 的 Case 上做宏平均；每个 Case 使用其自身的 K。Recall 的分母是该 Case 声明的 Required Chunk 数量。期望空结果的 Case 不进入相关性指标分母，另行计算 Empty Result Accuracy。Case 结果保留 Top-K 顺序、Identity、Lexical / Vector / Final Score、Retrieval Method、过滤器检查、耗时和失败原因。可选 expected_order 检查多个 Required Chunk 的相对名次。

JSON 与 Markdown 报告写入默认忽略目录 eval-results/retrieval/。报告记录 Dataset 与评测器版本、Dataset / Knowledge SHA-256、Git commit、检索代码 SHA-256 与工作区状态、Embedding Provider / Model / Dimension、PostgreSQL / pgvector 版本、Retrieval 配置、汇总指标和逐 Case 结果。当前 Dataset 的 STORE Case 使用一份短小的示例知识文档；其内容明确说明门店服务信息尚未核实，不是实际质保承诺。

本次真实 Qwen3 / PostgreSQL 评测把 0.25 调到 0.28：三条不同 Scope 的无关查询中最高误召回分数为 0.2669，最低正确目标分数为 0.5965；0.28 保留全部 8 个相关 Case 并使三条空结果都通过。该值是这版小型 Dataset 的经验阈值，后续 Dataset / Model 变化时应重新测量。11 Case 基线上 lexical-only 的 Hit@K / Recall@K 为 1.0 / 1.0、MRR 为 0.9375；vector-only 为 1.0 / 1.0、1.0；默认 Hybrid 为 1.0 / 1.0、0.9375。当前样本没有显示 Hybrid 相对单路检索的整体收益，因此没有调整融合权重。


## Agent Evidence and Grounding Evaluation (T49)

Agent Eval Case 在 `expectations.grounding` 中可分别声明 `required_documents`、`required_chunks`、`forbidden_chunks`、`required_evidence` 和 `forbidden_evidence`。Chunk 与 Evidence 身份都使用 `document_id:chunk_id`，但含义不同：Required Chunk 检查成功 Knowledge Tool Trace 是否检索到目标；Required Evidence 检查最终回答的 `used_evidence_ids` 是否实际引用目标。相同身份可以同时出现在两类期望中。旧 `required_knowledge_ids` / `forbidden_knowledge_ids` 保留为兼容字段。

Retrieval Correctness 只读当前 Agent Trace 中成功 Knowledge Tool Observation 和最终步骤记录的 Document / Chunk / Evidence 身份，不会重新调用 Retrieval Service。`allowed_scope_pairs` 为需要隔离验证的 Case 声明允许的 `(scope, scope_key)`；Trace 只保存 Evidence ID 与 Scope metadata，不保存知识正文。`expect_no_evidence` 可明确要求搜索无结果。

Evidence Attribution 对每个 AgentRun 独立验证最终回答的 Evidence 引用属于同一轮已检索集合，检查 Required / Forbidden Evidence；不会把上一轮 Evidence 合并进来。Required Evidence 可由 Case 内任一轮合法的最终回答满足，但该轮仍必须自行检索该 Evidence。检索命中但未使用会分别显示为 Retrieval PASS 与 `MISSING_REQUIRED_EVIDENCE`。自然语言期望仍报告 `NEEDS_REVIEW`；不会使用字符串包含关系或 LLM Judge 推断回答语义。Business Facts、Confirmation、Handoff、Authorization 与业务状态继续由原有确定性 Evaluator 判定，Knowledge Evidence 不参与覆盖。报告增加 Required Document / Chunk Hit Rate、Evidence Attribution Correctness、Grounding Violation / Review Count。


Verified Order Scope propagation: after a successful `list_user_orders` or `get_order` Service Tool, Runtime carries only the returned OrderItem Product `knowledge_key` and `store_key` into `search_knowledge` Scope Filters. A Store key is never accepted from LLM arguments. For deterministic `get_related_knowledge`, STORE warranty lookup should use the owned `order_item_id`, allowing `OrderService` to verify ownership and supply the store key.


## T50.5 隔离鲁棒性语料与评测

`evals/t50_5/knowledge/` 是独立合成测试根目录，不能并入正式 `knowledge/`。30 Documents / 160 Chunks，五篇长说明书保留 H2 章节与 H3 子段落；显式 `{#chunk_id}`、严格 Metadata 与稳定 `document_id:chunk_id` 沿用 T42/T43。全部品牌、型号与服务约定均为虚构测试数据。`author_corpus.py` 保存 Codex 编写的源文；每份文档标题和 intro 标识合成数据。

`development.json` / `holdout.json` 为冻结的 30/20 Case。实验字段 `allowed_scopes` / `expected_empty` 在专用加载器中分别映射到现有评测契约 `scope_context` / `expect_empty`，不改变 T48 Dataset。`ground_truth_review.json` 保存逐题源段快照、负样本缺失事实说明及二次核对记录；该记录由 Codex 完成，不等于人工签字或检索分数自动生成标签。`manifest.json` 锁定 Corpus、两份 Dataset、Review 的 SHA-256，新增文档、内容或标签变化均拒绝执行；有意更新需新版本并重新冻结，禁止根据 Holdout 结果修标签。

离线解析、Chunk Validation、标签与冻结校验：

```powershell
python -m app.evals.t50_5
```

显式真实验收（默认 pytest 不调用 LM Studio 或数据库）：

```powershell
python -m app.evals.t50_5 --real --output-dir docs/reports/t50_5_results
```

该命令要求配置 HTTP `text-embedding-qwen3-embedding-0.6b`、1024 维、已安装 pgvector 的 PostgreSQL。只创建/重建保留 schema `t50_5_corpus` 与 `t50_5_regression` 的 Knowledge 索引，不执行 public migration、Seed 或正式索引 rebuild；所有 ORM 写语句通过 `schema_translate_map` 显式限定 schema。第二个 schema 从正式 Markdown 读取副本，用原有 11 Case 回归。重复 rebuild 并注入过期 Chunk 验证残留清理，保存运行前后 public 全表 count/hash 与正式知识文件 SHA-256 证明隔离。

三种模式共享 Corpus/Query/Scope/Top-5。正式比较使用当前 0.28 阈值与 0.5/0.5 Hybrid 权重；0.25 和 0.45 只在 Development 上作为预声明诊断，Holdout 只执行当前配置。未调整生产 Threshold/Ranking 或 Chunking。Hit/Recall/MRR 只统计有 required 的 Case；空结果误召回率按预期空结果 Case 计，严格 PASS 还要求无 forbidden 片段及所有隔离检查通过。评测报告和逐 Case 分数保留在 `docs/reports/t50_5_results/`，分析见 `docs/reports/t50_5_retrieval_robustness.md`。


## T50.6 Agent Scope 缺失处理

`search_knowledge` 增加有限的 `search_scope` 参数：默认 `CONTEXT` 必须有可信商品身份；显式 `PLATFORM` 只查固定平台；显式 `STORE` 只查本人订单中已验证的店铺。缺少所需 PRODUCT/STORE 时返回失败 `KNOWLEDGE_SCOPE_REQUIRED`，与“合法范围内没有知识”的成功空数组区分，不调用Embedding或数据库。该参数不允许任意Scope Key，不通过LLM语义分类决定权限或适用身份。

每轮只保存一组一致的商品/购买上下文。`get_product` 和无歧义的 `get_order`/`list_user_orders` 成功后替换整组；多个不同商品/店铺组合要求进一步定位，不取最后一件，也不混合上一商品的品牌/店铺。开始新的身份查询先清旧值，失败/重试不会留下新身份；不同Conversation和Turn均不共享Scope。Knowledge Tool正文和返回Evidence不能作为身份源。确定性 `get_related_knowledge` 本身仍可用ID经Service查阅；显式切换ID会清除旧搜索上下文，但不会从其Evidence反推商品身份。

T50.5冻结Corpus、Ground Truth与历史结果不变；其旧空Scope全库重放是修复前证据。可执行诊断已改为检查Core/Tool拒绝空Scope，真实回归输出使用独立 `docs/reports/t50_6_results/`。R2无答案误召回、R3相似候选污染、R4长段词频偏置仍保留，不是本次Scope修复的收益。

```powershell
python -m pytest tests/test_agent_scope_boundary.py tests/test_t50_5_retrieval_lab.py -q
$env:AFTERFLOW_RUN_SCOPE_ACCEPTANCE='1'
python -m pytest tests/test_agent_scope_postgres.py -q
Remove-Item Env:\AFTERFLOW_RUN_SCOPE_ACCEPTANCE
python -m app.scripts.knowledge_evidence_smoke_test --scenario scope_pairing
```

PostgreSQL验收与真实Agent Smoke必须显式执行，不进入默认pytest。前者复用隔离的派生索引验证真实Qwen3/pgvector边界及原11Case，Runtime的BusinessService/LLM采用脚本；后者使用真实DeepSeek、实际Service和PostgreSQL，临时Conversation/Trace/用户由既有Smoke清理流程删除。


## Phase 6冻结（T51，2026-10-15）

当前Knowledge/Retrieval/Evidence契约以 **PASS WITH KNOWN LIMITATIONS** 冻结，详见 `docs/reports/phase6-final-acceptance-2026-10-15.md`。T51未修改Corpus、Ground Truth、Embedding、阈值0.28、权重0.5/0.5或Chunking；原11Case和冻结50Case三路结果均可复核。R1 Scope边界已关闭；R2–R4继续保留。检索/归因是结构化能力，不能据Hit@K或合法Evidence引用自动判定自然语言回答正确。真实Agent首轮仍有5个FAIL和11个NEEDS_REVIEW，未通过改标签或挑选重跑结果消除。
