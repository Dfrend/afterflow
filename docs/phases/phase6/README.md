# Phase 6 文档入口与冻结状态

状态：**Frozen — PASS WITH KNOWN LIMITATIONS，2026-10-15**。

冻结依据：[T51最终验收](../../reports/phase6-final-acceptance-2026-10-15.md)。T42–T50.6实现与T51验收完成；默认pytest374通过/17跳过，完整PostgreSQL专项17通过，正式10/14与合成30/160索引重建、冻结50Case/原11Case及真实DeepSeek17Case均已执行。

这不是Agent全Case通过：首轮1PASS/5FAIL/0INVALID/11NEEDS_REVIEW。代码安全及核心链路通过，剩余模型路由、调用冗余和自然语言复核边界保留。Baseline/Candidate仍为NOT_DIRECTLY_COMPARABLE，无因果提升结论。

- [目标与Exit Criteria](phase6-grounded-agent-quality.md)
- [Retrieval设计与冻结实现](knowledge-retrieval-design.md)
- [Grounding评测设计与实现](grounding-evaluation-design.md)
- [任务完成状态](phase6-implementation-tasks.md)
- [T50比较报告](../../reports/phase6-baseline-candidate-regression-2026-09-29.md)
- [T50.5鲁棒性报告](../../reports/t50_5_retrieval_robustness.md)
- [T50.6 Scope修复](../../reports/t50_6_agent_scope_boundary.md)

R1 Scope边界已关闭；R2无答案误召回、R3相似候选污染、R4长段词频偏置继续保留。没有新增Reranker、Query Rewrite、LLM Judge、Memory、Multi-Agent、生产认证或履约能力。

T52将已验内容整理为正式本地Git版本，定位入口为Annotated Tag `phase6-2026-10-15`，收尾记录见 [T52报告](../../reports/t52_phase6_git_release.md)。没有远程发布。T51原始dirty工作树清单为 `acceptance-worktree-manifest.json`；`freeze-manifest.json`记录正式Git文件内容。局部 `.gitattributes` 保留冻结Corpus与机器证据的原始字节，其余文本遵循既有Git换行规则。修改应用代码、数据集、语料或配置后必须重新验收并更新清单。后续阶段尚未启动。


离线验证冻结文件内容的Python代码（从仓库根目录执行，不访问数据库或模型）：

```python
import hashlib, json, subprocess
from pathlib import Path
manifest = json.loads(Path('docs/reports/phase6-final-acceptance-2026-10-15/freeze-manifest.json').read_text(encoding='utf-8'))
ref = 'phase6-2026-10-15'
for name, expected in manifest['files'].items():
    content = subprocess.check_output(['git', 'show', f'{ref}:{name}'])
    assert hashlib.sha256(content).hexdigest() == expected, name
print('Frozen files verified:', len(manifest['files']))
```

重放输出使用新目录，保留已冻结原始结果。例如 `python docs/reports/phase6-final-acceptance-2026-10-15/replay_retrieval.py eval-results/t51-retrieval-replay`。不要直接覆盖原验收目录后仍声称旧Manifest有效。
