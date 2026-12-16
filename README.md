# NAS 应用源码合集

这里收录了 14 个项目的源码、测试和部署示例。各目录可以单独浏览。部署前请先查阅对应项目的说明，准备自己的账号、数据库和服务地址。

| 项目 | 主要内容 |
| --- | --- |
| [AI 小说工作室](ai-novel-studio/) | 故事设定、章节创作、审查与朗读，含 FastAPI 和 Vue 源码 |
| [资源排期与甘特图](resource-planning-gantt/) | 组织、项目、人员排期和甘特图 |
| [AI 任务中台](nas-ai-task-hub/) | 模型调用、任务队列、网关及新闻应用 |
| [共享基础设施](platform-infra/) | PostgreSQL、Redis、共享客户端与迁移脚本 |
| [灵感工作台](idea-workbench/) | 灵感收集、评审和交付跟踪 |
| [AI 换脸工作室](ai-face-swap-studio/) | 前端、后端与任务执行器 |
| [图片压缩](image-shrinker/) | 浏览器内图片处理 |
| [网络打印](print-service/) | 打印服务及命令行工具 |
| [千问语音合成](qwen3-tts/) | 语音合成服务和部署脚本 |
| [Logto 部署](logto/) | 统一登录服务的 Compose 配置模板 |
| [语音实验室](tts-lab/) | 语音引擎适配、认证代理与启停脚本 |
| [API 开发工具](api-studio-devtools/) | 浏览器开发者工具扩展 |
| [Codex 移动端](codex-mobile/) | 手机端界面和服务适配 |
| [本地模型中台](local-ai-model-hub/) | 模型登记、运行环境、调度与测试 |

## 部署说明

- 域名 `example.com`、地址 `192.0.2.10` 和账号 `appuser` 仅用于示例。请根据自己的网络和系统环境修改。实际环境文件、业务记录、模型权重、运维记录和构建产物未随源码发布。
- 甘特图需在启动前设置 `DATABASE_URL`、`SECRET_KEY` 和 `ADMIN_INITIAL_PASSWORD`。启用配套 MySQL 时还需配置 `MYSQL_PASSWORD` 和 `MYSQL_ROOT_PASSWORD`。请使用独立生成的值。新成员需由管理员设置登录密码。
- 换脸项目的 PostgreSQL 示例使用 `POSTGRES_PASSWORD`，放入数据库连接串时请使用适合 URL 的值。共享基础设施和 Logto 的 `.env.example` 中的密码留空，部署时请填写。
- 小说前端使用 `ai-novel-studio/web-vue` 源码构建。语音和登录项目需要另外安装相应的第三方引擎或服务。AI 任务中台使用的外部二进制文件需按各自的构建说明准备。
- 这些文件用于阅读源码和配置开发环境。公开版本未进行完整生产部署测试。
