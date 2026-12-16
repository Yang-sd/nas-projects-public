# 中间件统一决策

| 能力 | 统一实现 | 现状 | 处理 |
| --- | --- | --- | --- |
| 关系数据库 | PostgreSQL 16 | Gantt MySQL；新闻、AI Hub、账号中心、换脸 SQLite | 统一 PG，schema 隔离；迁移前保留源库 |
| 缓存/限流 | 共享 Redis 7.4 | 新闻有独立 Redis profile；系统有多个私有 Redis socket | 业务统一 Redis，key 前缀隔离；系统私有 Redis 不动 |
| 消息队列 | Redis Streams/List | 目前只有新闻 Redis 队列和 AI Hub 内存/SQLite 队列 | 不增加 RabbitMQ/Kafka；统一 Redis Streams，按项目 stream 隔离 |
| AI 模型路由 | AI Hub + cc-switch + Ollama | 已有一套新闻/代理/本地模型链路 | 作为唯一 AI 调度中台，项目通过 HTTP API 使用 |
| 文件/对象存储 | NAS 文件卷 | 上传、模型、输出均为本地目录 | 保持文件卷，避免额外 MinIO 常驻内存；未来需要 S3 时再统一引入 |
| 外网入口 | Cloudflared | 多域名 Tunnel 配置 | 保持现有 Tunnel，不为每个项目再起代理 |
| 日志 | Docker json-file + NAS logs | 各 compose 有重复滚动配置 | 统一保留 Docker 日志驱动，业务日志按项目目录汇总 |

不应合并的组件：Synology 系统 PostgreSQL/Redis socket、mihomo 缓存库、Codex 自身状态库。这些由系统或第三方软件私有管理，强行接入业务 PG 会增加故障半径，不能达到“减重”的目标。
