# 智能电商售后系统

Afterflow 是一套 Python 3.12 + React/TypeScript 的轻量售后系统，包含确定性售后业务、智能客服和最小人工客服 Web 工作台。

## 已实现能力

- FastAPI + SQLAlchemy 2.x + Pydantic Settings；PostgreSQL 16。
- 订单、订单项和商品查询；商品含品牌、型号、类别及基础质保月数。
- 普通售后 `REFUND`、`EXCHANGE`、`RETURN_REFUND` 可通过 `POST /after-sales` 自助创建；基础质保资格判断与受控的 `WARRANTY_SERVICE` 创建由 Service 提供；售后列表和详情包含人工处理方式 `warranty_resolution`。
- Markdown/YAML 知识文档查询；统一业务异常响应。
- Conversation、Message、HandoffTicket、ConfirmationRequest 和 SupportAgent 开发身份持久化；`/support/handoffs` 提供待处理队列、工单详情、接单、HUMAN 消息、质保批准/拒绝、MANUAL_REVIEW 资格批准/终止拒绝及关闭。`HANDOFF_PENDING`、`HUMAN_ACTIVE` 时用户消息只入同一 Conversation，不触发 Agent。客服通过 `X-Support-Agent-Id` 与 `X-User-Id` 分离；两者都只是开发/测试身份，不是生产认证。
- `LLMClient` 抽象、ContextBuilder、单 Tool Call Agent Loop、ToolRegistry、七个只读业务 Tool、`create_self_service_case` 与 `submit_warranty_service` 两个需确认的 WRITE Tool、DeepSeek Chat Completions Provider。默认测试使用 Fake LLM，不消耗外部 API。
- Phase 5 Agent Quality Engineering 已完成并冻结：具备 AgentRun / AgentStep / Provider / Tool / Guard Trace、Confirmation / Handoff 关联、版本化 Eval Dataset / Fixture、显式 Real-model Eval Runner、核心 Evaluator、JSON / Markdown 指标报告及 Baseline / Candidate Regression。真实模型 Eval 需要显式运行，不属于默认 pytest。
- `/health` 执行数据库 `SELECT 1` 检查连接。
- React + TypeScript + Vite 前端已实现用户端订单与售后页面、智能客服、Confirmation、Agent → Human Handoff，以及客服工作台、HUMAN 对话、MANUAL_REVIEW 和 Warranty Review。

当前身份仅使用开发/测试用 `X-User-Id` 与 `X-Support-Agent-Id`，不是生产身份认证。售后资格判断目前由 Service 提供，不单独暴露 HTTP 检查接口。
用户不能通过普通售后 API 提交质保请求。Agent 经独立 Confirmation API 调用 `submit_warranty_service`：`ALLOW` 创建 `WARRANTY_SERVICE / PENDING / warranty_resolution=null` 并转人工，`MANUAL_REVIEW` 只转人工，`DENY` 不写入。接单客服可将待审质保单批准为 `PROCESSING / REPAIR` 或 `PROCESSING / REPLACEMENT`，也可拒绝为 `REJECTED / null`。

Agent 可通过 `request_handoff` CONTROL Tool 将明确要求人工、知识不足或无法可靠处理的请求转交人工；Handoff 后 Agent 停止回复。MANUAL_REVIEW 人工通过会创建待审质保申请；不通过会留存说明并关闭 Handoff/Conversation。关闭只结束人工会话，不表示退款、维修或换新已经履约。未实现能力包括真实售后履约、生产认证、完整客服平台、其他 WRITE/CONTROL Tool、RAG/向量数据库、SSE/WebSocket。

Phase 4 Web 前端已完成并冻结。开发身份发现仅在 `APP_ENV=development` 时启用；`X-User-Id` 与 `X-Support-Agent-Id` 仍是开发/测试身份，不是生产认证。

## 当前项目阶段

| 阶段 | 范围 | 状态 |
| --- | --- | --- |
| Phase 1 | 基础确定性售后业务 | 完成 |
| Phase 2 | Conversation + Agent Runtime | 完成 |
| Phase 3 | Handoff + Human Review | 完成 |
| Phase 4 | Web Interaction | 完成并冻结 |
| Phase 5 | Agent Quality Engineering | 完成并冻结 |

Phase 5 收口结论：Agent Quality Engineering 基础设施已完成；Phase 1–4 业务回归通过；当前 Agent 自然语言质量仍有已知问题，需要后续持续优化。T41 完整验收记录的真实 DeepSeek Eval 结果为 `0 PASS / 1 FAIL / 0 INVALID / 13 NEEDS_REVIEW`；`NEEDS_REVIEW` 不代表 PASS，Runner 完成也不代表所有 Case 通过。详见 [T41 Phase 5 验收报告](docs/reports/t41-phase5-acceptance-2026-09-27.md)。系统未据此宣称达到生产级。

当前能力组成确定性售后业务、Agent、Confirmation、Human Handoff、人工审核、Web User / Support UI 与 Agent 质量工程基础设施。PROCESSING 表示已进入处理流程或已决定维修/换新方案，不代表履约完成。

已知质量边界包括质保申请提案的 Knowledge 使用缺口、DeepSeek multi-tool 行为波动（Runtime fail-closed）、Knowledge Front Matter 数值 `product_id` 与 Seed 的耦合、Eval Fixture 对活跃 Conversation 的隔离要求、部分自然语言 Grounding 需人工复核，以及未配置价格时 Estimated Cost 为 unknown。完整细节见 T41 报告。

未实现范围包括生产认证、SSE/WebSocket/Token Streaming、真实退款/维修/换新履约、RAG/Vector DB、Multi-Agent，以及客服团队、自动派单和 SLA。这些是当前边界说明，不构成下一阶段的实施顺序。

## 本地启动（PowerShell）

要求：Conda、Python 3.12、Docker Desktop 和 Docker Compose。在仓库根目录执行：

```powershell
conda create -n afterflow python=3.12 -y
conda activate afterflow
python -m pip install --upgrade pip
python -m pip install -e ".[test]"
Copy-Item .env.example .env
```

编辑 `.env`，为 `POSTGRES_PASSWORD` 设置本地开发密码；不要提交 `.env` 或真实凭据。然后启动数据库：

若要通过 Conversation 消息 API 获得 Agent 回复，还需在 `.env` 配置 `DEEPSEEK_API_KEY`。未配置或调用失败时，已提交的 USER 消息仍会保留，API 返回 `AGENT_TURN_FAILED`。

```powershell
docker compose up -d
docker compose ps
```

确认 PostgreSQL 容器为 `healthy`，再创建/升级核心表并装载可重复执行的 Seed 数据：

```powershell
python -m app.db.init_db
python -m app.scripts.seed
```

启动 FastAPI：

```powershell
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

健康检查：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
```

数据库正常时响应 `{"status":"ok","database":"ok"}`；数据库不可用时返回 503。应用和 Compose 使用 `.env` 中同一组 `POSTGRES_*` 配置；也可用 `DATABASE_URL` 覆盖应用连接地址。Compose 将 PostgreSQL 数据保存于 `afterflow_postgres_data` Volume。

若 `afterflow` 环境已存在，后续只需 `conda activate afterflow`。本项目尚未使用 Alembic，数据库初始化入口为 `python -m app.db.init_db`。

## 启动 Web 前端

在另一个终端执行：

```powershell
Set-Location frontend
npm install
npm run dev
```

Vite 默认将 `/api` 请求代理到 `http://127.0.0.1:8000`；可通过 frontend/.env.example 中的 `VITE_API_BASE_URL` 配置后端地址。

## 测试

运行默认完整 pytest 集（PostgreSQL 专项验收默认跳过）：

```powershell
conda activate afterflow
python -m pytest
```

运行针对当前配置 PostgreSQL 和 Seed 数据的验收测试前，先启动数据库、执行上面的初始化与 Seed 命令：

```powershell
$env:AFTERFLOW_RUN_POSTGRES_ACCEPTANCE = "1"
python -m pytest tests/test_postgres_acceptance.py
Remove-Item Env:AFTERFLOW_RUN_POSTGRES_ACCEPTANCE
```

该专项测试使用外层事务回滚其测试记录，不替代默认 pytest 集。

## DeepSeek 开发 Smoke Test

在 `.env` 设置 `DEEPSEEK_API_KEY`，按上文初始化并装载 PostgreSQL Seed。查明 Seed User Alice 和 Bob 在当前库中的用户 ID 后，显式运行：

```powershell
python -m app.scripts.agent_smoke_test --scenario all --alice-user-id 2 --bob-user-id 3 --support-agent-id 1
```

示例 ID 仅适用于对应 Seed 数据库；按实际主键替换。可用 `--scenario A` 至 `--scenario F` 单独运行；F 覆盖真实模型主动转人工、客服接单以及后续用户消息不触发 Agent。脚本打印 LLM 步数、Tool 调用及结果概要，并关闭 Smoke 会话。此入口不属于默认 pytest，显式运行会调用真实模型；已关闭会话记录保留在数据库中。

DeepSeek 偶尔仍会一次返回多个 Tool Call，即使请求设置了 `parallel_tool_calls=false`。Provider 会拒绝整个响应，Runtime 最多安全重试一次；不会执行其中第一个调用。排障文档未覆盖具体故障时，回答应说明资料范围并补问，不能凭模型生成的步骤替代知识文档。

显式运行质保申请与转人工闭环 Smoke Test（使用 Seed 耳机商品、临时用户与订单；结束时仅清理本轮数据）：

```powershell
python -m app.scripts.warranty_smoke_test
```

脚本先提问质保与排障，再明确请求正式申请，检查确认前没有业务写入；确认后核对质保单、HandoffTicket、会话状态与 SYSTEM 通知。此入口不属于默认 pytest。

70 次只读场景的重复验收、指标和 grounding 风险见 [T7.5 DeepSeek 稳定性报告](docs/reports/t7-5-deepseek-stability-2026-09-24.md)。

Phase 3 端到端、PostgreSQL 16 与真实模型 Smoke 验收见 [T21 Phase 3 验收报告](docs/reports/t21-phase3-acceptance-2026-09-26.md)。

## 主要目录

```text
app/                 FastAPI、模型、Repository、Schema、Service 和脚本
frontend/            React、TypeScript、Vite 用户端与客服端 Web UI
knowledge/           YAML Front Matter + Markdown 知识文档
tests/               单元、API、集成及验收测试
docs/                按架构、产品、交互、Phase 和报告分类的项目文档
docker-compose.yml   PostgreSQL 16 服务
.env.example         本地环境变量模板
```

## 文档入口

- [文档导航](docs/README.md)
- [系统架构](docs/architecture/architecture.md)
- [Phase 5 Agent Quality](docs/phases/phase5/phase5-agent-quality.md)
- [Agent Observability Design](docs/phases/phase5/agent-observability-design.md)
- [Agent Evaluation Design](docs/phases/phase5/agent-evaluation-design.md)
- [Phase 5 Implementation Tasks](docs/phases/phase5/phase5-implementation-tasks.md)
- [T41 Phase 5 Acceptance](docs/reports/t41-phase5-acceptance-2026-09-27.md)
- [前端架构](docs/architecture/frontend-architecture.md)
- [交互设计](docs/interaction/interaction-design.md)
- [Phase 4 总结](docs/reports/phase4-summary-2026-09-27.md)
- [T32 Phase 4 验收](docs/reports/t32-phase4-acceptance-2026-09-27.md)
- [核心数据模型](docs/architecture/data-model.md)
- [确定性业务规则](docs/product/BUSINESS_RULES.md)
- [Service 契约](docs/product/SERVICE_CONTRACTS.md)
- [知识文档体系](docs/product/KNOWLEDGE.md)
- [Codex 项目约定](AGENTS.md)
- [早期需求规划（非实现清单）](docs/product/requirements.md)

订单和售后 API 使用开发身份请求头，例如 `-Headers @{"X-User-Id"="1"}`。开发文档不应被视作生产环境的安全配置说明。
