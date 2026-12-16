# Qwen3-TTS NAS Shared Service

此目录的 NAS 部署使用群晖 x86_64 CPU 上的 PyTorch，不依赖 Mac 常开，也不调用 DashScope 或 Hugging Face 推理 API。公网入口预留为 `https://qwen3-tts.example.com`，容器端口只绑定 NAS 回环地址，由 NAS 上的 Cloudflare Tunnel/反向代理转发。

## 模型与资源

页面提供 `0.6B CustomVoice` 和 `1.7B CustomVoice` 切换。容器首次启动会从 Hugging Face 下载这两个模型及共用 tokenizer 到持久化模型目录；下载完成后设为离线模式。两个权重不会同时常驻内存，模型切换时释放旧模型。NAS 有 32 GB 内存，但为其他服务保留资源，容器上限设为 24 GB、推理线程设为 2。example-nas 没有适合此任务的 GPU，CPU 合成会明显慢于 Mac Apple Silicon，1.7B 尤其如此。

## 数据

- WAV 音频保存在 NAS 的 `TTS_DATA_ROOT/audio` 目录。
- PostgreSQL 保存生成文本、模型、音色、语言、时长、时间和 NAS 音频相对路径。
- PostgreSQL 连接通过 `TTS_DATABASE_URL` 指向平台共享数据库的 `tts_service` schema；留空时用持久化 SQLite，以便 PG 尚未配置时 demo 仍可运行。
- WAV 不存为 PG 大对象或 BYTEA，避免把大文件塞进共享业务数据库。PG 里的记录和 NAS 音频目录需要一起备份。

## NAS 部署

将目录部署到 `/var/services/homes/appuser/project/qwen3-tts`，并在 NAS 上创建持久化目录 `/volume1/docker/qwen3-tts/data`。部署用户需要能运行 Container Manager 的 Docker Compose 命令。复制并编辑 NAS 上的环境文件：

```sh
cp .env.nas.example .env.nas
```

将 `TTS_DATABASE_URL` 配置为平台 PG 的 `tts_service` schema DSN。部署用户需要该 schema 的建表权限。不要使用群晖系统自带 PostgreSQL 的 `5432` 端口；应使用 `nas-platform-internal` 网络中的 `nas-platform-postgres:5432` 和平台服务账号。若共享 PG 暂未运行，先让 `TTS_DATABASE_URL` 为空，历史会保存在 `/volume1/docker/qwen3-tts/data/application/history.sqlite3`。

在 NAS 项目目录执行：

```sh
docker compose --env-file .env.nas -f compose.nas.yaml up -d --build
docker compose --env-file .env.nas -f compose.nas.yaml logs -f qwen3-tts
```

容器首次启动会下载模型文件，期间健康检查保持启动状态。检查：

```sh
curl http://127.0.0.1:7862/healthz
```

若 Compose 提示 `nas-platform-internal` 网络不存在，先启动共享基础设施项目。为减少重启耗时，完成首次模型下载后不要删除 `TTS_MODEL_ROOT` 对应目录。

## 域名

在 NAS 当前使用的 Tunnel/反向代理配置中，将 `qwen3-tts.example.com` 的 origin 指向 `http://127.0.0.1:7862`，TLS 由 Tunnel/代理终止，不要把 7862 直接开放到公网。此 demo 对公网免密开放；任何人都可以提交合成任务并消耗 NAS CPU。部署后需确认统一登录代理没有覆盖此主机名。

## Demo 与 API

- 页面：`https://qwen3-tts.example.com/`
- 健康检查：`GET /healthz`
- 模型：`GET /api/models`
- 音色和语言：`GET /api/voices`
- 创建记录：`POST /api/synthesize`，JSON 字段包括 `text`、`model`（`0.6B`/`1.7B`）、`speaker` 或 `voice`、`language` 和可选 `instruct`。响应含记录 ID 和音频 URL。
- 历史：`GET /api/history?limit=50&offset=0`
- 获取音频：`GET /api/history/{id}/audio`
- 删除历史及音频：`DELETE /api/history/{id}`
- WAV 兼容接口：`POST /synthesize`，接受 `text`、`voice` 或 `speaker`、`language`、`speed`，返回 `audio/wav`。适合已有 TTS HTTP 客户端直接替换 endpoint。

其他项目可以设置：

```sh
NOVEL_TTS_ENDPOINT=https://qwen3-tts.example.com
```

局域网容器之间如能访问 NAS 的回环发布端口，也可以使用 NAS 地址和端口。不要在业务项目里再启动自己的 Qwen 模型。

## 当前部署状态

部署文件已准备，但当前 NAS 部署用户的 Docker socket 不可访问，且共享 PG 平台端口 `55432` 未监听。容器构建/启动、公网 Tunnel 改路由和关闭旧 Mac 服务需要在 NAS Container Manager/Docker 权限及共享 PG/Tunnel 配置可用后完成并验证；在完成这些检查前，不能把旧公网域名当作 NAS 已上线。
