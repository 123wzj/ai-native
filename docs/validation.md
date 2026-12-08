# MVP 实测记录

| 项目 | 环境与结果 | 证据 |
| --- | --- | --- |
| 后端测试 | Python 3.12、SQLite 和 Moto S3，8 个测试通过。 | 覆盖登录、素材归属、草稿鉴权、远端入口读取、重复发布、校验修复、写入失败、元信息约束失败、检查点恢复及固定版本的浏览器回放。真实模型适配器使用模拟模型响应检查了图文参数和两次独立角色调用。 [测试源文件](../backend/tests/test_arcade.py) |
| 前端构建 | `npm run build` 通过。 | TypeScript 检查与 Vite 生产构建通过。 |
| 浏览器端到端 | Playwright 使用本机 Chrome，1 个完整用例通过。 | 首页三款样例，新用户注册上传图片，创建新任务，预览得分，发布后重新加载游玩，退出后保护路由。后端采用真实 HTTP、真实 Worker 和 Moto S3。 [浏览器测试](../web/tests/e2e/arcade.spec.ts) |
| 真实存储集成 | Ubuntu MySQL 8.4.13、隔离 MinIO 容器及本机 Chrome。注册、上传、LangGraph 处理、预览、发布、首页列表和按版本读取均通过。 | 任务 `d59e903c-4f33-4906-bde9-abed6eccceb4`，发布版本 `f7a4d0e6-8e5e-5486-a636-6121fbdf7849`。测试数据库、用户和临时存储容器在完成后清理。 |
| 数据迁移与私有桶 | Alembic 在真实 MySQL 应用迁移，核对 10 张表及发布版本外键。独立 MinIO 初始化脚本连续执行两次均通过。 | 应用身份的对象写、读、删探测成功。 |
| Compose 空卷启动 | Ubuntu 独立项目 `ai-native-check-d1e6e190` 验收通过。MinIO 服务器和 `mc` 从固定提交编译。后端在容器中从 SHA-256 已核验的 PyPI wheel 缓存安装。 | `storage-init`、`migrate`、`seed` 均退出 `0`。MySQL、MinIO、API 通过健康检查，Worker 和 Web 运行。旧 `mc` 归档返回 HTTP 410 后改用源码。 |
| Compose 浏览器验收 | 从 Windows Chrome 经 SSH 转发访问 Ubuntu 的 Nginx 入口，端到端测试通过。 | 初始三款样例，第三款对应真实生成任务 `d7fe15b0-921c-5ec8-a8b4-03acf3276265`。端到端新建、发布和游玩成功，发布数由 3 增为 4。 |

当前使用 `fixture` 模式验证。`live` 适配器保留真实模型调用路径，真实模型实测需要有效服务凭据。五分钟演示视频属于单独的面试交付记录。

## AI 协作记录

- Codex 按用户选定的技术栈和规格生成实现与用例，保留稳定任务和场景编号。
- 以 pytest、Ruff、TypeScript 构建、Playwright、真实 MySQL 与 MinIO 及空卷 Compose 验收复核结果。关键修正包括将循环外键移至版本表创建后，以及改用固定 `mc` 源码和 Debian headless Chromium。