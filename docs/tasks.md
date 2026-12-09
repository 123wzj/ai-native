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

## Create 补充验收待办

T005–T009 记录上一轮实现及测试。本节登记复核的新验收与设计缺口，运行契约的方案仍待讨论。 [Create 复核](./spec.md#create-需求复核)

- [ ] T012 [US1] 在 `web/src/` 实现聊天式创意与附件发送及回查。验证 AC-21。
- [ ] T013 [US1] 完善 Create 任务查询和展示的 Agent 日志，记录尝试、耗时、结果与修复反馈。验证 AC-22、AC-23。
- [ ] T014 [US1] 待运行契约范围确认后，更新 `docs/contracts/mvp.md` 及 `ARCHITECTURE.md`，实现校验、修复和越界拒绝。验证 AC-24。
- [ ] T015 [US1] 从 Create UI 提交新创意，核对同一任务的 MinIO 对象键、数据库发布版本与 Play。另复现一次失败、修复并通过，归档验收证据。验证 AC-23、AC-25。
- [ ] T016 [US1] 补齐题面七项系统设计说明，覆盖角色、版本关系、Agent 选型、游戏包、安全、失败恢复及日志取证。对应 DL-03。

- [x] T017 [US1] 补充复杂玩法的结构化策划与审查，记录系统交互、关卡矩阵、路线取舍和可测试结果。验证 AC-26。
- [ ] T018 [US1] 以经验证的可玩片段固定公共模块契约，按依赖生成模块与十关，记录各单元版本、资源引用和集成结果。验证 AC-27。
- [x] T019 [US1] 对复杂基准执行主线通关、跨机制和跨关状态、失败恢复与局部修复验证，保存回放和发布版本证据。验证 AC-28、SC-07。

T018 已交付首关校验、运行时摘要锁定、十关布局和素材引用。独立玩法模块的生成及版本链尚未交付。 [断轨信使实测](./validation.md#断轨信使首次十关实测)

## 已执行的验证

- 本地测试使用 Python 3.12 和 Chrome。`pytest` 通过 8 项，Ruff、前端构建和 Playwright 端到端测试通过。
- Ubuntu 独立 Compose 环境完成空卷启动，并通过浏览器端到端测试。真实模型及演示材料状态见 [实测记录](./validation.md)。

## Phase 6: Convergence

- [ ] T020 [US1] [AC-27] 在保持受限数据契约的前提下，把目前固定的机制参数拆成可生成、可单测和有独立版本的模块。联测至少两种模块组合并核对依赖版本。补足 T018 的未交付部分。
- [ ] T021 [US1] [AC-26/AC-28] 让难度指标反映实际路线代价。验证强度变化产生的几何或节奏差、后段复合挑战、获得与消耗护盾的条件。通过试玩验证操作、失败后的再尝试和关卡节奏。
- [ ] T022 [US1] [AC-28] 记录各关入口状态，确保首个检查点之前的死亡或重开会同时还原本关收集标记和分数，避免重复获得同一晶片。给出键盘输入回归。

## 通用 Create 修正

- [x] T023 [US1] [AC-29] 实现语义策划和 Pydantic 关卡模式契约，验证单关改口和三关简述。
- [x] T024 [US1] [AC-30] 按规格分流和动态分批，覆盖 1、3、10 关及检查点与已发布版本兼容。
- [x] T025 [US1] [AC-31] 实现通用 HTML 状态验收、局部反馈、报告及回归，核对 Windows Create 链路。

## Phase 7: Convergence

- [ ] T026 [FR-03/AC-21] 完成 T012 的聊天输入、附件预览和提交回显，用有效 PNG/JPEG 验证同一任务引用及回查（partial）。
- [ ] T027 [DL-03] 给出 Google 与 GitHub 各自的授权、回调、身份校验、冲突处理和本地会话设计，区分实际接入范围（partial）。
- [ ] T028 [DL-04] 完成 T011 的不超过五分钟视频，覆盖核心页面、MySQL 数据及前后端日志，记录可访问链接（missing）。
- [ ] T029 [DL-01/DL-02] 对面试提交版本从空卷执行 Compose 验收，核对三款示例、Create 发布来源及远程提交版本，归档启动与访问证据（partial）。
- [ ] T030 [FR-08/AC-06] 为公开目录补齐分页和继续浏览入口，以 101 款已发布游戏验证全量可达，且夹杂的草稿不出现（partial）。
- [ ] T031 [DL-03/FR-10] 更新 T016 的架构与故障说明，覆盖现有生成分支、候选框架取舍、资源限制实况、异常恢复和可观测性（partial）。
- [ ] T032 [DL-05] 整理完成度、Mock 范围和一周迭代计划，补齐可核对的 AI 协作记录并标明贡献估算口径（partial）。

## 游戏封面

- [x] T033 [US1] [AC-32] 为通用 HTML 与横版路径接入封面生成节点，验证模型输出、截图回退和步骤记录。
- [x] T034 [US1] [AC-33] 核对同版本封面、创作者访问与公开展示，用两种实际主题验证封面存在明显差异。

## 角色、运营与安全

- [x] T035 [AC-34] 迁移角色与邀请码，验证注册登录及访问矩阵。
- [x] T036 [AC-35] 实现维护台、对象检查、内容处置和失败任务重试，验证失效播放凭证和审计。
- [x] T037 [AC-36] 关联模型、业务操作、版本、异常与回放记录，验证脱敏和访问边界。
- [x] T038 [AC-37] 验证上传限制、模型权限与数据约束、可信运行时和运行资源预算。
- [x] T039 [AC-38] 归档旧游戏，完成三款新样例和 Create 链路，提供实测证据。

## 维护侧后续验收

- [ ] T040 [AC-36/AC-37] 使用支持可信 HTTPS 的真实模型验证新数据契约、逐次 HMAC 摘要和封面生成，再与任务和发布版本对照。

## 维护处置分流

- [x] T041 [AC-39/AC-41] 实现内容审核、异常包与失败任务的专用接口和页面，验证各页面的操作与权限。
- [x] T042 [AC-40] 实现独立阻断与历史兼容，测试同时隔离和分步解除，复测本地维护页面。
