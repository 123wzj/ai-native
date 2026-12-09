# 星屿 · AI Native 互动游戏平台

星屿支持邮箱登录、素材上传、游戏创作、预览、发布和游玩。LangGraph 将创作拆为玩法策划、游戏生成、运行校验和版本保存，已发布游戏按版本从对象存储加载。

## 启动

使用带 Docker Compose 的 Docker 环境。在项目根目录运行 `docker compose up --build -d --wait`，然后访问 `http://localhost:8080`。首次构建会下载 Python、Node 和 Debian 浏览器依赖，并构建 MinIO 镜像。可以从 `.env.example` 创建 `.env` 来修改端口和本地演示配置。构建源可用 `BUILD_PYPI_INDEX`、`BUILD_DEBIAN_MIRROR`、`BUILD_GOPROXY` 配置。

启动会初始化数据库和私有 Bucket，发布两款样例，再通过创作任务生成并发布第三款。创建自己的游戏时，先注册账号，填写创意并按需上传一张 PNG 或 JPEG 图片。生成成功后即可预览或发布。

默认的 `LLM_MODE=fixture` 用确定性的策划和生成结果运行项目工作流。使用支持图文的 OpenAI 兼容模型服务时，把 `LLM_MODE` 改为 `live` 并配置 `LLM_BASE_URL`、`LLM_MODEL` 和 `LLM_API_KEY`。`LLM_BASE_URL` 指向包含版本前缀的 API 基础路径。已有本地样例时执行 `docker compose up -d api worker` 更新应用配置。

## 架构

| 组件 | 职责 |
| --- | --- |
| React、TypeScript、Vite | 登录、发现、创作和游玩页面。 |
| FastAPI、SQLAlchemy、Alembic | 会话、任务、预览授权、发布和元信息迁移。 |
| LangGraph Worker、SQLite | 多 Agent 工作流、校验后修复、持久化检查点与恢复。 |
| MySQL、MinIO | 业务记录、任务租约、素材与不可变游戏版本。 |
| Playwright | 启动与交互校验、端到端页面测试和固定版本故障回放。 |

## 开发与验证

创建或激活 Python 3.12 环境，在 `backend/` 安装 `python -m pip install -e '.[dev]'`，运行 `python -m playwright install chromium` 安装测试浏览器。环境已有 Chrome 时也可以将 `ARCADE_BROWSER_EXECUTABLE` 指向其可执行文件。

| 目录 | 命令 |
| --- | --- |
| `backend/` | `python -m pytest -q` |
| `backend/` | `python -m ruff check src tests migrations` |
| `web/` | `npm ci`，然后运行 `npm run build` |
| `web/` | `npm run test:e2e`，使用临时 SQLite 和 Moto S3 测试环境。通过 `ARCADE_BASE_URL` 可改用已启动的 Compose 环境。 |

浏览器测试使用当前 PATH 的 Python，也可以用 `ARCADE_PYTHON` 指定安装了后端开发依赖的解释器。任务验收与实测状态见以下文档。

- [MVP 规格](./docs/spec.md) · [执行计划](./docs/plan.md) · [实施任务](./docs/tasks.md)
- [架构文档](./ARCHITECTURE.md) · [接口与游戏包](./docs/contracts/mvp.md) · [数据模型](./docs/data-model.md)
- [快速验收](./docs/quickstart.md) · [实测记录](./docs/validation.md) · [开发规范](./AGENTS.md)

## 维护者和新样例

登录注册页提供玩家、创作者和平台维护者。维护者需由运维从 `backend/` 按指定邮箱签发一次性邀请。

```powershell
python -m ai_native.ops invite maintainer@example.com
```

在 Compose 环境也可运行 `docker compose exec api python -m ai_native.ops invite maintainer@example.com`。访问 `/ops` 可查看任务和模型记录、检查对象、修订目录、隔离游戏及重试失败任务。样例《极夜防线》《沉星回收队》《磁轨机关局》初始启动时自动准备。旧环境升级先执行数据库迁移，进行目录刷新时可运行 `python -m ai_native.ops archive-legacy --snapshot <新快照文件>`，该命令归档非本轮样例账号持有的游戏。旧版本和对象继续保存在私有库中。

真实模型配置使用 HTTPS。安全创作覆盖横版、塔防、俯视采集和推箱解谜，生成结果由可信运行时解释。
