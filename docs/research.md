# MVP 技术决策与验证假设

本记录承接规格和项目架构，供执行计划与验收定位取舍。 [需求规格](./spec.md) · [项目架构](../ARCHITECTURE.md)

## R-01　任务租约与 LangGraph 恢复

**决策**　Worker 使用本地持久卷上的同步 `SqliteSaver`，`thread_id` 取任务 ID。首次执行从 MySQL 保存的输入启动。有检查点时，以相同线程、空输入和 `durability="sync"` 继续最新状态。保存图终态与产物引用后，由外层 Worker 完成业务事务。

**理由**　单 Worker 能用一个 SQLite 文件目录持久化图执行，MySQL 保留独立的任务归属、租约和发布一致性。每次领取递增 `lease_epoch`，数据库写入验证当前序号和未过期的租约。检查点之间的节点可能重跑，因此文件、步骤和最终版本根据稳定身份幂等提交。模型调用可能在结果持久化前被重复发起。

**备选**　多 Worker 需要共享检查点存储和并发领取策略时，再考虑共享数据库 Checkpointer 与专用队列。当前按单实例、串行图执行约束，检查点目录整体挂载以保留 SQLite 关联文件。

**验证**　使用真实 MySQL 和持久化检查点卷，覆盖首次检查点前中断、校验或写入后中断、图结束后业务提交前中断、租约被回收后的旧执行写入。应保持同一任务 ID 和唯一成功版本。 [LangGraph 检查点与恢复](https://docs.langchain.com/oss/python/langgraph/checkpointers) · [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.4/en/innodb-locking-reads.html)

## R-02　模型调用边界和可重复样例

**决策**　策划和生成使用同一个可替换客户端的独立角色调用。`live` 适配配置化的模型端点、模型名和凭据，要求支持图文输入。策划输出结构化玩法，生成输出自包含入口和清单内容。上传、路径计算、权限、超时、阶段转换和校验由应用控制。`fixture` 模式使用已知可运行的模型输出驱动同一流程。

**理由**　用固定结果先稳定覆盖存储、事务与页面，随后用真实模型验证从新创意和素材生成。默认冷启动导入两份静态样例，再以 `fixture` 走 Create、校验和发布生成第三份。初始化使用稳定样例标识，重复启动复用记录。

**备选与验证**　直接预置所有发布记录能加快启动，但无法展示第三款的真实工作流来源。模型供应商和模型版本由联调时的有效配置决定。验收记录模式、步骤、产物与发布证据，有真实模型凭据时单独保存一次真实调用结果。

## R-03　MinIO 与 Compose 独立部署

**决策**　正式 Compose 自建 MinIO 社区版镜像，来源固定为 `RELEASE.2025-10-15T17-29-55Z`，提交 `9e49d5e7a648f00e26f2246f4dc28e6b07f8c84a`。采用多阶段构建，按上游 Go 工具链要求锁定基础镜像摘要，用 `-mod=readonly` 构建。初始化客户端也从上游源码编译，固定 `mc` 发行版 `RELEASE.2025-08-13T08-35-41Z` 的提交 `7394ce0dd2a80935aded936b09fa12cbb3cb8096`。Ubuntu 上原二进制归档地址返回 HTTP 410。现有 Ubuntu MinIO 用于开发联调。 [MinIO 发行版](https://github.com/minio/minio/releases/tag/RELEASE.2025-10-15T17-29-55Z) · [上游 Go 依赖](https://github.com/minio/minio/blob/9e49d5e7a648f00e26f2246f4dc28e6b07f8c84a/go.mod) · [mc 发行版](https://github.com/minio/mc/releases/tag/RELEASE.2025-08-13T08-35-41Z)

**理由**　上游源码版本与提交已核对，可锁定的公开预构建镜像摘要仍需验证。Compose 中 S3 和管理接口仅限内部网络。使用 `http://minio:9000`、路径式寻址、`us-east-1` 和私有 `ai-native` Bucket。初始化等待 `/minio/health/cluster`，再幂等创建 Bucket 和桶范围应用身份。应用凭证先完成写入、读取、删除探测，初始化成功后再启动依赖服务。 [Compose 启动顺序](https://docs.docker.com/compose/how-tos/startup-order/)

**范围与验证**　该社区发行版用于隔离的本地演示，遵守上游已公开的安全适用范围。M0 实测容器可构建、匿名读取被拒、应用权限读写可用、重启保留对象且初始化可重跑。初始化失败应给出诊断且使依赖服务保持停止。M5 在独立 Compose 项目和空卷复测，并用 Play 验证动态读回。 [上游安全公告](https://github.com/minio/minio/security/advisories/GHSA-hv4r-mvr4-25vw)

## R-04　浏览器隔离与可复现回放

**决策**　入口由 API 根据短期凭证读取固定版本对象，再以受限运行页返回。iframe 和响应头同时启用 sandbox，源保持不透明。限制资源与网络访问，诊断消息绑定源窗口、会话与版本。在隔离测试浏览器中使用 Playwright 检测启动、异常和基本输入，然后以固定逻辑帧、随机种子及输入序列回放。

**理由**　用户行为和浏览器错误发生在游戏运行时。带版本与产物哈希的回放记录可以定位同一入口内容。LangGraph 的任务恢复处理生成节点和状态，浏览器诊断另用游戏输入与错误证据。

**备选与验证**　初期采用自包含 HTML，减少跨对象请求与权限配置。受控测试浏览器禁用 Service Worker 并拦截外部网络，按时间和资源预算执行。验收检查同一测试游戏能稳定触发已知错误，报告能区分复现、未复现与上下文不足。 [响应头 sandbox](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/sandbox) · [Playwright 网络控制](https://playwright.dev/docs/network)

## R-05　上传、会话与同源访问

**决策**　上传独立走 multipart，创建任务用 JSON 引用已校验素材。Web 代理 `/api` 与 `/runtime`，浏览器访问保持同源。服务端会话采用 `HttpOnly` Cookie 和可撤销会话记录。运行和诊断分别使用限时且绑定用途的凭证。

**理由**　独立上传便于先校验图片、类型与权限，再复用或引用对象。代理可让 Web、游戏入口和 API 使用同一演示端口，降低部署配置复杂度。运行页凭证只允许读目标版本，事件凭证只允许提交绑定会话的诊断记录。

**备选与验证**　直传对象存储适合较大文件和更高并发。MVP 验收用当前 PNG/JPEG 大小限制，覆盖有效文件、无文件、越权引用、过期凭证和跨版本使用。 [FastAPI 文件上传](https://fastapi.tiangolo.com/tutorial/request-files/)
