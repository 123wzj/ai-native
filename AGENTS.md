# AI Native 互动游戏平台开发规范

## 范围与资料

本文件适用于当前仓库。开展工作前按改动范围查阅题面、架构和已有功能规格。题面定义必做项与提交要求，架构文档记录技术选型与系统边界，`specs/<feature>/` 记录功能规格、计划、任务与验收场景。发现冲突时，核对当前用户要求并同步受影响的文档。 [任务题面](./任务.md) · [项目架构](./ARCHITECTURE.md)

优先交付邮箱注册、登录、退出、Home、Create 和 Play。Create 接受文字创意和至少一种可引用的素材，MVP 选用 PNG/JPEG。多 Agent 生成提供可读的步骤与任务状态，产物能预览、发布，并由 Play 从对象存储动态加载。提前准备至少三款可玩游戏，其中至少一款通过 Create 生成并发布。Google 和 GitHub OAuth 的账号模型、回调和绑定流程需要有设计，实际接入、搜索、点赞、Remix 等列为扩展。 [功能范围](./任务.md#mvp-版本内容范围)

## Spec Kit 工作流

1. 用 `$speckit-specify` 写 `spec.md`。按用户旅程拆需求，标明必做、扩展、失败场景和可观察的验收结果。用 `$speckit-clarify` 处理影响范围、数据归属或产物契约的问题。
2. 用 `$speckit-plan` 写 `plan.md`。记录模块职责、接口、状态机、存储、失败恢复、安全和测试策略。规格和计划评审后，用 `$speckit-tasks` 生成按依赖排序的 `tasks.md`，每个任务关联需求与验证方法。
3. 编码前用 `$speckit-analyze` 核对 `spec.md`、`plan.md`、`tasks.md` 的一致性。接口、权限、产物协议等改动按需用 `$speckit-checklist` 生成专项清单。
4. 用 `$speckit-implement` 按任务实现并验证。每完成一项，记录实际运行的命令和结果，再更新任务状态。需求发生变化时同步规格、计划和对应测试。
5. 实现后用 `$speckit-converge` 对照代码找遗漏，追加剩余任务。最终按验收场景执行测试并保存日志、截图或回放证据。

新功能、跨模块变更和对外契约变更走完整流程。小范围修复或文档更正复用相关规格和测试，增加与改动相称的验证。项目级 Spec Kit 配置位于 `.specify/`，技能位于 `.agents/skills/`。 [仓库内置工作流](./.specify/workflows/speckit/workflow.yml)

## 目录与代码约定

以下为代码初始化时的目录约定。

| 路径 | 职责 |
| --- | --- |
| `backend/src/ai_native/` | FastAPI 和独立 Worker 共用 Python 包。`api/` 负责 HTTP、鉴权和请求响应契约，`services/` 负责生成任务、预览和发布等业务用例。 |
| `backend/src/ai_native/db/`、`backend/src/ai_native/storage/` | 分别维护数据库会话、查询和持久化，以及 S3 兼容存储适配接口。 |
| `backend/src/ai_native/agent/`、`backend/src/ai_native/runtime/` | 分别维护 LangGraph 状态、节点、路由和检查点，以及游戏包协议、运行页和回放所需契约。 |
| `backend/migrations/`、`backend/tests/` | Alembic 迁移和 pytest。测试按功能命名 `test_<area>.py`，用例名描述可观察行为。 |
| `web/` | React、TypeScript、Vite。Auth、Home、Create、Play 按功能组织，集中维护 API 客户端，Playwright 测试放在 `web/tests/e2e/`。 |
| `specs/`、`docs/`、`compose.yaml` | 保存功能规格、设计说明和验收记录，以及可复现的根目录 Compose 配置。 |

Python 采用 3.12、四空格缩进和 `snake_case`，类及 Pydantic 模型用 `PascalCase`。公共边界写类型注解，使用 Ruff 检查。TypeScript 使用两空格缩进，组件用 `PascalCase`，函数和变量用 `camelCase`。复用现有类型和适配器，在 API、模型输出、存储和浏览器消息等边界校验外部输入。

## 架构与安全约束

- **接口与依赖**在 API 应用工厂和 Worker 启动入口组装。路由承担身份、输入验证和状态码映射，业务服务承担事务和流程。账号密码使用哈希存储，HttpOnly Cookie 标识服务端会话，退出时吊销会话。数据库、模型和存储客户端通过配置和依赖注入提供，测试可以替换。
- **业务状态**以 MySQL 为准。Job 状态为 `pending`、`running`、`succeeded`、`failed`。Worker 使用条件更新、租约与心跳领取和回收任务。创建任务及时返回 `job_id`，API 请求与后台生成分别执行。数据库结构变更走 Alembic。
- **多 Agent 编排**使用 LangGraph 的策划、生成、校验和上传节点。策划与生成分别调用模型，程序化校验结果驱动分支，首版最多自动修复一次。`thread_id` 使用 `job_id`，SQLite 检查点放入 Worker 持久卷，只保存结构化状态及产物引用。恢复时保持对象写入、步骤记录和业务状态更新的幂等性。
- **对象存储与发布**使用私有 Bucket 和 S3 适配器。MySQL 记录已校验版本的对象键和哈希，文件写入固定版本前缀。产物上传成功并提交元信息后才允许预览或发布。草稿预览与发布检查当前用户的归属，已发布版本保持不可变。公开 Home 和 Play 只读取已发布版本，Play 根据元信息从 MinIO 加载游戏包。
- **生成与上传安全**将提示词、用户素材和模型产物视为不可信输入，权限和工具调用由后端代码决定。校验上传大小、真实媒体类型和解码结果。校验 manifest、资源引用、包大小和入口，限制对象键到目标前缀。生成代码只在受限浏览器运行时执行。
- **运行隔离与回放**通过 sandbox iframe 和 CSP 限制脚本权限及资源请求，平台登录 Cookie 限定在 `/api`。运行事件校验 `postMessage` 来源窗口、游玩会话和消息结构。按版本、产物哈希、随机种子、逻辑帧和输入序列做 Playwright 回放。分别记录 LangGraph 节点恢复和浏览器故障回放的验收结果。
- **配置与日志**用环境变量注入数据库、MinIO、模型和会话配置。`.env.example` 仅放变量名和占位值。实际凭据保存在本地或部署环境，提交和演示证据应去除密码、令牌、签名 URL 和原始敏感输入。日志用 `request_id`、`job_id`、`game_version_id` 串联阶段与错误摘要。

## 开发命令

本地 Python 环境使用 `conda activate ai-native`。以下命令是项目初始化和脚本配置完成后的入口。面试演示以仓库 Compose 的一键启动结果为准。 [基础设施与连接方式](./ARCHITECTURE.md#7-开发部署与验收)

| 工作目录 | 命令 | 用途 |
| --- | --- | --- |
| `backend/` | `python -m pip install -e ".[dev]"` | 安装后端及开发依赖。 |
| `backend/` | `alembic upgrade head` | 在配置好的开发或测试数据库上迁移。 |
| `backend/` | `uvicorn ai_native.main:app --reload` 与 `python -m ai_native.worker` | 分别启动本地 API 与 Worker。 |
| `backend/` | `python -m pytest -q` 与 `python -m ruff check src tests` | 跑后端测试与静态检查。 |
| `web/` | `npm ci`、`npm run dev`、`npm run build` | 按锁文件安装前端依赖，启动开发或做生产构建。 |
| `web/` | `npx playwright test` | 跑浏览器端到端测试和回放用例。 |
| 仓库根目录 | `docker compose up --build` | 启动 Web、API、Worker、MySQL 和 MinIO，并使用持久卷保存数据库、对象及检查点。 |

## 测试与提交

- 后端用单测验证模型输出、包协议、路由分支和幂等逻辑，用集成测试验证鉴权、状态迁移、对象存储、发布与版本元信息。涉及数据库结构的变更验证空库升级与现有迁移链兼容性。
- 发布验收覆盖 `注册登录 → 上传素材 → 生成进度 → 预览 → 发布 → Home → Play`，结合任务步骤、数据库记录与 MinIO 对象键证明链路。补验无权访问草稿、生成和校验失败、Play 加载失败、Worker 中断后恢复，以及一个有固定输入序列的游戏故障回放。
- 模型服务因成本或权限使用局部 Mock 时，记录边界、实际接入方式和真实路径测试结果。保持任务编排、对象上传、元信息落库、发布和 Play 加载链路真实可演示。
- 按改动范围执行测试、构建和验收，记录未执行项及原因。交付准备 GitHub 源码链接、README 一键启动说明、`.env.example`、三款示例游戏、五分钟以内的演示、完成度说明与 AI 协作记录。演示覆盖核心页面、数据库及前后端日志。AI 协作记录列出所用工具、关键提示词、AI 贡献比例、评审与测试方式、典型人工修正。 [候选人提交模板](./任务.md#候选人提交模板)
- 保留至少三次有实际内容的提交。建议用 Conventional Commits，例如 `feat: add generation job status`。提交或 PR 描述包含行为变化、配置或迁移影响，以及实际验证结果。UI 和 API 改动可附截图或示例请求。
