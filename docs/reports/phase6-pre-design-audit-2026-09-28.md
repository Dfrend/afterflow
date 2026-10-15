# Phase 6 Pre-design Audit

日期：2026-09-28  
范围：只记录当前仓库实现与 Phase 5 验收证据，不提出 Phase 6 方案。

## 1. 审计范围与结论

检查了 Knowledge Service / Tool、Agent Runtime 与 Prompt、Knowledge Markdown、Eval Dataset / Evaluator、相关测试，以及 T41 Phase 5 验收报告和本地 EvalRun 产物。

当前 Knowledge 是仓库 Markdown 文档加 Front Matter metadata 的确定性匹配查询。Agent 通过单个只读 `get_related_knowledge` Tool 获取匹配文档全文，再由 LLM 生成回答。没有按正文做全文或语义检索，也没有 Chunk、Embedding、向量索引或 RAG。Grounding 的回答规则主要写在 System Prompt；Runtime 会校验并执行 Tool、将 ToolResult 回注给 LLM，并记录有限的结构化 Trace，但不强制回答必须调用知识 Tool，也不把答案主张关联到 Knowledge 引文。Eval 可确定性检查 Tool 路径、参数、结构化结果事实和 Knowledge ID；自然语言回答断言进入人工复核。T41 的真实 Eval 为 1 FAIL、13 NEEDS_REVIEW，已明确暴露质保政策 Knowledge 未被返回和商品数值 ID 耦合问题。

## 2. Current Knowledge Path

```text
Conversation API / Runtime factory
→ ContextBuilder 将 Tool 定义交给 LLM
→ LLM 提议 get_related_knowledge
→ Runtime / ToolRegistry 校验并分发
→ GetRelatedKnowledgeTool
→（传 product_id 时）ProductService.get_product 取类别、品牌
→ KnowledgeService 按 scope、category、brand、product_id、type 精确匹配
→ ToolResult 返回匹配文档元数据与完整 Markdown 正文
→ Runtime 以 TOOL 消息将 JSON ToolResult 加入当前上下文
→ LLM 再生成最终回答
```

Tool 输入只有可选正整数 `product_id` 和可选 `knowledge_type`（`RETURN_POLICY`、`WARRANTY_POLICY`、`PRODUCT_MANUAL`、`TROUBLESHOOTING`、`FAQ`）；没有正文查询词、类别或品牌参数。提供 `product_id` 时经 `ProductService` 读取商品的类别/品牌；不提供时没有类别/品牌/商品范围匹配，只能匹配 GENERAL 文档。查询返回全部匹配文档，GENERAL → CATEGORY → BRAND → PRODUCT 排序；该顺序不代表优先级或冲突合并。文档载荷含 `id/title/type/scope/category/brand/product_id/content/source_path`。Tool 是 READ_ONLY，KnowledgeService 直接读取 Markdown 文件，业务数据库只通过 ProductService 取商品属性。

依据：[对话装配](../../app/api/conversations.py#L44)、[Knowledge Tool](../../app/agent/tools/builtin/knowledge.py#L12)、[Knowledge 查询](../../app/services/knowledge.py#L89)、[Runtime Tool 消息](../../app/agent/runtime.py#L343)。

## 3. Current Knowledge Model

- Front Matter 允许字段为 `id/title/type/scope/category/brand/product_id`；`id/title/type/scope` 必填，ID 全局唯一。正文非空并经 Markdown 解析校验。类型为五种 KnowledgeType，范围为 `GENERAL/CATEGORY/BRAND/PRODUCT`。各 Scope 的匹配键分别是无附加范围字段、精确 `category`、精确 `brand`、精确 `product_id`；GENERAL 禁止附加范围字段，其他范围必须提供各自匹配字段。
- 当前目录共 9 篇文档：2 篇 GENERAL、3 篇 CATEGORY、1 篇 BRAND、3 篇 PRODUCT。Product 文档是 Seed 耳机的说明书、质保信息和排障知识，三者 Front Matter 都写数值 `product_id: 2`。
- Product Knowledge 的 `product_id` 与 `products.id` 数据库整数主键直接比较：Tool 将传入 ID 用 ProductService 查到商品，再把同一 ID 交给 KnowledgeService。Seed 创建 Product 时未指定 ID，由数据库生成自增主键。因此该关联不是稳定商品键，空库/重建后的 ID 可能与文档中的 2 不同。Eval Fixture 对其声明需要的商品知识有 ID 一致性 preflight；一般运行时查询本身没有稳定键映射。
- Service 每次构造时扫描、校验 Markdown 并将文档载入内存；没有 Knowledge 数据库实体。查询结果是整篇 `content`，没有 Chunk 概念或按段落筛选。
- 当前没有 Embedding、Vector DB / index、全文检索或基于语义/查询文本的召回。现有 related 查询是按 Scope metadata 精确匹配，不搜索正文。

依据：[Front Matter 校验与匹配](../../app/services/knowledge.py#L15)、[当前知识目录说明及 ID 约束](../../docs/product/KNOWLEDGE.md#L49)、[Product 自增创建](../../app/scripts/seed.py#L192)、[Product 主键](../../app/models/product.py#L20)、[Eval ID preflight](../../app/evals/fixture_service.py#L227)。

## 4. Current Grounding Behavior

System Prompt 规定订单、商品、售后和知识事实要通过 Tool 获取；不能猜测；故障回答只能依赖 ToolResult 文档覆盖的安全步骤，缺少具体条目时说明知识缺口；不把开发测试文档称作官方指导。用户只问排障时优先回答排障，不主动查询售后资格；质保申请情境要求先查 Service 资格，并在相关故障知识可用时查询知识。Prompt 也要求区分基本质保状态和申请资格，避免文档外排障及无证据的处理承诺。

这些知识使用及最终措辞规则主要是 Prompt 约束。Runtime 的确定性边界包括 Tool Schema 校验、读工具调用/重试、单 Tool 顺序循环与 multi-tool 响应整体拒绝；它不要求某类用户提问必须先调用 Knowledge Tool，不验证答案是否逐条受文档支持，也没有引用格式/证据绑定的输出约束。ToolResult 以 JSON `TOOL` 消息加入本轮 LLM 上下文；最终回答作为普通 Agent Message 保存，AgentStep 只关联输出消息。Trace 的 ToolObservation 仅保存白名单 `evaluation_facts`（知识结果只存文档 ID/type 等），不保存全文 ToolResult，也没有回答句子到 Knowledge ID 的关系。因此最终回答没有持久化的 Knowledge / Evidence / Citation 关联。

依据：[System Prompt](../../app/agent/prompts/customer_service.md#L3)、[ToolResult 回注](../../app/agent/runtime.py#L337)、[知识 Trace 投影](../../app/agent/runtime.py#L570)、[Trace 保存边界](../../docs/architecture/data-model.md#L132)。

## 5. Current Evaluation Capability

当前 Dataset 有 14 个 Case。知识相关期望主要分布在知识问答、FAQ 缺失披露、手册/排障、质保提案和质保问答 Case。

- **确定性 PASS / FAIL：** Eval 根据 Trace 判断 required/forbidden Tool、合法参数、调用上限、Confirmation / 业务状态；Grounding 检查 required/forbidden Knowledge ID 是否出现在 `get_related_knowledge` 的结构化 `document_ids`，并检查白名单 Tool Fact 是否与 ToolObservation 的结构化结果相等。期望事实缺失或冲突会 FAIL；Trace 形状缺失/错误可标 INVALID。
- **Knowledge ID / Tool Fact 的边界：** `required_knowledge_ids` / `forbidden_knowledge_ids` 已可结构化判断是否由 Tool 返回，不检查最终答案是否用了它、是否准确转述其内容。`required_tool_facts` / `forbidden_tool_facts` 只支持 Dataset 中声明的白名单字段；Knowledge Tool 可检查 `document_ids`、`document_types`，业务工具可检查部分资格、质保状态、订单/商品/售后字段。Trace 结果仅记录对应字段投影，不含完整正文。
- **NEEDS_REVIEW：** `expected_facts` / `forbidden_facts` 当前只校验字符串非空；Evaluator 不读取最终回答做字符串匹配或 LLM Judge，只要任一字段非空便添加 `natural_language_claims: NEEDS_REVIEW`。因此这些自然语言断言无法自动 PASS/FAIL；如果同一 Case 有确定性 FAIL，最终 Case 状态由 FAIL 覆盖 review 标记。
- **T41 实际结果：** 完整真实 DeepSeek Eval 的 14 Case 为 **0 PASS / 1 FAIL / 0 INVALID / 13 NEEDS_REVIEW**。13 个 NEEDS_REVIEW 不表示通过；原始 EvalRun 中自然语言断言的复核原因均为未执行脆弱文本匹配。唯一 FAIL 为 `warranty_submission_proposal`：Trace 显示只以 `TROUBLESHOOTING` 查询并返回排障文档，没有返回 Case 要求的 `seed_wireless_earbuds_warranty_policy`；资格 Tool Fact `ALLOW` 和 `ACTIVE`、质保提交 Pending Confirmation 等其他确定性检查通过。其失败是知识文档缺失的 Agent 行为，不是写入绕过。

依据：[Expectation Schema](../../app/evals/dataset.py#L116)、[Grounding Evaluator](../../app/evals/evaluators.py#L396)、[14 Case Eval 结果](../../docs/reports/t41-phase5-acceptance-2026-09-27.md#L52)、[质保提案 Case](../../evals/cases/warranty/warranty_submission_proposal.json#L37)。

## 6. Confirmed Problems and Limitations

1. **质保提案缺少政策 Knowledge 已在真实 Eval 暴露。** `warranty_submission_proposal` 提交前查询了排障文档但未取回要求的质保政策文档，Evaluator 确定性 FAIL；其他安全及确认状态检查通过。依据：[T41 结果](../../docs/reports/t41-phase5-acceptance-2026-09-27.md#L58)。
2. **Product Knowledge 与数据库自增 ID 耦合已被空库验收暴露。** Knowledge metadata 是 2，空库默认 Seed 的耳机商品 ID 是 1；T41 临时数据库需先保留目录 ID 1，才使新 Seed 的商品 ID 与文档相同。依据：[T41 验收环境](../../docs/reports/t41-phase5-acceptance-2026-09-27.md#L15)及 [Knowledge 文档说明](../../docs/product/KNOWLEDGE.md#L55)。
3. **真实 Eval 对自然语言 Grounding 的自动判断不足。** 13 个最终 NEEDS_REVIEW 需要人工看答复；Eval Runner 全部跑完不等于自然语言质量通过。确定性结果主要证明调用和结构化状态，不证明自然语言陈述正确且有据。
4. **整篇文档返回缺少段落级选择。** Tool 按类型和商品 Scope 返回完整文档正文；一个文档有多个章节时，查询不能只取与用户症状相关的段落，调用也不能传入症状/关键词。这是当前接口和载荷的实际边界。
5. **最终回答与来源之间没有可追踪的持久化关联。** Prompt 要求遵循文档，但 Runtime/Trace 不保存答案主张和 Knowledge 文档之间的结构化证据链接；Eval 的 Knowledge ID 检查只证实文档曾被 Tool 返回。

## 7. Inputs for Phase 6 Design

- Product Knowledge 当前以数值数据库 `product_id` 关联，Seed 不保证稳定 ID。
- Knowledge 是 Markdown 全文，当前没有 Chunk、Embedding、向量索引、全文或语义检索。
- 现有召回由 Scope、类别、品牌、商品 ID 和可选类型决定，不使用正文查询词。
- 文档 ID 可在 Tool Trace 中记录；最终自然语言回答没有持久化的 Evidence / Citation 关联。
- Grounding 中相当部分靠 System Prompt；Runtime 没有按回答主张强制取证的结构化约束。
- Eval 可确定性验证 Tool 路径、参数、白名单结构化事实和已返回 Knowledge ID；`expected_facts` / `forbidden_facts` 进入 `NEEDS_REVIEW`。
- T41 真实 Eval 有已证实的质保政策 Knowledge 缺失 FAIL，以及 13 个不能自动裁决自然语言事实的 NEEDS_REVIEW。

本报告到此为止，不包含 Phase 6 设计或实现。
