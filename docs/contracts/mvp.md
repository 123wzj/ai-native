# MVP 接口与游戏包契约

Web 与 API 同源。请求和响应默认用 JSON，素材上传使用 multipart，运行页返回 HTML。错误响应包含 `code`、面向用户的 `message` 及 `request_id`。认证与资源归属分别校验，错误返回可测试的 HTTP 状态。 [需求规格](../spec.md) · [实体与事务](../data-model.md)

## HTTP 接口

| 方法与路径 | 调用方与输入 | 成功响应和边界 |
| --- | --- | --- |
| `POST /api/auth/register` | 游客，`email`、`password`。 | `201`，返回用户展示信息。格式错误为 `422`，邮箱冲突为 `409`。 |
| `POST /api/auth/login` | 游客，`email`、`password`。 | `200`，设置 HttpOnly 会话 Cookie 并返回用户。凭据错误为 `401`。 |
| `GET /api/auth/me` | 持有效会话。 | `200` 返回用户 ID、邮箱和展示名，缺少有效会话为 `401`。 |
| `POST /api/auth/logout` | 当前会话。 | `204`，撤销会话且使浏览器清除 Cookie。 |
| `POST /api/assets` | 已登录，multipart 字段 `file`。 | `201` 返回 `asset_id`、类型和大小。无效编码为 `422`，类型不支持为 `415`，超限为 `413`。 |
| `POST /api/jobs` | 已登录，`prompt` 与可选 `asset_ids` 数组。 | `202` 返回 `job_id` 和 `pending`。空创意为 `422`，素材归属不匹配为 `404`。 |
| `GET /api/jobs/{job_id}` | 任务所有者。 | `200` 返回状态、当前阶段、步骤、失败摘要和成功后的草稿定位。越权与不存在均为 `404`。 |
| `POST /api/games/{game_id}/versions/{version_id}/preview` | 版本所有者。 | `200` 返回绑定版本的运行入口和短期运行会话信息。版本不可预览为 `409`。 |
| `POST /api/games/{game_id}/versions/{version_id}/publish` | 版本所有者。 | `200` 返回当前发布版本和首次发布时间。重复发布同一版本返回一致结果，状态冲突为 `409`。 |
| `GET /api/games` | 公开。 | `200` 返回公开游戏列表，只取当前发布版本。 |
| `GET /api/games/{game_id}/cover` | 公开，以游戏标识查已发布封面。 | `200` 返回图片字节和相应类型。未发布游戏和缺失封面为 `404`，客户端可展示占位。 |
| `GET /api/games/{game_id}/play` | 公开，按游戏标识新建播放会话。 | `200` 返回当前已发布的 `version_id`、玩法提示、运行入口与短期权限。无已发布版本为 `404`。 |
| `GET /runtime/{play_token}` | 持该版本的有效运行凭证。 | `200` 返回指定入口的隔离 HTML。无效凭证或目标版本为 `404`，对象读取失败返回可展示错误。 |
| `POST /api/runtime/events` | Web 宿主，提供播放事件凭证和事件。 | `202` 接收脱敏事件。无效凭证为 `401`，超限为 `413` 或 `429`，重复事件返回一致结果。 |

会话 Cookie 使用 `/api` 路径、`HttpOnly`、`SameSite=Lax`，HTTPS 启用 `Secure`。认证、上传、发布等依赖会话的写请求验证同源请求上下文。区分运行页的短期只读凭证和事件上报凭证，两者分别绑定用途、播放会话和版本。进入运行页的访问日志只记录路由模板及请求 ID。

### 关键载荷

- **创建任务**。`prompt` 为去除首尾空白后非空的字符串，`asset_ids` 缺省为空数组。MVP 验证至少一张 PNG/JPEG 的演示，默认允许一次附带一张图片。默认每张图片上限 5 MiB，解码尺寸最大 4096×4096；配置变更同步更新 Web 提示和校验用例。
- **任务详情**。`status` 为 `pending`、`running`、`succeeded`、`failed`。普通任务的 `current_step` 使用 `plan`、`generate`、`validate`、`store`。十关战役增加策划审查、首关设计与校验、分批关卡设计、整体验收及局部修复。步骤项提供 `stage`、`attempt`、`state`、可读 `summary` 和结束后的 `duration_ms`。成功响应含 `game_id`、`version_id` 和可供所有者核对的产物标识，失败响应含 `code`、`stage` 和脱敏 `summary`。
- **游戏卡片**。返回 `game_id`、`version_id`、`title`、`cover_url`、`author`、`description`、`tags` 和 `published_at`。`published_at` 使用 ISO 8601 UTC，排序为发布时间倒序。
- **运行会话**。预览与游玩入口都返回 `play_session_id`、`version_id`、`runtime_url`、短期事件凭证与有效期。公开 Play 最初获得的会话绑定当时发布版本，后续发布更新新会话的选择。

## 远端游戏包 v1

每个版本前缀使用 `games/{game_id}/{version_id}/`。必有 `manifest.json`、`index.html` 和经过校验的封面图片。清单字段如下。

| 字段 | 规则 |
| --- | --- |
| `schema_version`、`runtime_version` | MVP 固定为 `1`。校验器据此识别运行时协议。 |
| `title`、`description`、`tags`、`controls` | 非空可读标题、简介、玩法提示和字符串标签数组。 |
| `entry`、`cover` | `entry` 为 `index.html`，`cover` 为同版本前缀的 PNG 或 JPEG 相对文件名。 |
| `artifact_sha256` | 入口文件最终字节的 SHA-256 十六进制值。保存版本时与实际入口一致。 |
| `seed` | 生成时确定的种子。诊断会从已保存版本读取，用于关联回放上下文。 |

入口采用自包含 HTML，可内嵌必要的脚本、样式与经校验的图片数据。默认入口上限 2 MiB，封面上限 512 KiB。项目运行时桥接代码由平台插入。校验器检查清单、路径、大小、包一致性、启动与基本交互。正式运行时由 API 按授权和数据库中的固定对象键读取 MinIO。

## 运行与回放

- **隔离**。嵌入和响应头都应用 sandbox，仅启用脚本权限。限制资源来源、网络、表单和基础 URL，运行页使用 `Referrer-Policy: no-referrer`。Web 宿主验证事件窗口、随机会话标识及结构，对字符串和序列设置上限。
- **事件**。桥接脚本发送 `ready`、`error` 或 `timeout`。提交的事件含 `event_id`、`type`、`stage` 与 `summary`。版本来自有效上报凭证。可选的回放上下文含运行时版本、产物哈希、视口、浏览器信息、随机种子和按逻辑帧记录的控制输入。
- **回放**。受控样例用固定逻辑帧、可设种子的随机数和统一输入接口。Playwright 校验固定版本及哈希，回放相同序列。结果记录 `reproduced`、`not_reproduced` 或 `insufficient_context`。验证浏览器拦截外部网络请求并限制耗时。

## 十关横版创作契约

- 自然语言十关横版创意进入 `campaign.v1` 分支。主策划生成十关矩阵，包含难度、指定机制、路线取舍和测试目标。规则审查确认后，关卡 Agent 分别生成首关、2–4 关、5–7 关和 8–10 关。Agent 通过 LangGraph 状态接收结构化任务、对象引用和失败反馈。
- 模型关卡输出为 JSON，关卡由 3–4 个有界机关段构成。编译器生成地形、敌人、道具和检查点并嵌入平台维护的运行时代码。输入图片发给策划 Agent，也用作封面素材。来自模型和上传素材的内容没有执行权限。
- 首关校验完成后记录引擎摘要。集成阶段如检测到不同引擎版本则停止任务。浏览器使用实机使用的 `step` 验证双路线、十关连续推进、护盾跨关和实际死亡恢复。可复现的关卡失败回传关号、该关旧布局和摘要，最多局部重写一轮并重放对应候选。
- `GET /api/jobs/{job_id}/campaign` 仅对创作者本人开放。响应对应 `games/{game_id}/{version_id}/campaign-report.json`，包含实际模型模式、策划、运行时哈希、关卡版本引用、素材引用、修复记录和重放输入。普通任务的 `report_url` 为空。Play 仍使用 v1 清单绑定版本。

## 通用生成契约

每项新任务先保存 Pydantic `CreationPlan`，涵盖创意转写出的核心循环、目标、失败规则、关卡模式与确切数量。`stageless`、`single`、`multi` 分别对应 `0`、`1`、`2–20`。后续节点从这份规格读取关卡要求。横版引擎使用规格中的数量分批制作及运行引擎回放，其余玩法使用自包含 HTML 及测试场景。

HTML 的唯一可见 `data-game-root` 实时同步 `data-game-phase`、`data-game-level-count`、`data-game-level`、`data-game-progress`。阶段为 `ready`、`playing`、`won` 或 `lost`。无关卡的当前关卡为 `0`，有限关卡从 `1` 开始。进展从 `0` 开始。验收器在 Chromium 中执行规格给出的有界按键、点击和等待，检查关卡顺序、玩法结果及刷新重开。点击标识使用包内可见的 `data-game-action`。校验失败的候选仍处于暂存区。

创作者通过 `GET /api/jobs/{job_id}/report` 读取同版本报告，其中包括策划、测试路径及最终产物摘要。现有 `/campaign` 路径继续解析战役报告。普通 HTML 版本在原游戏包路径下新增 `generation-report.json`。

## 封面产物

通用和横版生成在完整玩法验收后调用封面 Agent。模型使用游戏规格与可选参考图生成绘图图层，后端校验后渲染为 800×450 PNG。模型绘制失败时，隔离浏览器从该游戏入口截图。报告记录 `cover.source`、`cover.concept` 与 `cover.sha256`。封面与游戏入口保存在同一版本前缀，`GET /api/games/{game_id}/versions/{version_id}/cover` 向创作者提供该版本的封面预览。已发布游戏通过公开封面接口读取。

## 维护接口

- `POST /api/auth/register` 和 `/api/auth/login` 接收 `role`。注册维护者时需要 `invite`。
- `GET /api/ops` 查看任务状态计数、版本和故障。`GET /api/ops/jobs/{job_id}` 与 `/api/ops/versions/{version_id}` 提供受限事件时间线，版本检查校验私有桶中的入口、封面、清单与元信息。
- `POST /api/ops/games/{game_id}/visibility` 处理隔离、恢复和归档，`POST /api/ops/games/{game_id}/listing` 修订目录。`POST /api/ops/jobs/{job_id}/retry` 返回来源明确的新任务，相同来源的重复请求返回同一后继任务。
- `POST /api/runtime/actions` 接收已授权的 `ready` 和 `restart`，按游玩会话限量。既有错误接口仍用于故障与回放信息。

- 三个列表分别为 `GET /api/ops/content`、`GET /api/ops/packages`、`GET /api/ops/tasks`。最后一个默认返回失败任务，可传 `status` 查询其他状态。
- `POST /api/ops/content/{game_id}/decision` 处置内容并要求 `reason`，`POST /api/ops/packages/{version_id}/decision` 处置异常包并在恢复前校验对象。两类隔离独立解除。`GET /api/ops/content/{game_id}/cover` 提供仅维护者可见的审核封面。
