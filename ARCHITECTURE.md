# AI Native 互动游戏平台架构

## 1. MVP 目标

交付一个可用 Docker Compose 启动的 Web 原型。创作者用邮箱登录，提交文字创意和至少一种可被任务引用的素材，查看生成步骤，预览并发布。玩家从 Home 发现游戏，由 Play 动态加载对象存储中的已发布版本。预置至少三款可玩的游戏，其中至少一款由 Create 生成并发布。

首版支持 PNG/JPEG 上传，展示 `pending`、`running`、`succeeded`、`failed` 和可读的步骤摘要。Google 和 GitHub OAuth 在设计上预留 `external_identities`，记录 `provider`、`provider_subject` 与 `user_id` 的映射，通过 `state` 校验回调并关联本地账号。OAuth 实际接入、完整任务历史、Remix 和内容审核属于扩展。详见 [面试任务](./任务.md)。

## 2. 组件与数据流

```mermaid
flowchart LR
    Web["React / TypeScript / Vite"] -->|"注册登录、上传、轮询、发布"| API["FastAPI"]
    API -->|"会话、任务、版本和发布记录"| DB[("MySQL 8.4")]
    API -->|"写入素材、读取版本产物"| S3[("MinIO / S3")]
    Worker["Python Worker / LangGraph"] -->|"领取任务、业务状态和步骤"| DB
    Worker -->|"读取素材、保存产物"| S3
    Worker -->|"图状态和节点检查点"| CP[("SQLite 持久卷")]
    Worker -->|"策划与生成调用"| Model["模型服务"]
    API -->|"按版本返回受限运行页面"| Game["浏览器 sandbox iframe"]
    Game -->|"经过校验的错误与回放上下文"| Web
    Web -->|"提交游戏运行事件"| API
    Replay["Playwright 验证与回放"] -->|"固定版本产物和输入序列"| Game
```

| 组件 | 职责 |
| --- | --- |
| React + TypeScript + Vite | Auth、Home、Create、Play 四页。通过同源 `/api` 调用后端，通过轮询显示当前任务进度。 |
| FastAPI + SQLAlchemy + Alembic | 处理会话、素材、任务、预览授权、发布和运行时接口。邮箱账号使用密码哈希，登录态使用 HttpOnly Cookie。 |
| MySQL 8.4 | 保存业务记录和任务队列。Worker 通过条件更新原子领取任务，并记录租约和心跳，供进程重启后回收。 |
| Python Worker + LangGraph | 独立进程，与 API 复用后端镜像。负责图路由、模型调用、校验和产物上传。首版运行一个 Worker 实例。 |
| SQLite 检查点 | 用 `langgraph-checkpoint-sqlite` 的 `SqliteSaver` 将图检查点保存在 Worker 持久卷。SQLite 随 Worker 使用，部署上只增加一个文件卷。 |
| MinIO | 私有 Bucket 保存上传素材、游戏产物和回放附件。API/Worker 通过 S3 兼容适配层访问。 |
| Playwright | 生成时执行受限冒烟测试，故障时按版本和输入序列回放，输出可核对的错误或状态断言。 |

## 3. LangGraph 节点与恢复

```mermaid
flowchart LR
    Start(["领取任务"]) --> Plan["策划 Agent"]
    Plan --> Build["生成 Agent"]
    Build --> Verify{"结构校验和浏览器冒烟"}
    Verify -->|"通过"| Upload["上传版本产物"]
    Verify -->|"可修复且有剩余次数"| Build
    Verify -->|"达到上限或不可修复"| Fail(["failed"])
    Upload --> Finish(["succeeded / 可预览"])
```

- **策划 Agent** 将文字创意和素材用途转成结构化规格，描述玩法、操作、胜负条件和资源使用。
- **生成 Agent** 根据规格生成由 `manifest.json` 和 HTML/JS 组成的游戏包。修复时读取校验摘要和已生成产物的引用。首版最多自动修复一次。
- **校验节点** 检查 manifest、相对对象路径、入口、大小和资源引用。浏览器冒烟在隔离上下文执行，检查入口启动、基本交互和未捕获异常。失败信息驱动条件路由。
- **图状态** 使用 `thread_id = job_id`。记录规格、候选产物引用、校验结果、尝试次数和已确认的对象键。大文件写入 MinIO，检查点只保存引用和摘要。
- **恢复** 对关键节点启用同步持久化。Worker 重启后领取租约过期的任务，用相同的 `thread_id` 从最近检查点继续。重复执行未提交的节点时，按 `job_id`、尝试次数和内容哈希定位已写入的对象，并对业务状态更新做幂等处理。已经发出但尚无结果记录的模型请求仍可能再次调用。
- **历史图回放** 可从指定 `checkpoint_id` 重新执行后续节点并检验修复路径。模型调用可能产生新结果。准备上线前要验证重启、重复上传和数据库写入中断等场景。

LangGraph 负责按状态恢复任务和编排修复流程。模型调用、对象存储写入和业务事务的边界由节点实现和测试覆盖。参见 [LangGraph 持久化](https://docs.langchain.com/oss/python/langgraph/persistence) 和 [历史检查点回放](https://docs.langchain.com/oss/python/langgraph/use-time-travel)。

## 4. 浏览器故障采集与复现

游戏包遵循运行时协议。平台在 sandbox iframe 中加载受控的运行时桥接脚本，并采集 `error`、`unhandledrejection` 和超时未就绪等事件。React 宿主校验 `postMessage` 的窗口来源、每次游玩的随机会话标识和消息结构，经 API 提交事件。错误记录的 `game_version_id` 来自服务端签发的游玩会话，避免直接信任游戏代码声明的版本。

单个回放记录包含版本 ID、运行时协议版本、产物哈希、浏览器类型和版本、视口尺寸、错误摘要与堆栈、随机种子，以及从开局开始的键盘或指针动作顺序和逻辑帧编号。采集限定在游戏画布和控制事件范围内，事件按会话限额并去除敏感字段。首版的可复现示例使用运行时提供的随机数、逻辑帧和输入接口。

Playwright 加载同一份不可变游戏版本，使用相同种子、视口和输入序列，在固定逻辑帧执行动作。复现结果记录为 `reproduced`、`not_reproduced` 或 `insufficient_context`，附错误摘要及能复现时的执行证据。依赖真实时钟、外部服务或浏览器差异的行为需要相应环境信息，复现能力以实际回放断言为准。后续可以把复现摘要作为新的 LangGraph 修复任务输入，生成待验证的新版本。参见 [Playwright Page API](https://playwright.dev/docs/api/class-page)。

## 5. 接口与数据模型

| 接口 | 行为 |
| --- | --- |
| `POST /api/auth/register`、`POST /api/auth/login`、`POST /api/auth/logout`、`GET /api/auth/me` | 邮箱注册与登录、注销和恢复会话。 |
| `POST /api/assets` | 校验并上传图片，返回有归属的 `asset_id`。 |
| `POST /api/jobs`、`GET /api/jobs/{job_id}` | 创建生成任务、查询状态和步骤摘要。创建成功返回 `202` 与 `job_id`。 |
| `POST /api/games/{game_id}/versions/{version_id}/preview` | 为拥有该草稿的创作者签发短期运行凭证。 |
| `POST /api/games/{game_id}/versions/{version_id}/publish` | 在事务内更新已发布版本和时间。重复发布同一版本得到一致结果。 |
| `GET /api/games`、`GET /api/games/{game_id}/play` | 首页只展示已发布游戏。Play 默认打开当前发布版本。 |
| `GET /runtime/{play_token}`、`POST /api/runtime/events` | 返回 MinIO 中匹配版本的运行页面。收集有会话和版本归属的错误事件。 |

`users` 和 `sessions` 管理账号和会话。`assets` 保存素材归属、哈希和对象键。`generation_jobs` 保存输入、状态、租约和最后一次失败摘要，`job_steps` 保存可展示的步骤。`games` 保存作者与当前已发布版本，`game_versions` 保存草稿/发布状态、manifest 和入口对象键、哈希以及绑定的运行时版本。`runtime_incidents` 保存游戏版本、故障摘要和回放状态，较大的回放数据用对象键引用。应用日志使用 `request_id`、`job_id`、`game_version_id` 关联事件。

## 6. 产物协议与隔离

- `uploads/{user_id}/{asset_id}` 存放经校验的素材。`games/{game_id}/{version_id}/manifest.json` 和同前缀的 `index.html` 描述并承载一个不可变游戏版本。manifest 包含 `schema_version`、`runtime_version`、入口、封面、标题、简介、玩法提示、标签和 `artifact_sha256`。
- Play 通过短期凭证加载固定版本。FastAPI 根据数据库解析该版本的对象键，从 MinIO 读取入口文件并添加 CSP。iframe 与响应头同时启用只放开脚本的 sandbox，使游戏页面通过 iframe 或直接打开时都使用不透明源。CSP 约束资源与网络请求，登录 Cookie 作用域限定为 `/api`，运行页采用 `Referrer-Policy: no-referrer`。Playwright 冒烟和回放拦截外部网络请求，并设置超时和进程资源限制。
- 上传校验文件大小、允许的媒体类型和解码结果。模型将用户提供的文本和素材当作创作输入，图节点和工具权限由后端定义。API 在每次草稿访问与发布时检查所有权，日志和错误摘要过滤凭证和存储签名。
- 只有上传成功且元信息事务提交后才允许预览或发布。对象存储或 Play 加载失败时显示可操作的错误状态并保留诊断记录。

## 7. 开发、部署与验收

- Windows 使用 Conda 环境 `ai-native`，Python 3.12，运行 `conda activate ai-native` 后启动开发进程。Docker 中使用 Python 3.12 和项目锁定的依赖。
- Ubuntu `192.168.119.131` 上的 MinIO 已运行在 `9000`。API 与 Worker 计划通过项目专用 Bucket 和存储凭据访问，Bucket 初始化和应用账号验收待完成。
- 开发 MySQL 8.4.13 已通过 Docker Compose 部署。容器名为 `ai-native-mysql`，数据库和应用账号均为 `ai_native`。部署目录为 `/home/wzj/ai-native-infra`，数据库凭据在该目录的 `.env` 中，文件权限为 `0600`。已验证容器健康、应用账号查询和 SSH 转发链路。
- MySQL 监听 Ubuntu 的 `127.0.0.1:3306`。从 Windows 使用下方命令启用转发，开发进程连接本机 `127.0.0.1:13306`。

  ```powershell
  ssh -N -L 13306:127.0.0.1:3306 wzj@192.168.119.131
  ```
- 面试交付用项目自身的 Compose 定义启动 `web`、`api`、`worker`、`mysql` 与 `minio`，并初始化存储和数据库。MySQL 数据、MinIO 对象和 Worker 检查点分别使用命名卷。`.env.example` 只列配置项，实际凭据通过环境注入。交付镜像固定版本并在新环境验证启动流程。
- 必验收邮箱注册登录、刷新保留会话、退出后访问控制，从图片创意生成到发布后可玩，以及至少三款示例游戏。其中至少一款需通过 Create 生成并发布。保留 Compose 启动记录、任务步骤和数据库记录、MinIO 对象键以及 Play 的读取日志。
- 架构验收再覆盖一次 Worker 进程中断后的检查点恢复，以及一次已知游戏故障的采集和复现。录屏和测试证据分别展示两种情况。
