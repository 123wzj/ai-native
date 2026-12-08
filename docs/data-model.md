# MVP 数据模型

业务记录保存在 MySQL 8.4。对外标识使用 UUID 字符串，时间存为 UTC 并以 ISO 8601 返回。下表中的必填、唯一和归属约束是实现及测试的依据。 [需求与状态](./spec.md#状态与转换)

## 实体与关系

| 表 | 核心字段 | 约束与关系 |
| --- | --- | --- |
| `users` | `id`、`email_normalized`、`display_name`、`password_hash`、`created_at` | 归一化邮箱唯一。注册时可从邮箱本地部分初始化展示名。持久化密码哈希。 |
| `sessions` | `id`、`user_id`、`token_hash`、`expires_at`、`revoked_at`、`created_at` | 用户可有多个会话，令牌哈希唯一。过期或撤销后鉴权失败。 |
| `assets` | `id`、`owner_id`、`object_key`、`mime_type`、`byte_size`、`sha256`、`created_at` | PNG 或 JPEG，保存前验证解码和大小。对象键唯一，通过 `owner_id` 检查引用权。 |
| `generation_jobs` | `id`、`owner_id`、`prompt`、`status`、`current_step`、`failure_code`、`failure_summary`、`lease_epoch`、`lease_until`、`created_at`、`updated_at` | 同一任务使用同一检查点线程标识。`status` 和租约有领取索引。任务提交时校验所有素材的归属。 |
| `generation_job_assets` | `job_id`、`asset_id`、`position` | 允许纯文本任务和有图任务。复合唯一键防止重复同一素材，并保存输入顺序。 |
| `job_steps` | `job_id`、`stage`、`attempt`、`state`、`summary`、`started_at`、`finished_at` | 按 `job_id + stage + attempt` 唯一，支持恢复后幂等写入。给用户的摘要来自结构化阶段结果。 |
| `games` | `id`、`owner_id`、`published_version_id`、`created_at` | `published_version_id` 为空时为未公开游戏，指向同一游戏的版本。现有版本不随发布操作覆盖。 |
| `game_versions` | `id`、`game_id`、`generation_job_id`、`manifest_key`、`entry_key`、`cover_key`、`artifact_sha256`、`schema_version`、`runtime_version`、`title`、`description`、`tags`、`controls`、`state`、`published_at` | 有生成来源时 `generation_job_id` 唯一。导入的两款已校验样例可空。候选版本文件和展示元信息固定，状态由 `draft` 变为 `published`。 |
| `runtime_incidents` | `id`、`event_id`、`play_session_id`、`game_version_id`、`stage`、`error_code`、`summary`、`replay_context_key`、`replay_status`、`created_at` | 历史版本可保留诊断记录，`play_session_id + event_id` 唯一。版本归属由已验证的运行事件凭证确定。 |

Google 和 GitHub OAuth 设计预留 `external_identities`，保存 `provider`、`provider_subject`、`user_id`、`created_at`，`provider + provider_subject` 唯一。回调校验一次性 `state` 并按供应商约定验证身份，关联与合并账号的行为要求显式授权。该表用于 DL-03 的设计说明，真实接入沿用现有会话和权限规则。 [工程交付约束](./spec.md#交付约束)

## 事务与状态

1. **提交任务**。在一个事务校验素材归属并创建 `pending` 任务和素材关联。任务标识作为 `thread_id`。无效输入不创建任务。
2. **领取任务**。在短事务中锁定候选任务，取得锁后按数据库 UTC 时间检查 `pending` 或租约过期的 `running` 状态。领取成功递增 `lease_epoch` 并更新期限。续租、步骤写入和最终提交均验证领取序号与有效期限。阻塞的模型调用期间由独立数据库会话续租。部署仅运行一个消费者实例并串行访问同一图线程。
3. **写入产物**。检查点记录候选元信息、内容哈希和对象引用。候选文件以生成尝试和内容标识隔离，复用前核对内容。当前领取者将校验通过的文件写入独立的版本前缀，在 MySQL 事务内创建草稿、关联任务并置 `succeeded`。重复提交依据任务唯一约束读取已有结果。存储写入成功但事务失败时，独立版本对象留作诊断或后续清理，公开目录只读取成功提交的版本。
4. **发布**。在事务内验证所有者、游戏与版本关联、版本可预览和当前状态。设置版本首次发布时间与当前发布指针。重复发布同一当前版本返回相同结果；对已经发布的历史版本拒绝再次切换并保持当前指针。事务失败时草稿与发布指针维持原状态。
5. **恢复**。租约回收后沿用原 `job_id`。未保存过检查点时从任务持久化输入启动，存在检查点时用原线程 ID 继续。图在结束前持久化结果与产物引用，随后在事务中写入 MySQL 终态。图已结束且业务记录缺失时复用持久化结果补写。数据库提交结果不明时先回读该任务及成功版本。失败保留当前阶段和脱敏原因。

## 文件与检查点

| 位置 | 用途 | 约束 |
| --- | --- | --- |
| `uploads/{user_id}/{asset_id}` | 已校验的用户素材。 | Bucket 私有，API 和 Worker 按权限读取。 |
| `staging/{job_id}/...` | 拟回放或下一图节点所需的候选内容。 | 使用有界文件与不可变引用，避免把附件和完整 HTML 放入检查点。 |
| `games/{game_id}/{version_id}/...` | 游戏清单、入口和封面。 | 不可变版本前缀。只有对象写入且版本事务完成后才允许预览与发布。 |
| `replays/{play_session_id}/{event_id}.json` | 限量、脱敏后的回放附件。 | 诊断记录通过版本和播放会话关联。 |
| Worker 持久卷中的 SQLite | LangGraph 检查点。 | `thread_id = job_id`，保存步骤、计数、错误摘要和引用。配合 MySQL 的任务租约和状态恢复。 |

接口序列化和必填文件见对接契约。 [MVP 接口与游戏包契约](./contracts/mvp.md)
