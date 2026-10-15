# T50.6 — Agent Knowledge Scope Boundary Fix

日期：2026-10-15（Asia/Shanghai）。结论：**T50.5 R1 的 Scope 阻塞已解除，可进入 T51 最终验收；本任务到此停止。** R2–R4 保留为已知局限，不宣称本次解决。

## 1. 原因与修复位置

旧链路把尚无可信商品身份的空 Scope 原样传给 Retrieval，Repository 不加 WHERE，首次耳机配对搜索因此包含家具。Runtime 还按 Scope 类型合并多次查询，可能留下上一商品的品牌/店铺或选中订单列表最后一件。

| 位置 | 当前行为 |
| --- | --- |
| `ToolContext` | 每 Turn 独立初始化固定 PLATFORM；不可变，不跨对话/Turn继承商品身份 |
| `AgentRuntime` | 成功 Business 结果建立完整身份组；切换查询前清旧值；多组歧义不选最后一件 |
| `SearchKnowledgeTool` | 检查所需可信Scope，显式区分CONTEXT、PLATFORM、STORE；缺失不调用Retrieval |
| `KnowledgeRetrievalService` | 非空过滤器才可搜索；空列表在Embedding/数据库之前抛KnowledgeScopeRequiredError |

同步更新Tool描述、客服提示、Eval参数字段目录及Knowledge/Service/架构文档。防护由代码执行，不依赖LLM遵守提示。

## 2. Scope规则

- 默认 `search_scope=CONTEXT` 必须有可信 PRODUCT；PRODUCT来自成功get_product或无歧义本人订单结果的knowledge_key，BRAND/CATEGORY来自同一商品，STORE仅来自经OrderService验证归属的订单项。
- 显式 `PLATFORM` 仅查固定 `(PLATFORM, afterflow)`，不要求先查订单；已有商品上下文也不扩展平台模式。显式 `STORE` 只查已验证购买店铺，缺少STORE拒绝。
- LLM只能选择上述三个模式，不能输入Product/Brand/Category/Store Key或全库模式。选择PLATFORM也只能取得平台知识，不授予商品/店铺范围。
- 缺少所需Scope返回失败 `KNOWLEDGE_SCOPE_REQUIRED`，没有Evidence；这与合法范围内搜索无命中的成功空数组不同。Agent应先查商品/本人订单，无法确定时澄清，不自动扩大范围。
- 新身份查询开始即清除旧商品/购买上下文，包括参数非法、业务拒绝与技术Retry；只有最终成功Business结果发布新身份。新组整体替换，不继承缺失字段。多个不同商品/店铺组合或空结果只保留平台；完全相同Scope组可去重。
- Knowledge Evidence不作为业务身份源。`get_related_knowledge(product_id/order_item_id)` 仍经原Service确定性查询并保持Evidence数组和权限行为；显式ID查询清除旧搜索身份，其Evidence不建立后续search身份。后续自然语言搜索需Business查询；明确订单项仍可用原确定性Tool直接获取店铺知识。

Scope约束知识适用范围，不替代订单归属或售后权限；未修改Confirmation/Handoff、Evidence Contract或售后业务语义。

## 3. 修复前后代表结果

| 场景 | 修复前 | 修复后 |
| --- | --- | --- |
| earbud_manual_pairing首次搜索，无商品Scope | 耳机manual + 家具manual | KNOWLEDGE_SCOPE_REQUIRED；零Retrieval调用 |
| get_product成功后搜索相同问题 | 耳机manual | 仅耳机manual，无家具 |
| 平台七天退换，无订单上下文 | 空Scope可能查询全库 | 显式PLATFORM只返回平台退换政策 |
| STORE查询，仅有商品数据 | 可能缺失边界或继承旧店铺 | Scope不足；本人订单成功后仅查对应STORE |
| 多商品/多店铺订单或切换商品 | 可能最后一项覆盖/混合旧字段 | 歧义只保留平台；明确商品后整组替换 |

修复前证据保留于T50.5报告及其scope_probes.json；新结果在 `t50_6_results/scope_probes.json` 与 `runtime_pg_pairing.json`。T50.5可执行探针已适配为检查空Scope拒绝，冻结Corpus、Dataset和原始结果均未改。

## 4. 验证

| 检查 | 结果 |
| --- | --- |
| Runtime、Knowledge Tool/Core、T50.5隔离及相关Service/API/Dataset测试 | 127 passed |
| 全量默认pytest | 374 passed / 17 skipped，91.50s；一条既有Starlette/AnyIO弃用警告 |
| 新增离线Scope回归 | 27项，含空Scope、平台/店铺、伪造Key、多目标、切换、失败、Tool/Provider Retry、跨Turn/Conversation及get_related兼容 |
| 显式PostgreSQL验收 | 3 passed；真实Qwen3 1024d + PostgreSQL16.15 / pgvector0.8.6 |
| 原11 Retrieval Cases | Lexical/Vector/Hybrid均11/11，Top-K身份/顺序与T50.5完全一致 |
| T50.5冻结校验/Scope隔离测试 | 通过；Manifest及所有受保护文件哈希不变 |
| 一次显式真实Agent Smoke | PASS；实际DeepSeek + Business Service + PostgreSQL/Qwen3，get_product → search_knowledge，仅耳机manual且最终Evidence归因有效 |

11 Case 的Hit/Recall均1.0，MRR依次0.9375/1.0/0.9375。向量阈值仍0.28，Hybrid仍0.5/0.5，Embedding/Chunking未改。17项默认skip包括14项既有PostgreSQL业务验收与3项新增显式验收；新增3项已单独开启执行。该PG Runtime集成测试采用Fake LLM和脚本Business Services，索引/Embedding真实；另一次真实Agent Smoke采用实际Services，二者不混同。

显式PG验收仅重建隔离的 `t50_5_regression` 派生索引，public全表内容摘要不变。真实Smoke经既有清理流程删除临时用户/会话/Trace，清理后public行数/内容摘要恢复一致（序列可前进）。Knowledge Corpus、Ground Truth、正式Markdown均通过前后SHA校验。产物位于 [`t50_6_results/`](t50_6_results/)；`validation.json`保留配置、代码指纹和验证汇总。Smoke原始Windows重定向日志有中文解码替换，ASCII Scope/PASS断言完整，摘要单独保存；后续CLI已固定UTF-8输出，未为修日志重复调用真实模型。

复现：

```powershell
python -m pytest -q
$env:AFTERFLOW_RUN_SCOPE_ACCEPTANCE='1'
python -m pytest tests/test_agent_scope_postgres.py -q
Remove-Item Env:\AFTERFLOW_RUN_SCOPE_ACCEPTANCE
python -m app.scripts.knowledge_evidence_smoke_test --scenario scope_pairing
```

## 5. T51边界

本次未发现仍阻塞T51的Scope问题。商品身份不足会明确失败；平台范围可显式使用；商品/店铺身份来自可信业务结果，失败、重试与跨对话不扩展Scope。

可以进入T51作最终验收，**不等同于Phase6已验收通过**。跨Turn需重新核实身份，多商品/多店铺需进一步定位，这是保守边界的行为取舍。T50.5 R2无答案误召回、R3相似候选污染、R4长段词频偏置继续保留，本任务没有修改语料、标签、模型、排序、Chunking或新增Tool，也未启动T51。
