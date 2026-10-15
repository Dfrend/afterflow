# T50.5 — Knowledge Corpus Expansion & Retrieval Robustness

日期：2026-10-15（Asia/Shanghai）。状态：本任务实验和报告完成；未进入 T51。

已完成独立合成语料、冻结标签、真实 Qwen3 全量索引、三路检索比较、原始 11 Case 回归和隔离验收。没有修改正式 Knowledge、Retrieval Core、生产阈值、融合权重、Chunking 或 Agent 行为。本次没有复现“已提供正确 Scope 但 Core 忽略过滤”的缺陷。

主要发现：命中正确答案不等于结果纯净。Holdout 的三路 Hit@5 / Recall@5 都为 1.0，严格 PASS 却仅为 13/20、11/20、11/20。七个困难负样本在三路中全部误召回，向量阈值无法判定一个相关段落是否真正包含答案。不能以旧 11 Case 全通过来推断这些边界已解决。

## 1. 语料、版本与冻结协议

- Corpus：`evals/t50_5/knowledge/`，版本 1.0.0，30 Markdown / 160 Chunks，全部使用合成标识、虚构品牌、型号和服务约定。正式目录本次实际为 **10 Documents / 14 Chunks**，与 T50 留存报告一致；任务描述中的 9/12 并非当前工作区值，未为对齐数字删改正式资料。
- 五篇说明书：Aero100、Aero100 Pro、Aero110、Mist20、Mist20 Plus，各 11 Chunks；其他资料包含五份故障排查、三份参数卡、六份平台/品类资料、三份品牌服务、三份门店服务、三份 FAQ 和两份家具干扰说明。
- Metadata 继续使用 T42 严格字段，文档身份为 `syn_*`；H2 使用显式 `{#id}`，H3 留在父 H2 Chunk。未新增 metadata 字段或改 Chunking 算法。
- Dataset：1.0.0，50 Cases，Development 30（24 正例 / 6 空结果），Holdout 20（14 正例 / 6 空结果）；Top-K 全部为 5。新增实验 JSON 使用 `allowed_scopes` / `expected_empty`，专用加载器映射到既有 `scope_context` / `expect_empty`，原 11 Case 文件不变。
- 12 个空结果由 7 个领域困难负样本、4 个完全无关查询、1 个不存在的 Scope 组成。d19、d23、h10 各要求两个正确 Chunk。Required 是本 Case 的指定目标集合，不宣称穷尽全库所有等价表述；严格 PASS 要求所有指定目标都被召回。
- Codex 以 LLM 编写文案，通过 `author_corpus.py` 共享结构生成静态 Markdown；未抓取真实品牌政策、未调用外部 Chat API。长诊断章节含重复记录模板，具有受控相似性，并非真实商品语料的随机样本。

Scope 文档分布：PLATFORM 3、CATEGORY 3、BRAND 3、STORE 3、PRODUCT 18。覆盖六种 KnowledgeType。每份文档有一个合成声明 intro，实验保留这些重复声明带来的检索干扰。

### Ground Truth 校验

`ground_truth_review.json` 保存每题分类、分组、required 源段快照，以及负样本逐项缺失事实理由。源文语义核对与机械校验分开：先逐条阅读查询与相应型号/段落，再检查稳定身份、required/forbidden 不重叠、所有 required 均满足 Scope/Type/Topic、每个快照仍匹配源文、所有空结果均有全库缺失理由。缺失事实包括价格、固件发布说明、真实热线、零件号、企业证书导入、赔付金额和拆卸扭矩；相邻的供电/服务内容不能替代这些事实。

这是 **Codex 二次源文审查，没有人工签字或独立专家标注**。匹配快照只能防止标签漂移，不能证明语义正确；没有把检索输出当作标签来源。相似型号禁止片段用于测试错误操作混入 Top-5，并不意味着那些已允许的 Scope 发生越界。

两组没有重复 case_id 或完全相同 query；商品和任务类型可跨组共享，因此 Holdout 检验固定语料上的未见查询，不是未见品牌、未见文档或严格语义家族隔离的泛化实验。


冻结 manifest SHA-256：`af7405fb6b88cd213f3b1080e97cfbb77bbb226b1c1c81e339d89223a90a5047`。Corpus、Development、Holdout、Review 的文件哈希均在首次检索前封存；运行时先验证封印，新增文件或任何内容变化均拒绝执行。结果未用于修改标签。

## 2. Chunk 分布与长文档

长度单位是 Chunk 正文的 Python Unicode 字符数，**不是 Token 数**。标题、front matter 不计入长度。

| min | p50 | p90 | p95 | max | mean |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 24 | 56 | 129 | 136 | 3905 | 189.6 |

| 字符区间 | Chunk 数 |
| --- | ---: |
| 1_100 | 112 |
| 101_500 | 43 |
| 501_2000 | 0 |
| over_2000 | 5 |

超长记录阈值为 >2000 字符，仅用于观测：

| Evidence ID | 字符数 |
| --- | ---: |
| `syn_aero100_manual:diagnostic` | 3853 |
| `syn_aero100p_manual:diagnostic` | 3905 |
| `syn_aero110_manual:diagnostic` | 3853 |
| `syn_mist20_manual:diagnostic` | 3840 |
| `syn_mist20p_manual:diagnostic` | 3905 |

五篇长文档各约五千字符，由长诊断段与较短说明段混合构成。整体仍偏短段落（112/160 不超过100字符），缺少501–2000字符的中段；结果不能外推为自然长文档分布或任意模型上下文上限测试。所有长段真实 Embedding 成功，未在客户端切断、压缩或替换为 Fake 向量；没有独立 Tokenizer 或服务端截断审计。

## 3. 环境与索引隔离

真实环境：LM Studio HTTP `text-embedding-qwen3-embedding-0.6b`，1024 dimensions；PostgreSQL 16.15、pgvector 0.8.6；Python 3.12.14。模型来自本机已安装文件，服务启动后运行全部 Embedding。应用凭据仅用于连接，产物不包含连接密码。

`RetrievalLabService → Repository → PostgreSQL` 运行独立保留 schema `t50_5_corpus`；原 11 Case 使用 `t50_5_regression`，从正式 Markdown 读取并重新 Embedding，绝不替换 public 索引。只创建 Knowledge 索引表，不初始化业务表或 Seed；ORM 的 SELECT/DELETE/INSERT 均通过 `schema_translate_map` 限定 schema，拒绝 public、任意名称和 SQL 注入形式。pgvector 必须已经安装。

两个 schema 均完成两次真实全量 rebuild。第一次后注入一个过期哨兵 Chunk，第二次确认删除；Corpus 为30/160，回归为10/14，身份/正文/元数据稳定，重复或残留均为0。已确认 `vector(1024)`、主键、metadata index、FTS GIN、embedding HNSW 索引存在。这里未强制执行 HNSW 查询计划；小表可能顺序扫描，本实验不是 ANN 吞吐基准。

`isolation.json` 记录运行前后17张 public 表的行数和全行排序摘要（包含正式 Knowledge 索引与向量），全部一致；正式10份 Markdown 文件 SHA-256 全部一致。全量默认测试结束后再次读取 public 摘要，仍一致。隔离 schema 保留用于复核，重复执行只替换其各自索引表，不污染正式知识或业务数据。

## 4. 三路指标（当前阈值0.28）

三路使用相同语料、Query、Scope、Type/Topic、Top-5、候选倍率4与候选上限100。Lexical-only关闭向量调用，Vector-only关闭 lexical；Hybrid固定0.5/0.5。Hit@5、Recall@5、MRR仅在正例上宏平均；无答案误召回率=预期空结果 Case 中返回至少一个 Chunk 的比例。严格 PASS 同时要求全部 required 命中、无 forbidden、过滤正确、无重复和不超 K。

| Dataset | Mode | Hit@5 | Recall@5 | MRR | PASS | 无答案误召回 | 延迟 mean / p50 / p95 ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Development | lexical_only | 1.0000 | 0.9792 | 0.6910 | 23/30 | 50.0% | 7.7 / 4.2 / 20.5 |
| Development | vector_only | 1.0000 | 0.9792 | 0.9306 | 20/30 | 83.3% | 75.8 / 75.5 / 90.2 |
| Development | hybrid | 1.0000 | 1.0000 | 0.7708 | 21/30 | 83.3% | 103.4 / 93.2 / 120.0 |
| Holdout | lexical_only | 1.0000 | 1.0000 | 0.8274 | 13/20 | 66.7% | 8.1 / 4.7 / 13.7 |
| Holdout | vector_only | 1.0000 | 1.0000 | 0.7405 | 11/20 | 100.0% | 68.8 / 64.3 / 87.5 |
| Holdout | hybrid | 1.0000 | 1.0000 | 0.8452 | 11/20 | 100.0% | 79.6 / 76.6 / 101.7 |
| 原11 Case | lexical_only | 1.0000 | 1.0000 | 0.9375 | 11/11 | 0.0% | 4.1 / 4.3 / 5.4 |
| 原11 Case | vector_only | 1.0000 | 1.0000 | 1.0000 | 11/11 | 0.0% | 64.7 / 60.3 / 84.5 |
| 原11 Case | hybrid | 1.0000 | 1.0000 | 0.9375 | 11/11 | 0.0% | 68.3 / 64.1 / 89.5 |

以上三组全部模式 Scope/KnowledgeType/Topic 隔离错误均为 **0**。同样，Development 的0.25、0.45诊断没有观察到过滤错误。指标的正例分母分别为24、14、8；空结果分母分别为6、6、3。原11 Case 与 T50 指标一致，无意外退化。

延迟为现有 RetrievalService 的单次 wall time，包含 Query Embedding、数据库查询与融合，不含索引构建或 Agent。模型在运行前加载，模式按 lexical/vector/hybrid 顺序串行执行，无查询向量缓存。单次小样本有热缓存、主机负载与执行顺序偏差，不进行因果速度结论或生产容量外推。可观察到 lexical更便宜；Hybrid未在两个分组上都胜过Vector或Lexical的MRR，也不能声称普遍质量收益。

### 长文档定位

| Case | 目标 | Lexical rank | Vector rank | Hybrid rank |
| --- | --- | ---: | ---: | ---: |
| d09 | Aero100 视频不同步诊断 | 1 | 2 | 1 |
| d10 | Mist20 自动雾量验证 | 1 | 1 | 1 |
| h06 | Aero110 风噪诊断 | 1 | 3 | 1 |
| h07 | Mist20 Plus 桌面共振诊断 | 1 | 5 | 1 |

这四个超长段定位 Case 全部通过；h07 Vector恰好位于K边界，不能据此认为长段细节检索稳定。短章节 d11/d12 同样可命中，但五篇说明书仍共享写作模板。

## 5. 无答案与阈值诊断

| 子集 | 数量 | Lexical误召回 | Vector误召回 | Hybrid误召回 |
| --- | ---: | ---: | ---: | ---: |
| Development 困难负样本 | 3 | 3/3 | 3/3 | 3/3 |
| Development 完全无关 | 2 | 0/2 | 2/2 | 2/2 |
| Development 不存在Scope | 1 | 0/1 | 0/1 | 0/1 |
| Holdout 困难负样本 | 4 | 4/4 | 4/4 | 4/4 |
| Holdout 完全无关 | 2 | 0/2 | 2/2 | 2/2 |

困难负样本并非明确可答内容。d25问电池更换价格，最高向量结果为不含价格的FAQ配件段（0.7608）；h19问充电线圈拆卸扭矩，返回供电功率段（0.6640），单位与事实均不相同。型号与领域相似度很高，不能充当答案存在性信号。若部分源文明确“不提供价格/零件号”，本评测仍按价格/零件号问题缺乏答案要求空检索；这比“检索缺失声明后让Agent说明未知”的应用路径更严格，本任务没有执行后者的Agent评测。

完全无关查询也能击穿旧阈值：d28天体物理最高0.3359，h18数学证明最高约0.347，h20深海同位素最高约0.330。小基线中最高无关分数0.2669无法代表扩大语料后的分布。

### 预声明的Development探测

任务提及0.25，而当前实现/T50已是0.28。本次在检索前固定仅比较0.25、0.28及单个0.45探测点，保留当前配置，不按个别Case反复搜索参数；融合权重未探索。

| Threshold | Mode | Recall@5 | MRR | PASS | 空结果误召回 |
| ---: | --- | ---: | ---: | ---: | ---: |
| 0.25 | lexical_only | 0.9792 | 0.6910 | 23/30 | 50.0% |
| 0.25 | vector_only | 0.9792 | 0.9306 | 20/30 | 83.3% |
| 0.25 | hybrid | 1.0000 | 0.7708 | 21/30 | 83.3% |
| 0.28 | lexical_only | 0.9792 | 0.6910 | 23/30 | 50.0% |
| 0.28 | vector_only | 0.9792 | 0.9306 | 20/30 | 83.3% |
| 0.28 | hybrid | 1.0000 | 0.7708 | 21/30 | 83.3% |
| 0.45 | lexical_only | 0.9792 | 0.6910 | 23/30 | 50.0% |
| 0.45 | vector_only | 0.9792 | 0.9306 | 22/30 | 50.0% |
| 0.45 | hybrid | 1.0000 | 0.7708 | 23/30 | 50.0% |

0.25与0.28在新增Development上的返回身份/顺序相同。0.45减少了Vector/Hybrid两个完全无关Case的误召回，但三个困难负样本仍全失败；Lexical候选不受Vector阈值约束，Hybrid仍能从lexical单路引入Chunk。Development已召回目标的最低向量相似度约0.5856，低于价格负样本的0.7608，单阈值不能同时分开这些样本。

**未采纳参数变更**：0.45只是Development诊断，没有在Holdout上追加运行或宣称已验证其泛化收益。Holdout仅执行冻结的0.28当前配置；上述所有正式比较均为该配置，没有“调完参数再挑Holdout”的过程。不存在需要宣称已完成的生产修改前后收益。

## 6. 全部新增失败归因

下表涵盖当前配置三种模式的失败并集。L/V/H分别为Lexical/Vector/Hybrid，✓为严格PASS；不是只列Hybrid失败。逐题原始Top-5、三路分数、过滤器和失败原因保留在JSON。

| Case | L / V / H | 归因 |
| --- | --- | --- |
| d05 | FAIL / FAIL / FAIL | 单侧无声目标被命中，麦克风故障片段仍混入；L中充电片段与目标同分，按身份排序占首位。 |
| d07 | FAIL / FAIL / FAIL | 有风无雾目标被命中，但联网排查片段混入，不是Scope越界。 |
| d19 | FAIL / FAIL / ✓ | L与V仅召回两个指定答案中的参数卡，漏manual:spec；Hybrid两者均命中。V被高相似的合成声明intro挤占；L被长诊断段词频压过。 |
| d20 | ✓ / FAIL / FAIL | 多商品Scope允许时，V/H同时返回基础版与Pro配对；L未返回禁止配对段但首两位仍为长诊断干扰。 |
| d24 | FAIL / FAIL / FAIL | Mist20与Plus不同配网流程同时进入Top-5，三路均受相似型号干扰。 |
| d25 | FAIL / FAIL / FAIL | 电池更换价格缺失；型号、配件和电量词导致强相关误召回。 |
| d26 | FAIL / FAIL / FAIL | 固件3.7.2发布说明不存在；联网与型号段不含目标版本答案。 |
| d27 | FAIL / FAIL / FAIL | 没有真实周日热线；品牌模拟服务码与声明段不是电话号码。 |
| d28 | ✓ / FAIL / FAIL | 完全无关天体物理查询；弱向量相似度超过0.28，L为空。 |
| d30 | ✓ / FAIL / FAIL | 完全无关化石测年查询；弱向量相似度超过0.28，L为空。 |
| h03 | FAIL / FAIL / FAIL | 收音小与单侧播放无声是不同故障；目标正确但禁止的silent片段也返回。 |
| h05 | FAIL / FAIL / FAIL | Wi-Fi找不到机器与无水雾不同；目标正确，禁止的nomist片段同时返回。 |
| h14 | FAIL / FAIL / FAIL | 三款耳机Scope同时允许，其他型号5V 1A供电与本型号5V 0.8A混入。V/H目标第一仍严格失败，L目标第四。 |
| h15 | FAIL / FAIL / FAIL | 无电池零件订货号；型号、参数与电池安全资料不能回答零件编号。 |
| h16 | FAIL / FAIL / FAIL | 无WPA3企业证书导入流程；2.4GHz频段和普通配网不等于企业认证。 |
| h17 | FAIL / FAIL / FAIL | 无维修超时赔付公式；门店寄修资料不能作为金额承诺。 |
| h18 | ✓ / FAIL / FAIL | 完全无关数学证明；类别intro和录音记录产生弱向量误召回。 |
| h19 | FAIL / FAIL / FAIL | 无无线充电线圈拆卸扭矩；供电功率、清洁与泛化诊断造成相关误召回。 |
| h20 | ✓ / FAIL / FAIL | 完全无关深海同位素；品牌说明的弱向量相似度过阈值。 |

### 排序原因与实现边界

PostgreSQL lexical采用OR词项与未按长度归一的 `ts_rank_cd`，长诊断段重复出现型号、配对和记录术语会积累分数。d20中两个diagnostic的lexical分数均8.8，而正确pair为0.5；Hybrid对当前候选最大lexical归一后，错误/宽泛诊断段得分约0.89，正确pair约0.45。融合扩大召回但继承词频偏置，不是代码忽略型号Scope。

Vector优先语义相关性，对型号后缀、相似故障和“存在答案”没有确定性保证。重复合成intro也能排在可答段之前。d19显示L/V各漏一个目标而Hybrid补足；h07显示长段在向量中降到第5。没有证据证明改一个全局权重就可同时解决这些现象；本任务未新增Reranker、Query Rewrite、模型或Agent Tool。

严格forbidden规则会把“正确答案第一，但错误背景也在候选中”标失败；这衡量候选污染，不等同于Agent最终作答错误。没有额外运行大规模Agent评测，不能把候选污染率直接解释为错误回复率。

## 7. T50 家具混入定位

留存 run 100 的 `earbud_manual_pairing` 顺序为：step1 `search_knowledge(USER_GUIDE)` 返回耳机+家具；step2 `list_user_orders`；step3 `get_related_knowledge(product_id=2, USER_GUIDE)`仅返回耳机。最初搜索发生在业务商品上下文建立前。

当前 `AgentRuntime` 每轮用不带Scope的 `ToolContext` 初始化（`app/agent/runtime.py:137`）；成功业务Tool才补充可信Scope。`SearchKnowledgeTool`不接收LLM提供的Scope键，它把 `context.trusted_knowledge_scopes`原样传给Core。Repository对空列表不增加WHERE，对非空列表按 `(scope AND scope_key)` 的OR配对过滤。

在隔离的正式源副本上，以用户配对问题进行受控重放：

| 输入可信Scope | Core结果 | Tool结果 |
| --- | --- | --- |
| 空列表 | 耳机manual（HYBRID）+家具manual（LEXICAL） | 与Core身份/顺序完全一致 |
| PLATFORM afterflow、CATEGORY electronics、BRAND xiaomi、PRODUCT seed_wireless_earbuds | 只有耳机manual | 与Core身份/顺序完全一致 |
| PRODUCT furniture（故意配错Scope与key） | 空 | 空 |

结论：可稳定复现的是 **上游未建立Scope时允许全库搜索**，不是Core对已提供Scope的过滤泄漏，也不是Tool篡改参数。历史Trace没有记录原查询文本或trusted_scope输入；其确切输入不能从Trace直接读取，定位依据是历史调用顺序、当前初始化/传参代码及受控重放三者组合。重放不是原LLM搜索参数的精确复现，也没有新跑DeepSeek。

保留 `historical_scope_trace.json` 的最小轨迹、源文件SHA，以及 `scope_probes.json` 的重放和观测。Agent先查业务上下文、默认搜索边界或跨轮Scope策略属于后续独立任务，本次未修改。

## 8. 验证、产物与复现

离线校验（不连接数据库或LLM）：

```powershell
python -m app.evals.t50_5
python -m pytest tests/test_t50_5_retrieval_lab.py tests/test_knowledge_service.py tests/test_knowledge_index.py tests/test_knowledge_retrieval.py tests/test_retrieval_eval.py tests/test_read_only_tools.py -q
```

真实验收（须配置现有本地HTTP Qwen3/1024d及可连接PostgreSQL/pgvector）：

```powershell
python -m app.evals.t50_5 --real --output-dir docs/reports/t50_5_results_replay
```

使用新输出目录可保留本次原始结果。无需调用正式 `rebuild_knowledge_index`，不要运行Seed。Runner使用两处保留schema重建，原来的正式索引保持不变。生成器只用于有意创建新版本，不应在已有Holdout结果后重建标签或解除封印。

- 相关自动化测试：**77 passed**，3.02s。
- 全量默认测试：**347 passed / 14 skipped**，57.87s；一条既有Starlette/AnyIO弃用警告。
- 新增12项离线测试覆盖冻结文件漂移、额外文档、标签/源段漂移、required与过滤条件矛盾、无答案审核缺失、schema拒绝、整库重复重建与过期身份清理。
- 14项既有PostgreSQL业务验收仍按默认开关跳过；本任务所需的真实PostgreSQL索引与检索验收在显式Runner中独立完成，未为执行旧验收去初始化或改写public。
- Git工作区原本已含Phase6未提交实现与文档；本报告对应当前工作树，非一个干净的HEAD。`run.json`保留Git commit、dirty状态以及检索/索引/解析/评测代码SHA，不能仅凭commit复现未提交实现。

可审阅机器产物在 [`t50_5_results/`](t50_5_results/)：

| 文件 | 内容 |
| --- | --- |
| `inventory.json` | Corpus规模、文档长度、Chunk身份、长度分布与超长段 |
| `development_0.25.json` / `development_0.28.json` / `development_0.45.json` | 三路Development汇总与逐Case Top-K/分数/耗时/失败分类 |
| `holdout_0.28.json` | 冻结Holdout三路结果 |
| `regression_0.28.json` | 原11 Case三路回归 |
| `corpus_acceptance.json` / `regression_acceptance.json` | 两次真实rebuild、身份/残留断言、索引与向量列 |
| `isolation.json` / `public_before.json` | public行数/摘要、正式Markdown哈希及隔离比较 |
| `scope_probes.json` / `historical_scope_trace.json` | 家具问题边界复现与历史最小证据 |
| `run.json` / `validation.json` | 版本、配置、代码指纹、运行时间、测试与验收 |

## 9. 未解决项与T51建议

| ID | 状态/范围 | 处理结论 |
| --- | --- | --- |
| R1 | 上游Agent Scope，未解决 | 搜索前无可信上下文可混入家具；单独标为T51最终Scope结论的阻塞项，需独立修复或明确接受其全库搜索边界。本任务不修Agent。 |
| R2 | Retrieval无答案局限，未解决 | 困难负样本三路全误召回；0.45仅Development诊断，不能把提高阈值当成答案存在性判断。阻塞“可靠无答案识别”能力声明。 |
| R3 | 相似型号/故障候选污染，未解决 | 正确片段第一仍可能带错误操作；多Scope允许时不属于过滤Bug。阻塞“Top-K无错误干扰”能力声明。 |
| R4 | 长段词频偏置/重复intro，已分析 | 未改算法；长段定位可命中但排序与语料模板耦合，需更自然分布样本进一步验证。 |
| Core过滤Bug | 未复现 | 已提供Scope/Type/Topic的所有测试无越界，无本次生产Bug修复。 |

**建议暂缓T51的最终通过判定**，先登记并处置或明确接受R1的上游边界，在最终验收中如实保留R2/R3限制。可以使用本报告作为T51补充证据，但不能据正例Hit@5=1.0或旧11 Case全通过宣称检索鲁棒性全面通过；本建议不依赖指定Hit/MRR门槛。T50.5自身已完成约定的隔离实验与归因，本次到此停止，不实施T51或扩展范围外能力。

