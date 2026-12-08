# AI Native 互动游戏平台

这是一个 AI Agent 后端工程师面试项目。创作者提交文字创意和图片，平台通过多 Agent 工作流生成可玩的网页游戏。创作者可以预览并发布，玩家可以在首页发现游戏，并从对象存储动态加载已发布版本。

**当前进度**  已完成题面梳理、系统架构、开发规范和项目级 Spec Kit 配置。前端、后端、Worker 和可一键启动的 Demo 待实现。

## MVP 验收范围

- 邮箱注册、登录和退出，刷新后保留有效会话。Create 需要登录才能访问。
- Create 支持文字创意和 PNG/JPEG 素材。用户可以查看任务状态与步骤摘要，并预览、发布生成的游戏。
- Home 展示已发布游戏。至少准备三款可玩的示例游戏，其中至少一款通过 Create 生成并发布。
- Play 根据数据库中的版本元信息从 MinIO 加载游戏包，提供加载中、失败和返回首页等状态。
- 使用 Docker Compose 一键启动完整演示环境。OAuth 实际接入、任务历史、Remix 和内容审核列为后续扩展。

## 技术架构

| 层 | 技术与职责 |
| --- | --- |
| Web | React、TypeScript、Vite，提供 Auth、Home、Create 和 Play。 |
| API | Python 3.12、FastAPI、SQLAlchemy、Alembic，负责会话、上传、任务和发布。 |
| Worker | LangGraph 编排策划、生成、校验和上传。使用持久化 SQLite 检查点支持任务恢复。 |
| 业务数据库与对象存储 | MySQL 8.4 保存用户、任务和版本元信息。MinIO 保存素材及不可变游戏版本。 |
| 运行与验收 | sandbox iframe 与 CSP 限制生成代码的运行。Playwright 负责浏览器冒烟测试与游戏故障回放。 |

LangGraph 从检查点恢复生成流程。游戏运行时的故障由浏览器采集，Playwright 使用同一游戏版本、随机种子与输入序列重放。 [架构、接口与数据流](./ARCHITECTURE.md)

## 开发与启动

仓库采用 `backend/` 与 `web/` 的应用目录布局，这两个目录会随代码初始化加入。本地可以用已有的 `ai-native` Conda 环境，或首次执行以下命令创建环境。

```bash
conda create -n ai-native python=3.12 pip -y
conda activate ai-native
```

交付版会提供根目录 `compose.yaml` 和 `.env.example`。配置完成后，在仓库根目录通过以下命令启动 Web、API、Worker、MySQL 与 MinIO。开发环境的数据库连接方式见架构文档。 [部署与验收](./ARCHITECTURE.md#7-开发部署与验收)

```bash
docker compose up --build
```

## 规范与验证

用 Spec Kit 完成需求规格、技术计划、任务拆解、编码和验收。项目级技能和模板随仓库维护，功能实施时在 `specs/` 记录规格与任务。

端到端验收覆盖注册登录、上传素材、生成、预览、发布和游玩，并核对任务步骤、数据库记录及对象存储读取日志。另外验证一次 Worker 中断恢复和一次可复现的浏览器游戏故障。

| 文档 | 内容 |
| --- | --- |
| [任务.md](./任务.md) | 面试题面、MVP 范围和提交清单。 |
| [ARCHITECTURE.md](./ARCHITECTURE.md) | 技术选型、系统边界、接口和部署设计。 |
| [AGENTS.md](./AGENTS.md) | Spec Kit 流程、代码约定、安全约束和测试要求。 |
