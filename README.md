# 智能电商售后系统

Python 3.12 后端，当前提供订单/商品查询、确定性售后资格判断与申请创建、售后记录查询、Conversation Core、Markdown 知识检索及 PostgreSQL 健康检查。当前不依赖 Agent Runtime、LLM、RAG 或外部 AI 服务。

## 已实现能力

- FastAPI + SQLAlchemy 2.x + Pydantic Settings；PostgreSQL 16。
- 订单、订单项和商品查询；商品含品牌、型号、类别及基础质保月数。
- 普通售后 `REFUND`、`EXCHANGE`、`RETURN_REFUND` 可通过 `POST /after-sales` 自助创建；基础质保资格判断与受控的 `WARRANTY_SERVICE` 创建由 Service 提供；售后列表和详情包含人工处理方式 `warranty_resolution`。
- Markdown/YAML 知识文档查询；统一业务异常响应。
- Conversation、Message、HandoffTicket 持久化；ConversationService 管理会话、消息与权限，HandoffService 管理转人工状态。`/conversations` REST API 可创建/查询/关闭会话并保存 USER 消息；当前无 Agent 自动回复、人工客服 HTTP API 或流式连接。
- `/health` 执行数据库 `SELECT 1` 检查连接。

当前认证仅使用开发/测试用 `X-User-Id`，不是生产身份认证。售后资格判断目前由 Service 提供，不单独暴露 HTTP 检查接口。
用户不能通过普通售后 API 提交质保请求。`WARRANTY_SERVICE` 仅表示正式提交质保服务请求，创建时为 `PENDING` 且 `warranty_resolution=null`；人工最终维修或换新分别记为 `REPAIR`、`REPLACEMENT`。当前尚无人工审核或处理方式修改流程，未来 Agent / 人工辅助流程可调用受控 Service 入口。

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

## 主要目录

```text
app/                 FastAPI、模型、Repository、Schema、Service 和脚本
knowledge/           YAML Front Matter + Markdown 知识文档
tests/               单元、API、集成及验收测试
docs/                架构、数据模型、业务规则、Service 契约、知识体系
docker-compose.yml   PostgreSQL 16 服务
.env.example         本地环境变量模板
```

## 文档入口

- [系统架构](docs/architecture.md)
- [核心数据模型](docs/data-model.md)
- [确定性业务规则](docs/BUSINESS_RULES.md)
- [Service 契约](docs/SERVICE_CONTRACTS.md)
- [知识文档体系](docs/KNOWLEDGE.md)
- [Codex 项目约定](AGENTS.md)
- [早期需求规划（非实现清单）](docs/requirements.md)

订单和售后 API 使用开发身份请求头，例如 `-Headers @{"X-User-Id"="1"}`。开发文档不应被视作生产环境的安全配置说明。
