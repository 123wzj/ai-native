# MVP 实施任务

顺序为工程基础 → US3 登录 → US2 浏览游玩 → US1 生成发布 → 运行验收。接口依据 [契约](./contracts/mvp.md)，预期结果依据 [规格](./spec.md) 和 [执行计划](./plan.md)。

## 工程基础

- [x] T001 初始化 `backend/pyproject.toml`、`web/package.json`、`.env.example`、Docker 构建与 `compose.yaml`，验证工具和配置。
- [x] T002 在 `backend/src/ai_native/db/`、`backend/migrations/` 与 `backend/src/ai_native/storage/` 实现数据库、S3 和初始化约束，覆盖 [域字段与持久化](./data-model.md#实体与关系) 中的唯一、归属和状态规则。

## US3 邮箱登录与权限

- [x] T003 [US3] 为 `users.email_normalized`、`sessions.token_hash`、`sessions.expires_at`、`sessions.revoked_at` 实现注册、登录、注销和受保护接口，验证 AC-09 至 AC-11。 [用户与会话](./data-model.md#实体与关系)

## US2 浏览与游玩

- [x] T004 [US2] 实现 `games.published_version_id`、`game_versions.*` 元数据与 `/runtime/` 固定版本授权，加载已发布对象并展示失败状态，验证 AC-06 至 AC-08 和 AC-17。 [游戏与版本](./data-model.md#实体与关系)

## US1 创作与发布

- [x] T005 [US1] 实现 `assets.owner_id`、`assets.mime_type`、`assets.object_key`、`assets.sha256` 与 `generation_job_assets.job_id/asset_id/position`，仅允许合法上传和同账号引用。 [素材与任务](./data-model.md#实体与关系)
- [x] T006 [US1] 实现 `generation_jobs.status/lease_epoch/lease_until`、`job_steps.job_id/stage/attempt`、LangGraph 双角色、校验修复和 `game_versions.generation_job_id` 幂等写入，验证 AC-01 至 AC-04、AC-12 至 AC-15。 [任务事务](./data-model.md#事务与状态)
- [x] T007 [US1] 实现私有预览、发布、重复发布及三款演示样例初始化，验证 AC-05、AC-16 和 SC-01 至 SC-03。
- [x] T008 [US1] 实现 `web/src/` 四个页面并构建，覆盖素材上传、任务轮询、运行故障、退出和发布流程。

## 运行验收与交付

- [x] T009 实现 `runtime_incidents.play_session_id/event_id/game_version_id` 唯一和归属、运行隔离、检查点恢复与可重复故障回放，验证 AC-18 至 AC-20。 [运行与回放](./contracts/mvp.md#运行与回放)
- [x] T010 执行 pytest、Ruff、Web 构建、Playwright 和 Compose 验收。更新 `README.md` 与实测记录。
- [ ] T011 在有有效模型配置时验证真实模型生成，按 DL-04 记录现场演示视频。

## 已执行的验证

- 本地测试使用 Python 3.12 和 Chrome。`pytest` 通过 8 项，Ruff、前端构建和 Playwright 端到端测试通过。
- Ubuntu 独立 Compose 环境完成空卷启动，并通过浏览器端到端测试。真实模型及演示材料状态见 [实测记录](./validation.md)。