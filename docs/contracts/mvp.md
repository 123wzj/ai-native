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
- **任务详情**。`status` 为 `pending`、`running`、`succeeded`、`failed`。`current_step` 使用 `plan`、`generate`、`validate`、`store`。步骤项提供 `stage`、`attempt`、`state` 和可读 `summary`。成功响应含 `game_id`、`version_id` 和可供所有者核对的产物标识，失败响应含 `code`、`stage` 和脱敏 `summary`。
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
