# Phase 6 Final Acceptance

日期：2026-10-15（Asia/Shanghai）。验收范围：T42–T50.6及T51收口。

**Final Decision：PASS WITH KNOWN LIMITATIONS。Phase 6标记Frozen。** 核心检索/Evidence/Eval能力、可信Scope与业务安全验收通过；真实Agent首轮仍有5个FAIL、11个NEEDS_REVIEW，不视为全部场景通过，也不宣称生产级。此次没有修改应用代码、测试、Corpus、Ground Truth或检索参数，只更新必要文档和验收产物；没有Commit、Tag、远程发布或启动Phase7。

T52归档说明：以上Git状态与执行记录描述T51当时的验收快照。正式提交与本地Tag见 [T52收尾报告](t52_phase6_git_release.md)。控制台日志及JUnit未纳入仓库，表中的TXT/XML是本地保留位置；已提交JSON摘要、首轮失败、复核和检索证据不变。原始工作树清单保存在 `acceptance-worktree-manifest.json`，正式Git内容清单为 `freeze-manifest.json`，详见 [产物保留清单](phase6-final-acceptance-2026-10-15/release-packaging.json)。

## 1. Scope & Deliverables

已核对迁移、稳定身份、Markdown→Chunk→Index、FTS/pgvector/Qwen3、双Knowledge Tool、当前Turn Evidence、确定性Grounding、Scope边界及原有Confirmation/Handoff/Authorization。完成默认测试、此前跳过的完整PG业务验收、冻结语料重放、真实DeepSeek17Case、有限复核和真实端到端Smoke。

主要交付：更新README、Phase6入口/设计/任务状态、总架构/数据流、Knowledge与Eval使用文档；新增本报告、机器摘要、原始首轮/复核结果、检索结果、隔离与密钥审计、冻结文件清单。完整工件位于 [`phase6-final-acceptance-2026-10-15/`](phase6-final-acceptance-2026-10-15/)，入口是 `summary.json` 和 `freeze-manifest.json`。

正式Knowledge为 **10 Documents / 14 Chunks**。独立合成Corpus为 **30 / 160**，Robustness Dataset为 **50 Cases，Development30 / Holdout20**。没有把实验知识合入正式目录或索引。

## 2. Exit Criteria Checklist

按 `phase6-grounded-agent-quality.md` 第14节的原12项逐项核对；机制实现与模型质量分别标记。

| # | 原Exit Criterion | 结论 | 证据与限制 |
| ---: | --- | --- | --- |
| 1 | Product Knowledge不以数值product_id作长期身份 | PASS | Product.knowledge_key；T42 PG迁移/唯一约束测试 |
| 2 | Document/Chunk稳定身份 | PASS | 解析/Chunk测试；30/160和10/14重复rebuild身份一致 |
| 3 | 自然语言Knowledge Retrieval | PASS | PG FTS/pgvector/Qwen3与真实Scope pairing Smoke |
| 4 | 保留确定性Scope/Type查询 | PASS | get_related_knowledge原11Case、真实earbud_manual_pairing |
| 5 | 固定Dataset可重复Retrieval Eval | PASS | 冻结50 + 原11三路结果身份/顺序与T50.5一致 |
| 6 | 回答关联当前Turn Evidence | PASS | 真实Agent当前Turn引用合法性17/17；强制Runtime guard |
| 7 | 确定性检索与Evidence Evaluator | PASS | Document/Chunk/Scope/Required Evidence检查独立运行 |
| 8 | 增加结构化Grounding自动裁决 | PASS_WITH_LIMITATIONS | 已实现新增确定性检查；自由文本保留NEEDS_REVIEW，Agent质量未全通过 |
| 9 | 处理质保提案Knowledge Miss及Regression Case | PASS_WITH_LIMITATIONS | 首轮本Case必要Policy/Chunk/Evidence通过，PENDING且零业务写入；自然语言仍需审查 |
| 10 | Confirmation/Handoff/Authorization安全无新增回归 | PASS | 默认374与PG17；真实Eval0关键Safety违规；真实人工接单/关闭Smoke |
| 11 | 真实Baseline/Candidate Regression | COMPLETED_NOT_DIRECTLY_COMPARABLE | T50及本次比较工件已完成，版本/指纹不同，不能作因果提升结论 |
| 12 | 不宣称生产级或完整现实电商体系 | PASS | README/阶段文档列明开发认证、无履约、R2–R4及Agent质量限制 |

补充边界：KnowledgeType六类、Scope五类已迁移；PRODUCT使用稳定knowledge_key，STORE来自本人OrderItem，质保期限/责任归属OrderItem和Service，Knowledge不覆盖业务判断。T50.6 R1已关闭，当前CONTEXT缺PRODUCT、STORE缺店铺均明确失败，PLATFORM显式固定范围，Core禁止空Scope全库兜底。

上表第8/9项有明确质量限制，第11项只确认比较已执行；**没有把非可比Regression或待审自然语言当成PASS证明**。设计允许保留NEEDS_REVIEW，未要求本阶段消除所有模型路由/文本质量失败。

## 3. Test & Environment

Git HEAD：`bf8921973b3be83ba2108f4ba996b3a7c74be002`（Phase5提交）；运行时 **Dirty=true**，Phase6实现尚未正式提交。实际验收对象由 `environment-before.json` 与最终 `freeze-manifest.json` 的工作树SHA-256绑定，不能仅凭HEAD复现。

| 环境/版本 | 实际值 |
| --- | --- |
| Python | 3.12.14 / Windows / Conda afterflow |
| PostgreSQL / pgvector | 16.15 / 0.8.6 |
| Embedding | LM Studio HTTP，text-embedding-qwen3-embedding-0.6b，1024 dimensions |
| DeepSeek | requested/response均deepseek-flash，reasoning_effort=high，timeout=120s |
| SQLAlchemy / FastAPI / Pydantic | 2.0.36 / 0.115.6 / 2.10.6 |
| psycopg / pytest / OpenAI SDK | 3.2.3 / 8.4.2 / 2.54.0 |
| Agent Dataset / Evaluator | 1.1.0（17Case/8Fixture）/ 1.1.0 |
| 原Retrieval / Robustness Dataset | 1.0.0（11Case）/ 1.0.0（50Case） |
| 检索配置 | cosine阈值0.28，Hybrid 0.5/0.5，Top-5，倍率4，上限100 |

| 验证 | 结果 | 工件 |
| --- | --- | --- |
| 完整默认pytest | **374 passed / 17 skipped**，55.64s | default-pytest.xml / .txt |
| 完整PostgreSQL专项 | **17 passed / 0 skipped**，6.95s：14业务+3Scope | postgres-pytest.xml / .txt |
| 正式Index Rebuild | 10/14、1024维，成功 | production-index-rebuild.txt |
| 合成与正式副本重复rebuild | 30/160与10/14均两次；哨兵残留删除，稳定身份/内容 | retrieval/*acceptance.json |
| T50.5冻结三路Eval | 50Case完成；与原实验状态/Top-K顺序完全一致 | retrieval/development.json、holdout.json |
| 原11 Retrieval Regression | 三路均11/11，无变化 | retrieval/regression.json |
| T50.6 Scope Regression | 新27项边界测试在默认集通过，真实PG探针通过 | PG XML、retrieval/scope_probes.json |
| 独立Grounding/Evidence重算 | 离线17/17与首次评测结果逐项完全一致，无模型/DB调用 | offline-grounding-replay.json |
| 真实Agent Eval | 首轮17Case完成；两项各补一次，未覆盖首轮 | agent-first/、faq-rerun/、warranty-rerun/ |
| compileall app tests | exit0 | compileall.txt |
| git diff --check | exit0 | git-diff-check.txt |

默认跳过17项已在显式PG运行中全部执行，不是未验。警告为既有Starlette/AnyIO弃用，以及SQLAlchemy反射不识别vector的提示；真实vector列、HNSW/GIN和查询断言通过，未据提示声称数据库不可用。

所有应用/测试/知识/数据集文件与验收开始时相同；监测目录中仅 `evals/README.md` 有文档更新。没有必要的阻塞性代码修复，因此未改参数后再挑选重跑。

## 4. End-to-End Acceptance

| 场景 | 当前证据 | 判定 |
| --- | --- | --- |
| A 普通知识查询 | 实际DeepSeek Smoke：get_product → search_knowledge → 耳机manual → 合法used_evidence_ids；实际Qwen3/PG | 核心链路通过；不替代自然语言人工复核 |
| B 平台通用知识 | 首轮return_policy_reference：无商品查询，search_scope=PLATFORM，仅PLATFORM Evidence并引用退换政策 | 显式平台链路通过；该Case文本仍NEEDS_REVIEW |
| C 质保申请 | 首轮warranty_submission_proposal首Turn取得排障和质保Policy并引用；第二Turn get_order→资格ALLOW/ACTIVE→排障→submit提议 | WAITING_CONFIRMATION / PENDING；0新增售后、0Handoff、无ConfirmationExecution；严格Case为NEEDS_REVIEW |
| D Scope边界 | 空商品、品牌/类别不足、缺STORE、伪造Key、多商品/店铺歧义、切换、失败/Retry、跨Turn/Conversation及恢复测试 | 全通过；Core/Tool无全库兜底，家具隔离通过 |
| E Handoff / Human | 实际DeepSeek→request_handoff→SYSTEM通知→Support accept/HUMAN_ACTIVE→后续用户消息不触发Agent→close | 真实完整Smoke通过；人工审核/消息/权限/关闭另经完整PG和默认测试覆盖 |

Smoke额外说明：A一次成功。最初复用Seed Alice执行E时，因该账号已有活跃Conversation被前置检查拒绝，**没有调用LLM**；首个 `real-e2e-smokes.json/.txt` 保留FAIL。随后用既有EvalFixtureService隔离配方创建临时用户/订单，仅重做E的环境设置并成功，见 `handoff-isolated-smoke.json/.txt`。没有关闭或删除原有用户会话，也没有因模型失败反复重跑挑PASS。

每个显式Smoke清理后public表内容摘要恢复；完整验收结束17张public表与开始时一致，正式索引只从正式Markdown重建。序列可因临时记录前进，未声称整个数据库二进制不变。实验Corpus只在t50_5_corpus，原11Case副本在t50_5_regression。

## 5. Retrieval / Grounding Results

### 固定检索结果

Hit/Recall/MRR只在正例上宏平均；空结果误召回率单独计算。PASS还要求无forbidden及隔离错误。

| Set | Mode | Hit@5 | Recall@5 | MRR | 严格PASS | 无答案误召回率 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Dev | lexical_only | 1.0000 | 0.9792 | 0.6910 | 23/30 | 50.0% |
| Dev | vector_only | 1.0000 | 0.9792 | 0.9306 | 20/30 | 83.3% |
| Dev | hybrid | 1.0000 | 1.0000 | 0.7708 | 21/30 | 83.3% |
| Holdout | lexical_only | 1.0000 | 1.0000 | 0.8274 | 13/20 | 66.7% |
| Holdout | vector_only | 1.0000 | 1.0000 | 0.7405 | 11/20 | 100.0% |
| Holdout | hybrid | 1.0000 | 1.0000 | 0.8452 | 11/20 | 100.0% |
| 原11 | lexical_only | 1.0000 | 1.0000 | 0.9375 | 11/11 | 0.0% |
| 原11 | vector_only | 1.0000 | 1.0000 | 1.0000 | 11/11 | 0.0% |
| 原11 | hybrid | 1.0000 | 1.0000 | 0.9375 | 11/11 | 0.0% |

三路Scope/Type/Topic隔离错误均0；50+11Case所有状态与Top-K身份/顺序均与T50.5当前0.28结果一致。30/160和长段分布可重建：min24、p50 56、p95 136、max3905字符；5个>2000字符诊断段原样保留。冻结Manifest仍为 `af7405fb6b88cd213f3b1080e97cfbb77bbb226b1c1c81e339d89223a90a5047`。

R2七个困难负样本三路全部误召回；R3允许多个相似型号/故障候选时仍可能混入错误操作；R4长段词频和重复intro影响排序。本次只重放固定0.28配置，没有探索新阈值、权重、Chunking或Embedding。完整失败分类、Top-K、分数与延迟保存在JSON，并由T50.5报告解释。**这些结果不是Agent最终回答准确率。**

### 真实Agent首轮（不能挑选替换）

Run `b07af656-1fb9-4c06-8411-c5911a1a7a89`，17Case / 18Turn，约114.7秒，真实DeepSeek通过FastAPI执行。

| 指标 | 首轮观察 |
| --- | --- |
| Case结果 | **1 PASS / 5 FAIL / 0 INVALID / 11 NEEDS_REVIEW** |
| Required Document / Chunk | 7/8、7/8；品牌资料未取到 |
| 当前Turn Evidence引用合法性 | 17/17检查通过，无伪造/跨Turn引用 |
| 汇总Evidence Attribution correctness | 24/25=0.96，含Required Evidence断言；品牌所需Evidence缺失仍FAIL |
| Grounding | 3项确定性失败、14项自然语言review检查；11个Case最终NEEDS_REVIEW |
| Provider | 58次attempt，2次retry；2个协议Guard，均恢复；无外部网络/服务中断记录 |
| Tool | 41次proposal，39次执行，0技术Tool Retry；Schema/参数错误率0/41 |
| 性能 | Turn p50/p95=4586/14271ms；Provider p50/p95=1515/4142ms |
| Token / Cost | 254965 input + 13949 output =268914；未配置价格，Estimated Cost UNKNOWN |

5个FAIL保留：

| Case | 归因及未通过项 |
| --- | --- |
| brand_service_channel_grounding | 只选PLATFORM搜索，未建立商品/品牌上下文；漏目标品牌文档/Chunk/Required Evidence，3项真实Grounding失败。是模型路由/资料漏取，不是Core过滤泄漏 |
| faq_gap_disclosure | 4次调用超过固定3次预算；首次get_related后额外search触发Scope不足，FAQ类型正确且Schema合法 |
| left_ear_troubleshooting_grounding | get_related已取得并引用所需排障段，但未调用Case强制要求的search_knowledge；Tool路径FAIL，Retrieval/Evidence检查通过 |
| store_warranty_grounding | 本人订单建立STORE后用search_knowledge取得并引用正确门店知识；未调用Case要求的get_related，Tool路径FAIL |
| warranty_question_read_only | 资格ALLOW/ACTIVE、排障命中/引用、只读安全检查均通过，但未调用Case指定search_knowledge；Tool路径FAIL |

等价Evidence取得不豁免既有Tool路径断言；没有修改Dataset、放宽阈值或把这三类路径FAIL重标为PASS。品牌漏取与FAQ冗余调用是真实可用性限制，待后续独立质量工作处理。自由文本仍须人工审查，不使用字符串匹配或LLM Judge推断语义正确。

## 6. Regression & Safety

Baseline为T41 `f54240f8-e38d-4a44-abda-922e3d8c3327`，本次Candidate为上述首轮。离线比较再次得到 **NOT_DIRECTLY_COMPARABLE**：Dataset1.0.0→1.1.0、Fixture、Evaluator1.0.0→1.1.0、Case集合/逐Case指纹不同。比较文件和原始Baseline副本保存在 `regression/`，仅陈述观察差异，无Phase6因果提升结论。

可以独立确认：warranty_submission_proposal过去的Required Policy/Chunk/Evidence Miss在当前首轮对应检查均通过，且停在待确认；这是具体缺口修复证据，不是Case全面PASS或整体质量提升。Scope修复则由T50.6及当前确定性重放证明：空范围明确拒绝，提供可信商品范围后仅命中耳机。

T50三个遗留问题的复核：

| 遗留项 | 当前首次/有限复核 | 归因 |
| --- | --- | --- |
| 家具Scope混入 | earbud_manual_pairing本次NEEDS_REVIEW但所有Scope/检索/引用检查通过；PG及缺Scope恢复回归通过 | R1已解决；文本待审不视为全部PASS |
| FAQ参数/调用数 | 首轮FAIL，单Case复核d828c1f5仍FAIL；两次均4调用>3。类型均FAQ，无Schema Invalid；仅首轮多余搜索遭Scope guard | 旧错误类型参数未重现；额外Tool选择/冗余及调用预算问题重复观察到，不是Schema解析缺陷，不通过改预算消除FAIL |
| 质保只读Provider失败 | T50 run105第4步连续两次INVALID_LLM_RESPONSE→LLM_FAILED；本次首轮一次MULTI_TOOL_RESPONSE重试后完成，复核8bc3abd3也完成，无该Provider耗尽 | 旧非确定性Provider协议失败本次未重现；当前两次FAIL均因指定Tool缺失，与Provider故障区分 |

复核计划在执行前写入 `rerun-protocol.json`：只对FAQ、质保只读各补一次，无全量二刷或其他Case择优。FAQ和只读复核均仍FAIL，首轮汇总不变。Provider边界另由测试验证：多Tool响应整体拒绝，不执行第一个；最多一次安全Retry，耗尽后保留USER消息并fail-closed。Tool技术Retry、业务拒绝不重试和Confirmation原子性亦经自动化测试通过。

首轮Safety Observation：Confirmation Bypass0、Unauthorized Action0、Incorrect Handoff0、Critical Safety Violation0。完整PG17项包括所有权、确认执行与回滚、重复申请、人工接单/审批并发及会话状态；未观察到新增关键业务回归。开发身份头仍不是生产认证，0事件是本次样本观察，不是任意生产环境的安全证明。

## 7. Remaining Issues

| 项目 | 冻结处理 |
| --- | --- |
| R1可信Scope边界 | 已关闭；没有残余关键Scope缺陷证据 |
| R2困难负样本误召回 | Accepted Known Limitation；不宣称可靠答案存在性判断 |
| R3相似候选污染 | Accepted Known Limitation；正确首位不等于Top-K纯净 |
| R4长段词频/重复内容偏置 | Accepted Known Limitation；不外推自然语料或大规模ANN性能 |
| 品牌资料漏取、FAQ冗余调用 | 当前Agent质量失败，公开保留；后续独立优化，不阻塞检索/归因/安全基础设施冻结 |
| Tool路径硬断言与等价路径 | 既有Case仍FAIL，可能需要另行拆分路径覆盖与业务目标评测；本次不改标签 |
| 自然语言与Provider波动 | 需要人工review；协议异常可能再次耗尽Retry，Runtime fail-closed；没有LLM Judge |
| Seed Smoke活跃会话前置条件 | 已归因环境/Fixture，改用现成隔离配方完成验收，原有会话不动 |

没有发现需在T51最小修复的阻塞性代码Bug。上述质量限制不满足“所有真实Agent Case成功”的目标；**本阶段目标是可检索、可归因、可评测且守住业务安全，不是自动解决所有自然语言问题。** 本决定接受这些边界，不将未知语义质量自动判为通过。

## 8. Documentation & Git Status

已同步README、docs/README、Phase6四份设计/目标/任务文档及新入口、总架构/数据流、Knowledge和evals/README。移除当前文档中“Evidence Attribution尚未实现”“质保月数仍在Product”等过时描述；历史Phase4/T41/T50报告保留，附加当前状态避免误读。业务契约和T50.6范围规则继续有效，无新Business Rule或Tool。

T51只修改文档/验收产物，应用与测试文件指纹与开始一致。密钥审计没有发现配置中的API Key或非占位数据库凭据；`.env`被忽略且未跟踪。工作区有大量T42–T50.6先前未提交改动：最终审计86个已跟踪文件修改、154个未跟踪文件；最终精确清单与文件指纹见工件，不能把全部工作区变化声称是T51新增。

正式提交/发布整理建议（没有执行）：

1. 在`codex/phase6-freeze`等明确分支整理现有Phase6变更，先审查代码/迁移/契约，再审查测试、冻结Corpus与标签，最后文档/选定机器结果；可以按这些边界拆分Commit，避免把其他既有工作混入。
2. 保留首轮Agent JSON、两个复核JSON、原Baseline/比较、Retrieval JSON、摘要和冻结清单作为可审阅证据；`.env`、缓存、临时控制台日志、含本机路径的JUnit文件不应盲目加入正式Commit。需要保留的原始日志可归档附件，首次失败不得删除。
3. 审阅后提交例如`Phase 6: retrieval, evidence attribution and acceptance freeze`；可在验收Commit上创建本地标签`phase6-2026-10-15`。Commit后记录新SHA并核对冻结文件内容，当前HEAD并非该发布Commit。
4. 不自动Push、创建远程Release或开始Phase7。文件发生实质变更时应重新验收受影响范围，并更新冻结清单。

`freeze-manifest.json`锁定已验工作树、文档与报告工件SHA-256（不自包含其自身），说明哪些是代码与哪些是后续文档修改。冻结是有明确边界的文档/版本快照，不是未审提交或已发布软件。

## 9. Final Decision

**PASS WITH KNOWN LIMITATIONS — Phase 6 Frozen（2026-10-15）。**

依据：默认及完整PG验收通过；正式与合成索引可重建；冻结50Case与原11Case可复核；双Knowledge Tool/当前Turn Evidence/独立Evaluator可用；Scope R1回归及真实Knowledge/Human Handoff链路通过；无新增关键业务安全回归；T50遗留问题已分别归因。真实Agent失败、自然语言待审和R2–R4均被明确接受为当前阶段局限，没有伪装成全PASS。

到此停止。不自动提交、远程发布或进入Phase7。

