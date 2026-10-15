# T52 — Phase 6 Git Release Closeout

日期：2026-10-15。结论：**Phase 6 正式 Git 收尾完成；Frozen — PASS WITH KNOWN LIMITATIONS 保持有效。** 本次仅整理版本、证据与文档，未开发功能，未运行远程发布。

## 1. 正式版本

- 分支：`codex/phase6-freeze`；原 `main` 及 Phase 1–5 历史未改写。
- 主提交：`b989616f3ac7912505cffbf09b530cd1eaf35b72`，`feat: complete Phase 6 grounded agent quality`。
- 主提交父版本：`bf8921973b3be83ba2108f4ba996b3a7c74be002`（Phase 5）。
- 最后一个正常提交仅新增本报告：`docs: record Phase 6 Git release closeout`。本地 Annotated Tag `phase6-2026-10-15` 指向该最终提交。
- 最终完整 SHA 以 `git rev-parse 'phase6-2026-10-15^{commit}'` 定位，并在交付回执中给出。本报告不能包含其所属提交自身的 SHA，故记录主提交实际 SHA、最终稳定 Tag 和解析方法，不循环创建填写自身 SHA 的提交。
- 未使用 amend、rebase、reset、force 或 Push；未创建远程 Tag / GitHub Release，未启动 Phase 7。

## 2. 提交与排除范围

主提交包含 233 个变更文件：Knowledge metadata / stable identity、Chunk / FTS / pgvector / Embedding / Retrieval、Tool / Runtime / Evidence、数据迁移与配置、单元及 PG Acceptance、Eval、正式 Knowledge、冻结合成 Corpus / Ground Truth、设计与架构契约、README 及 T42–T51 报告。按清单显式暂存，没有 `git add .`。

关键证据保留：

- T50 比较报告，以及从原本忽略的 `eval-results/` 按原始 SHA 复制的首次 Candidate、Retrieval 和比较结果，见 [`t50_results/artifact-map.json`](t50_results/artifact-map.json)。Baseline 原件已由 T51 的 `regression/baseline-phase5.json` 保留。
- T50.5 三个 Development 阈值诊断、冻结 Holdout、原 11 Case 回归、Top-K / 分数 / 延迟、隔离和重复 rebuild 证据，全部保留。
- T50.6 Scope 修复、PG 探针及真实 Smoke 结构化结果保留。
- T51 首轮 Agent、两个有限复核、Grounding 重算、三路 Retrieval、首个 Handoff 前置条件失败及后续隔离 Smoke 均保留，没有择优替换。

18 个控制台 TXT / JUnit XML 保留在原本机目录并通过精确 `.gitignore` 规则排除；没有删除。相对保留路径、原始 SHA 及复现入口见 [`release-packaging.json`](phase6-final-acceptance-2026-10-15/release-packaging.json)。这些原始日志**不在仓库中**，新 clone 无法凭仓库恢复其原字节；仓库中的 JSON 摘要、首轮/复核、索引和检索证据支持质量结论。

本地 `eval-results/` 历史运行、T52 审计补丁/控制台输出、修改前文档副本及验证用 Git archive 均保持忽略。T52 本地审计位置为 `eval-results/t52-release/`。真实模型重新执行可能产生不同结果；原始首次结果可审查，不承诺模型输出逐字节重现。

## 3. 敏感信息、体积与暂存审查

- 审查 `git status`、完整 tracked diff、文件来源与分类；未发现来源不明或无关变更。
- 421 个正式 Git blob 扫描：没有真实配置 API Key、私钥、意外二进制或超过 1 MiB 的单文件。最大 blob 为 `t50_5_results/development_0.25.json`，390218 bytes，保留原因是阈值诊断的完整逐 Case 证据。
- 另核对本机实际凭据：没有意外泄露；`.env` 未跟踪且被忽略。既有 `.env.example` / Compose 的公开开发占位值不是私有数据库凭据。
- 新增提交范围没有本机绝对路径、JUnit、临时控制台日志或缓存；未删除/覆盖来源不明的用户文件。
- 执行并审阅 `git diff --cached --stat`、`git diff --cached --check` 和 `git status`。
- 主提交的 cached check 返回 **2**，有 **34 个既有格式提示**：30 份冻结语料末尾空行、1 份已验源码末尾空行、3 处历史/验收文档空行或 Markdown 行尾双空格。没有修改这些已验字节；这不是 check 全通过，也不构成功能或数据漂移。详细位置列于 `release-packaging.json`。局部 `cr-at-eol` 仅识别原有 CRLF，其他空白检查仍开启。

## 4. T51 快照一致性与可复现性

T52 开始时，原 T51 清单的 **351 / 351 文件原始 SHA 完全相同**，无 missing / changed。原清单逐字节保存为 [`acceptance-worktree-manifest.json`](phase6-final-acceptance-2026-10-15/acceptance-worktree-manifest.json)，SHA-256 为 `8f266d5904acad245353de88cf2d2bf30b3cefb80fb78624c9602b88242c15cb`；原 file-map SHA 为 `e389f1448ec778dc0cf63ab25b6077f4bedbd9de8e87c15997b8143caf594450`。

正式 [`freeze-manifest.json`](phase6-final-acceptance-2026-10-15/freeze-manifest.json) schema 2 覆盖 **420 个 Git 文件内容**，file-map SHA 为 `9c8f917304af0813b2410e145dbfac1d0c4d55f2ab39d65877625a4d6d0a1965`。哈希以 Git blob 为准；验证方法见 [Phase 6 入口](../phases/phase6/README.md)。清单排除自身及随后新增的本报告，二者仍由 Git commit/tree 覆盖。最终报告提交仅增加本文，不改变清单中的任何文件。

249 个应用、测试、Knowledge、Eval 与配置文件的工作树字节仍与 T51 一致；暂存 blob 中 100 个完全相同、149 个仅遵循既有 CRLF→LF 转换，没有实质差异。新增局部 `.gitattributes` 保留冻结 Corpus 和机器证据的原字节；冻结 bundle 共 36 文件，在 Git 中逐字节相同，含原始 manifest、50 Case 和 Ground Truth。其 manifest SHA 始终为 `af7405fb6b88cd213f3b1080e97cfbb77bbb226b1c1c81e339d89223a90a5047`。

T52 只修改必要版本文档、Git ignore/attribute 及产物清单，增加未经改写的历史证据副本；未改 Agent、Prompt、Embedding、Retrieval、Evidence、Eval、Threshold、Ranking、Chunking 或冻结数据。T51/T50 原结果中的 Phase 5 HEAD 和 dirty 状态描述历史执行，未伪造为新提交上的重跑。

另外从主提交导出独立 Git archive：420 个文件与 blob 清单一致（允许 Git 的正常 checkout 换行转换）；冻结 bundle 在 archive 中校验成功，仍为 **30 Documents / 160 Chunks / 50 Cases（30 Development / 20 Holdout）**。干净 archive 初次导入因缺少必填 `POSTGRES_PASSWORD` 配置停止；提供临时非秘密占位环境值后离线校验通过，未访问 DB / 模型，也未复制真实 `.env`。

## 5. 验证与质量结论

复用 T51 验收：完整默认 **374 passed / 17 skipped**，完整 PG **17 passed / 0 skipped**；真实 Qwen3/pgvector rebuild、冻结 50 Case 三路检索、原 11 Case 三路回归、真实 DeepSeek 首轮及有限复核已执行，本次未重复计费运行。

T52 快速检查：

- Scope / 冻结 Corpus / Retrieval Eval 测试：**46 passed，3.60s**。
- `compileall`（app、tests、T51 验收脚本）：exit 0。
- 冻结 bundle 原目录及正式提交 archive 校验通过；正式 Git 文件哈希校验通过。
- 主提交后的工作区 clean；最终报告提交及本地 Tag 后再次核对 status / log / show、Tag target、清单与文档状态。最终报告提交本身的 cached check 应为 0；主提交 34 条既有格式提示按上文保留。

质量结论不变：首轮真实 Agent **1 PASS / 5 FAIL / 0 INVALID / 11 NEEDS_REVIEW**；两个限定复核仍 FAIL；Baseline / Candidate **NOT_DIRECTLY_COMPARABLE**。R1 Scope 已修复，R2 无答案误召回、R3 相似候选污染、R4 长段词频偏置及已记录 Agent 路由/调用问题继续保留。没有将 Retrieval Hit@K 解释为最终回答准确率。

## 6. 工作区与收尾决定

开始：`main`，86 个 tracked 修改、154 个 untracked 文件，索引为空；全部对应既有 Phase 6 交付及验收。之后精确忽略 18 份本地日志，保留必要原始/失败证据，正式主提交后 clean。本报告通过最后一次正常文档提交纳入版本；没有未解释残留，已知本地 `.env`、历史运行、日志和缓存均保持忽略。

**T52 完成。Phase 6 保持 Frozen — PASS WITH KNOWN LIMITATIONS。** 正式版本以本地 Annotated Tag `phase6-2026-10-15` 定位；后续如需发布，应另行审阅并明确授权 Push / Tag Push / Release。本任务到此停止。
