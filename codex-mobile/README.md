# Codex Mobile

React 19 + Vite + TypeScript PWA 原型，用于在手机、平板或桌面浏览器中切换 Mac 与 Synology NAS 的 Codex 工作区。

## 启动

```bash
pnpm install
pnpm dev
```

生产构建：

```bash
pnpm build
pnpm preview
```

## Synology NAS 部署

当前 NAS 实例部署在 `http://192.0.2.10:4173/`，代码目录为
`/var/services/homes/appuser/project/codex-mobile`。NAS 使用 Node 20 和系统
Codex 自有 SQLite 状态库的 `sqlite3` 兼容层（不是移动端业务数据库）。公网入口使用 Gantt 统一账号的 HttpOnly 会话保护；登录后手机
可以读取 NAS 会话并续接运行。启用统一鉴权后，公网域名、局域网和 NAS 直连入口
都必须先登录；健康探针保持匿名。桥接令牌可在登录后作为额外的写入凭据。

手机和外网访问请使用：`https://codex.example.com/`。`192.0.2.10:4173` 仅作为
NAS 局域网入口，仍受统一登录保护。

公网 `codex.example.com` 已接入 Gantt 统一账号中心。页面、能力接口和桥接写入都会
校验共享 HttpOnly `exampleuser_session`；未登录浏览器会跳转到统一登录页，健康探针保持
匿名。Codex Mobile 不再维护独立的账号或密码。

部署自检可访问 `https://codex.example.com/healthz`；它只返回服务状态，不代表某台
主机一定可执行任务。页面会在本次探活或真实会话索引确认后才启用发送按钮，缓存状态
不会直接触发远程运行。

Codex 和 Claude CLI 任务默认最多运行 15 分钟，网页不会因为固定等待时间自动停止任务。
运行中的任务可以随时点击“停止运行”；服务端上限可通过 `CODEX_MOBILE_RUN_TIMEOUT_MS`
（毫秒）覆盖。

```bash
cd /var/services/homes/appuser/project/codex-mobile
./deploy/nas-start.sh
./deploy/nas-stop.sh
```

## 当前原型包含

- Mac 与 NAS 双设备切换、实时探活、在线/离线发送保护；探针链路失败会标记为“不可达”，不会误报为主机休眠
- 按设备过滤的项目、分支和会话列表
- Mac 本机 Codex 主数据库中的完整历史（会话数量随主机实时变化），并优先使用 `session_index.jsonl` 中的桌面自定义会话名；NAS 通过 SSH 读取远端 Codex index/rollout（当前可读到真实线程）。这里的 SQLite 仅是 Codex 官方会话索引，移动端不创建、不替代、不直接暴露它；业务队列和运行记录统一由 NAS AI Task Hub 中间件负责，并可落到共享 PostgreSQL `ai_hub` schema。首次进入先读取轻量会话索引，完整 rollout 在后台补齐；在 Mac 本机开发桥接中两端都支持受控 resume/send；NAS 部署只有 NAS 端开放，Mac 端需先接入 Host Agent/会话中继
- 项目名称来自 Codex 桌面端的全局项目清单，并按 workspace/remote path 归属会话；不会再把 `cwd` 的最后一级目录误当成项目名
- 消息历史、流式运行预览、取消运行与复制回复
- 从主机 capabilities 动态展示模型和 reasoning effort；NAS Codex 只列出 Codex 配置模型、别名和明确加入 `CODEX_MOBILE_NAS_MODEL_IDS` 的模型。项目 `.env` 中的 `OLLAMA_MODEL` 属于 NAS AI Task Hub，不会自动冒充 Codex 模型；CC Switch `model_pricing` 目录只补充显示名称，不会据此开放模型
- 模型选择使用稳定的真实 ID（例如 `gpt-5.6-terra`），界面显示与 Codex Desktop 一致的短标签；推理强度在界面显示中文，发送时仍传递 `low/medium/high/ultra`。只有确认 Codex provider 实际支持后，才应把 Ollama 或其它模型加入显式 allowlist
- 运行设置按钮可切换设备、模型和推理强度，并按设备记住选择；设置对下一次运行生效，不会改写主机全局 `config.toml`
- 纸夹按钮支持多选文本/代码附件（单文件最多 128 KB，发送内容总上限 18,000 字符），附件会在浏览器侧作为带边界的参考资料拼入 prompt，不上传二进制文件
- `localStorage` 持久化，刷新页面后保留新增消息
- 移动端抽屉导航、平板上下文抽屉、桌面三栏工作区

开发模式默认启用同源本地桥接：Vite middleware 会探测 Mac `127.0.0.1:15721/health`、NAS `8190/readyz`，服务端错误会有限重试，拒绝连接或超时不会重复等待，并读取经过长度限制的本机 session 元数据和消息历史。Mac 会话可通过本机 Codex CLI 的 `codex exec resume` 受控续接；NAS 会通过本机已配置的 `example-nas` SSH 目标读取远端 SQLite/rollout，并受控调用远端 Codex CLI 续接。NAS 部署默认 `CODEX_MOBILE_MAC_LOCAL_BRIDGE=0`，不会把 NAS 数据库当成 Mac；两端都只接受 SQLite 中已有的 Codex UUID、使用会话记录的 cwd，并限制 prompt 大小。桥接不可用时会保留缓存并明确标记历史不可用，不会把缓存误报为实时快照。

本地桥接的写入在统一鉴权启用时要求当前请求已通过 Gantt 统一账号会话；未启用统一
鉴权的开发实例才回退到 loopback 检查。NAS 部署不会把 NAS 自己的 SQLite 冒充为 Mac 会话；Mac 需要真实
Host Agent/会话中继接入后才会开放读取和续接。Mac 关机时仍可切换到 NAS；Mac 的
Host Agent 恢复后再继续 Mac 会话。不要把 Provider key、ChatGPT Cookie、`X-Agent-Token`
或完整 JSONL/SQLite 文件放进前端。

已确认的主机能力来源：

- Mac：`~/.codex/config.toml`，当前模型 `gpt-5.6-sol`，reasoning `ultra`
- NAS Codex：NAS 项目的 `.env` 中 CC Switch 配置当前为 `gpt-5.6-sol`，reasoning `low/medium/high/ultra`；`OLLAMA_MODEL` 仅供 NAS AI Task Hub 使用，不会自动出现在 Codex 菜单。可通过 `CODEX_MOBILE_NAS_MODEL_IDS` 显式增加已确认可用的 Codex 模型，定价目录只用于显示标签

Claude Code 会话独立读取 NAS 账号 `~/.claude/projects` 下的 JSONL 历史，可在应用中选择 Claude provider、切换 allowlist 中的模型并续接会话。归档状态由 bridge 单独记录；删除会删除匹配的会话 transcript 和归档元数据，不会清理其它 Claude 数据。NAS 部署的 Claude CLI 路径、模型列表、默认模型和允许访问的工作区根目录可通过 `CODEX_MOBILE_NAS_CLAUDE_*` 环境变量配置；模板见 `deploy/nas.env.example`。

NAS 上的 Codex/Claude bridge 以 `appuser` 用户运行，只接受 `/var/services/homes/appuser/project` 下的会话工作目录，并解析真实路径拒绝越界符号链接。Synology 当前禁用了非特权 user namespace，Codex `workspace-write` 沙箱启动失败，因此 Codex 使用 `danger-full-access` 加无等待审批策略；Claude 使用非交互的 `bypassPermissions`。两者可执行项目编辑、删除和普通 shell 命令，但这不是文件系统隔离，命令实际拥有 `appuser` 用户能访问的全部权限。此权限不会开放 `sudo` 或 Docker socket；需要 Docker daemon 的容器发布仍需管理员配置受限的部署入口，不能把 Docker socket 直接交给模型。

## 接入真实移动网关

设置 `VITE_MOBILE_GATEWAY_URL` 后，`src/adapter.ts` 会自动切换为 `GatewayCodexAdapter`：

```bash
VITE_MOBILE_GATEWAY_URL=https://relay.example.com pnpm dev
```

浏览器与网关之间使用 HttpOnly 会话 Cookie；Mac/NAS 的 Host Agent token 和 Provider key 只能保存在网关或主机 Secret 中。

网关提供以下最小契约：

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| `GET` | `/mobile/state` | 返回 `AppState`（设备、项目、线程、消息） |
| `GET` | `/mobile/capabilities?deviceId=nas` | 返回 `DeviceCapabilities` |
| `GET` | `/mobile/devices/:id/health` | 探活设备并返回延迟/状态来源 |
| `GET` | `/mobile/sessions?deviceId=nas&provider=claude` | 返回经过脱敏的提供方会话/项目快照；每个会话应返回 `provider`、`bucket` 和真实模型元数据 |
| `POST` | `/mobile/sessions` | 可选：创建会话；若未实现，客户端仅创建本地草稿，首条消息成功后再绑定真实会话 ID |
| `POST` | `/mobile/messages` | 接收设备、线程、prompt、model、reasoning 和可选附件元数据；可返回 JSON 或 SSE |
| `POST` | `/mobile/runs/cancel` | 取消指定 `runId` |
| `POST` | `/mobile/sessions/archive` | 归档或恢复活动/归档状态；body 必须包含 `deviceId`、`threadId`、`provider`、`archived` |
| `POST` | `/mobile/sessions/trash` | 移入或恢复废纸篓；body 必须包含 `deviceId`、`threadId`、`provider`、`trashed` |
| `POST` | `/mobile/sessions/preferences` | 保存该会话下一次运行的 `model` 与 `reasoning`；服务端按提供方能力 allowlist 校验 |
| `POST` | `/mobile/sessions/delete` | 永久删除；服务端必须要求会话已在废纸篓且当前未运行 |
| `PUT` | `/mobile/state` | 可选的状态同步接口 |

此表定义 Gateway adapter 需要的路由；生命周期写入的请求体、成功响应和并发/权限规则见 [Gateway API 契约](docs/GATEWAY_API.md)。这不代表当前公网 Gateway 已实现这些接口。当前仓库没有 Gateway 服务端；NAS 部署实际使用同源 `/__codex_mobile/*` bridge。Gateway 模式的会话生命周期写入、逐会话模型保存以及并发运行状态必须在服务端完成并通过真实 NAS 验收，前端收到 `404/405` 或 `4xx` 时会显示失败，不应把本地状态伪装成持久化成功。

SSE 事件可以使用 `data: {"text":"..."}` 或 `data: {"delta":"..."}`，结束时发送 `data: [DONE]`；最终消息也可以通过 `data: {"message":{...}}` 返回。移动端会自动处理两种响应。

推荐网关内部把 NAS 请求转发到现有 `nas-ai-task-hub` 的 `/v1/jobs`，把 Mac 请求转发给 Mac Host Agent。设备离线时应返回 `409` 或 `503`，移动端会保留历史并暂停发送。开发桥接的 NAS 读取/续接依赖本机 SSH 配置中的 `example-nas` 主机别名；正式跨公网使用仍应部署带认证的移动网关或主机 Agent。

界面只依赖 `src/types.ts` 中的 `CodexAdapter` 接口，后续可以替换 Host Agent 而不改 UI。不要把 `X-Agent-Token`、OpenAI API key 或 ChatGPT Cookie 放进前端包。

## 设备部署顺序

1. 先在 NAS 上启动移动网关和 `nas-ai-task-hub`，确认手机可以访问 HTTPS 中继。
2. Mac 上安装 Host Agent（launchd），Mac 关机时让网关将状态标记为 `sleeping`，不要把任务静默转移到另一台机器。
3. 手机通过二维码完成设备配对；网关向页面返回每台设备自己的模型和 reasoning 选项。
4. 当前 Mac 本机开发桥接与 NAS 端分别具备受控 resume/send；NAS 公网部署要操作 Mac，需先把同样的能力放进带认证的 Mac Host Agent/移动网关。
5. 真实流式运行稳定后，再打包为 Capacitor/React Native 原生应用并加入推送。
