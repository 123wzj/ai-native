# MVP 快速验收指南

本指南记录计划中的命令、预期结果和取证方式。执行时以仓库实现和实际结果为准。 [实施顺序](./plan.md#两天实施顺序) · [接口与游戏包契约](./contracts/mvp.md)

## 启动环境

1. 在具备 Docker Engine 和 Compose 的机器克隆仓库。复制 `.env.example` 为 `.env`，按模板设置本地演示凭据和端口。默认用 `LLM_MODE=fixture`，本地端口示例为 `8080`。
2. 在仓库根目录运行下列命令。预期数据库迁移、Bucket 初始化及样例初始化成功，Web、API、Worker、MySQL 和 MinIO 可用。

```powershell
$env:COMPOSE_PROJECT_NAME = "ai-native-acceptance-$(Get-Date -Format yyyyMMddHHmmss)"
docker compose config --quiet
docker compose up -d --build --wait
docker compose ps --all
```

3. 在浏览器打开 `http://localhost:8080` 或配置中的端口。Home 应显示至少三款已发布样例，两款来自准备好的版本产物，一款来自 Create 工作流。记录 Compose 项目名、构建结果和启动状态。独立的 Compose 项目名让验收使用独立卷。

4. 使用真实模型时，完成基线启动后配置模型端点、模型名及密钥，设为 `LLM_MODE=live`，重新创建 API 和 Worker 容器。随后用新创意单独验收真实模型生成并记录结果。

## 端到端与异常场景

| 验证 | 操作 | 通过条件 |
| --- | --- | --- |
| 注册与会话 | 新邮箱注册、登录、刷新、退出，再访问 Create。 | `AC-09`、`AC-10` 通过，退出后受保护操作要求登录。 |
| Create 与发布 | 登录后提交一段原创玩法与一张有效 PNG/JPEG。查看步骤，预览和发布，再回 Home 进入 Play。 | `AC-01` 至 `AC-03`、`AC-06`、`AC-07` 通过。记录同一个任务、版本、存储对象和 Play 读取证据。 |
| 权限与输入边界 | 使用账号 B 访问账号 A 的素材、任务、草稿和发布入口。尝试无效上传和纯文字生成。 | `AC-11` 至 `AC-13` 通过，有图和无图两种模式可区分。 |
| 失败和一致性 | 用测试配置模拟产物错误、存储写入失败与元信息事务失败。使发布失败、重发同一版本，然后以缺失入口条件打开样例。 | `AC-04`、`AC-05`、`AC-08`、`AC-14` 至 `AC-16` 通过。公开目录不出现失败版本，原发布版本保持可用，重复发布结果一致。 |
| 版本与运行隔离 | 使用带草稿和已发布版本的测试记录验证 Play 与预览的版本绑定。检查过期凭证、运行时隔离，以及脱敏错误事件。 | `AC-17`、`AC-18` 通过。运行页只能读取获准版本，诊断记录能关联实际会话与版本。 |
| 后台恢复 | 用确定性生成模式提交任务，在一个已保存的阶段协调中断 Worker。保留检查点卷，等租约过期后恢复 Worker。 | `AC-19` 通过。续用原任务 ID，已完成阶段可查，仅一个最终成功版本。 |
| 故障回放 | 打开固定测试版游戏，用已知输入触发故障。使用相同版本、随机种子、视口和逻辑帧输入回放。 | `AC-20` 通过。记录同一版本和匹配的错误证据。分别验证未复现与上下文不足的报告标签。 |

## 测试和取证命令

| 工作目录 | 命令 | 证据 |
| --- | --- | --- |
| `backend/` | `python -m pytest -q` | 单测、MySQL/MinIO 集成、租约回收和部分失败。 |
| `backend/` | `python -m ruff check src tests` | 后端静态检查。 |
| `web/` | `npm ci`、`npm run build` | 依赖锁定与 TypeScript/前端构建。 |
| `web/` | `npx playwright test` | 权限、端到端与运行回放结果。 |
| 仓库根目录 | `docker compose logs web api worker` | 过滤后保留对应请求、任务步骤、版本 ID 和运行时读取对象的证据。 |

数据库验收时核对 `generation_jobs.id`、`job_steps.job_id`、`game_versions.generation_job_id` 和 `games.published_version_id`，再用 Play 日志对应同一个入口对象键。运行日志、SQL 输出及截图去除凭据和签名地址。

## 面试交付记录

- 记录 Compose 启动状态、三个示例的来源、真实模型或 fixture 选择以及针对 `AC-01` 至 `AC-20` 的通过、失败或待验证结果。
- 五分钟内的演示依次覆盖登录、上传与 Create、步骤摘要、预览发布、Home、Play、数据库记录和前后端日志。
- 保留 GitHub 源码地址、README、第三方登录设计、测试证据、完成度说明和 AI 协作记录。 [交付约束](./spec.md#交付约束)
