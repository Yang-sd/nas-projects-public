# NAS 共享业务基础设施

这里是 NAS 业务项目共用的基础设施定义。业务项目不再各自启动 PostgreSQL、MySQL、SQLite 或 Redis 容器；统一连接到这套专用的业务 PG/Redis。Synology 自带的 Redis socket 和系统 PostgreSQL 仍属于系统组件，不纳入业务项目，避免相互影响。

## 边界

- PostgreSQL 16：一个实例、一个业务数据库，按 schema 隔离项目数据。
- Redis 7.4：一个实例，按 key 前缀和 stream 名称隔离缓存、限流和队列。
- 文件、模型、上传内容继续放在 NAS 文件卷，不把大文件塞进 PG/Redis。
- 当前没有 RabbitMQ/Kafka/NATS 使用场景；消息队列统一使用 Redis Streams/List，避免再常驻一套 broker。

## 启动

```sh
cp .env.example .env
# 生成并填写随机密码后再启动
docker compose --env-file .env up -d
docker compose ps
```

默认只绑定 NAS 本机回环地址；宿主机管理端口使用 `55432`（PG）和 `56379`（Redis），避开 NAS 系统可能已占用的 `5432/6379`。公网入口仍由现有 Cloudflare Tunnel/反向代理提供。`platform_internal` 是供业务 compose 加入的外部 Docker 网络，业务容器通过 `nas-platform-postgres` 和 `nas-platform-redis` 访问服务。

## 数据隔离

| 项目 | PostgreSQL schema | Redis 前缀/stream |
| --- | --- | --- |
| 统一账号中心 | `account_center` | `account:` |
| Gantt | `gantt` | `gantt:` |
| 全球新闻 | `news` | `news:` / `news:stream:*` |
| AI Hub Worker | `ai_hub` | `ai_hub:` / `ai_hub:stream:*` |
| AI 换脸 | `face_swap` | `face_swap:` |
| AI 小说 | `novel` | `novel:` |
| 本地多模型中台 | `model_hub` | `model_hub:` |
| Ideas | `ideas` | `ideas:` |

迁移前必须对源库执行只读备份和完整性校验。迁移脚本只新增目标数据，不会删除或覆盖源 SQLite/MySQL 文件；切换完成并经过回归测试后，旧库至少保留一个完整备份周期。

## 生产切换前置条件

当前 `appuser` SSH 用户不能访问 Docker socket，也没有 NAS PostgreSQL 管理权限。因此本仓库可以先提交编排、连接契约和校验脚本，但不能冒充完成生产迁移。管理员需要提供：

1. 共享 PG 的地址、数据库、用户名和密码（或允许执行初始化 SQL）。
2. 共享 Redis 的地址、端口和密码。
3. Container Manager/Docker 重启权限。

拿到这些凭据后，按 `docs/CUTOVER.md` 执行逐项目迁移、行数校验、回归测试和灰度切换。
