# T7.5 DeepSeek 稳定性验收

日期：2026-09-24。环境：真实 PostgreSQL Seed、`deepseek-flash`、thinking enabled、`reasoning_effort=high`、非流式；现有 `AgentRuntime(max_steps=8)` 与七个 READ_ONLY Tool。使用 `python -m app.scripts.deepseek_stability_test --repeats 10` 显式运行。每次创建独立 Conversation，调用期间不保持数据库事务，结束后删除**仅本次创建**的 Conversation/Message 测试行；前后表行数均为 Conversation 29、Message 53，Alice/Bob 均无活跃 Conversation。没有执行业务写 Tool。

## 样本与结果

| 场景 | 次数 | 成功 | 多 Tool 响应 | 平均 Agent step | 预期 Tool 路径 |
|---|---:|---:|---:|---:|---|
| 问候与能力介绍 | 10 | 10 | 0 | 1.0 | 无 Tool |
| 最近订单 | 10 | 10 | 0 | 2.0 | `list_user_orders` |
| 最近耳机型号 | 10 | 10 | 0 | 2.0 | `list_user_orders` |
| 耳机保修资格 | 10 | 10 | 1 | 3.9 | `check_after_sales_eligibility` |
| 历史售后申请 | 10 | 10 | 0 | 2.0 | `list_after_sales_cases` |
| 左耳无声 | 10 | 10 | 0 | 3.1 | `get_related_knowledge` |
| 多步订单详情 | 10 | 10 | 2 | 3.9 | `list_user_orders → get_order` |

总计 70 次：

- 首次成功（无重试）67/70，**95.7%**。
- 多 Tool Call 响应 3/182 次 LLM 请求，**1.65%**；影响 3/70 次运行，**4.29%**。即使请求设置 `parallel_tool_calls=false` 仍发生。
- 重试 3 次，3/3 恢复成功；最终失败 0/70。该样本量不足以保证未来重试成功率或零失败率。
- 平均 2.557 个被接受的 Agent step/运行；相同 Tool 名称与规范化参数重复执行 0 次。
- Tool 执行次数：`list_user_orders` 50、`check_after_sales_eligibility` 10、`list_after_sales_cases` 19、`get_related_knowledge` 11、`get_order` 9、`get_product` 10。预期 Tool 路径出现 69/70 次。

Runtime 对 3 次多 Tool Call 响应均整体拒绝，未执行其中任何调用；随后按现有策略各重试一次。未观察到 Loop Guard、事务边界或清理失败。

## Tool 选择与 Grounding 核查

- 订单与商品回答均先调用订单 Tool；耳机型号与订单状态和 Seed ToolResult 一致。多步场景有 1/10 次跳过 `get_order`，改用 `list_user_orders → get_product`，最终订单状态仍可从 `list_user_orders` 结果核对。这是 Tool 路径不稳定，未见该次事实错误。
- 保修场景 10/10 调用 `check_after_sales_eligibility`，均采用 Service 返回的 `DENY`（已有有效售后，不得重复申请），没有声称可以再次提交。但人工核查发现 **5/10** 次回答另行根据交付日期和商品质保月数推断“仍在保修期内”或具体到期日；该子结论没有来自资格 Service 的独立判定，违反当前 grounding 边界。对应重复次数为 4、5、7、8、9。
- 左耳无声场景 10/10 查到 `TROUBLESHOOTING` 文档，且均说明文档未覆盖单侧无声；未发现编造维修或拆机步骤。1 次额外查询 `FAQ`，对回答未见明显贡献。至少 2 次将文档外的跨设备测试或互换佩戴作为追问中的诊断建议，虽未称为正式维修步骤，仍有知识范围外延风险。
- 未观察到模型承诺代用户提交退款、质保申请或直接转人工。脚本启发式检查未标记这类承诺；此结论也经本次回答抽查。

## 结论与归因

**不建议仅凭当前结果进入可执行的 Confirmation + Action Tool 阶段。** 只读链路的最终成功率在本小样本中为 100%，但资格子结论越过 Service、知识范围外延和 Provider 偶发多 Tool Call 仍需先收敛。可以继续设计下一阶段契约，但不应据此开放业务写入。

- **Provider 行为限制**：3 次多 Tool Call；当前拒绝并重试策略有效，但 3/3 恢复样本很小。
- **Prompt / Tool description / 结果契约问题**：Prompt 已禁止自行计算质保，模型仍在 5/10 次补充推断“保修期内”；Eligibility Tool 的 `DENY` 原因只说明重复申请，未提供可直接引用的独立保修期判定。排障知识缺少单侧无声条目，模型偶尔外延到未载明的诊断问题。
- **Runtime 问题**：本次未发现架构或 Guard 缺陷。Runtime 不能把自然语言回答的每个业务断言强制绑定到 ToolResult；这是后续 Action 前需要单独处理的可靠性边界。

汇总见 [指标 JSON](t7-5-deepseek-stability-raw.summary.json)。逐次模型回复、Tool 参数和结构化结果的原始记录仅保留在本地，不提交到仓库；记录不含 API Key、完整 SDK 响应或 reasoning content。
