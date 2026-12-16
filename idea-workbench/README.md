# 想法台 · Idea Desk

一个由 NAS 持久化的个人想法工作台，用来接住灵感、筛选方向、记录最小实验，并把想法推进到完成。

线上地址：<https://ideas.example.com/#/all>

## 打开

不需要安装第三方依赖。建议使用内置服务运行，因为它同时提供网页和数据 API：

```bash
python3 server.py
```

然后访问 <http://localhost:8124/#/all>。

公网 NAS 部署默认启用 Gantt 统一账号中心：未登录请求会跳转到
`https://gantt.example.com/sso/login`，登录后的 HttpOnly `exampleuser_session` 在本项目和
其他已接入子域共享。健康检查 `/healthz` 保持匿名。`IDEA_DESK_REQUIRE_AUTH` 和 Basic Auth
变量仅保留给离线/兼容部署。
部署环境优先使用 `IDEA_DESK_PASSWORD_FILE` 和 `IDEA_DESK_SMTP_PASSWORD_FILE`
从只读 Secret 文件取值；文件配置会覆盖兼容期内保留的环境变量值。

只用 `python3 -m http.server` 也能查看静态页面，但不会提供数据 API，保存时会退回浏览器本地缓存。

## Docker 部署

```bash
docker compose up -d --build
```

Compose/NAS 默认打开 `IDEA_DESK_UNIFIED_AUTH_ENABLED`，并通过
`IDEA_DESK_UNIFIED_AUTH_URL` 校验 Gantt 会话。离线部署可将该开关显式设为 `false`；`.env`
仍不得提交。

容器监听宿主机 `127.0.0.1:8184`，适合由 NAS 上的 Cloudflare Tunnel 或反向代理接入。健康检查地址是 `/healthz`。

## 每周自动复盘

Docker Compose 默认启用 NAS 内的周报定时器，不依赖浏览器保持打开。任务固定在每周一 `09:00`（`Asia/Shanghai`）运行，统计区间为上周一 `00:00`（含）到本周一 `00:00`（不含）。报告汇总新增、更新和完成的想法，完成及进行中的节点，并列出进行中项目的当前阶段、当前节点、进度和持续时间。

自动报告保存在 `data/state.json` 的 `weeklyReports` 中，滚动保留最近 52 周，并和页面上原有的手动复盘内容同时展示。容器重启不会丢失报告；同一统计周只会保存一份自动报告。

邮件是可选能力。复制 `.env.example` 为 `.env` 后，可按邮件服务商要求填写 `IDEA_DESK_SMTP_*` 和 `IDEA_DESK_WEEKLY_RECIPIENTS`。`IDEA_DESK_SMTP_SECURITY=starttls` 通常使用端口 `587`，`ssl` 通常使用端口 `465`；`plain` 只能用于受限的 NAS 内部中继。需要认证的服务必须同时填写用户名和密码（通常是邮箱授权码而非登录密码）；默认的主机、发件人、收件人和凭据均为空，因此只生成报告，不会连接 SMTP 或发送邮件。

无需发送邮件即可检查定时器状态：

```bash
curl -fsS http://127.0.0.1:8184/api/weekly-automation | python3 -m json.tool
```

默认配置应显示 `enabled: true`、`configured: false`，并返回 `timezone`、`schedule` 和 `nextRunAt`，响应只包含配置状态，不包含 SMTP 用户名或密码。项目没有提供公开的“立即发送”接口，避免在默认无登录部署下被滥用。

## 数据存储

- 正常运行时，网页通过同源 `/api/state` API 将完整状态保存到 NAS 项目目录的 `data/state.json`。
- 每次覆盖状态前会在 `data/backups` 自动保留上一修订，滚动保存最近 25 份。
- 项目资料和节点截图通过 `/api/uploads` 上传到 NAS 的 `data/uploads`，状态文件只记录文件元数据和地址。
- NAS 备份需要完整备份 `data` 目录；网页导出的 JSON 不包含上传文件的二进制内容。
- Docker Compose 通过 `./data:/app/data` 持久化数据，重建容器不会删除数据。
- 浏览器仍保留一份本地缓存，用于 NAS 暂时不可用时继续使用；NAS 恢复后下一次保存会重新同步。
- 首次打开新部署时，如果 NAS 尚无状态文件，网页会自动把当前浏览器里的旧数据迁移到 NAS。
- 公网 Docker/NAS 部署使用统一账号中心；仅 `/healthz` 保持匿名可用，便于容器和 Tunnel 健康检查。
- 浏览器整包保存使用状态修订和 `If-Match`，与 AI 节点 PATCH 冲突时返回 409，不再静默覆盖较新的 NAS 数据。
- 静态服务器只开放首页、CSS、JS 和受控 `/uploads/<id>`；源码、`data` 和目录列表均不可通过公网读取。

NAS 账号、目录规范、凭据读取、部署命令和 Cloudflare Tunnel 配置见 [`docs/NAS_DEPLOYMENT.md`](docs/NAS_DEPLOYMENT.md)。这份文档可以作为其他项目部署到同一台 NAS 的参考。

## 已包含

- 想法收件箱，以及“准备尝试 / 以后再说 / 已完成”状态队列
- 当前专注：一次只突出一个准备尝试的想法
- 兴趣、价值、易验证三项评分和验证优先级
- 问题、目标用户、最小版本、下一步动作、完成线
- 项目级多文件资料区，支持 PRD、设计文档、图片、表格、演示文稿和 ZIP
- 单项目 AI 上下文地址，包含资料下载链接、节点进度和节点更新接口
- 项目级 AI 着重注意事项，以及可启用多个版本化 Skill；Skill 以声明式指令、调用条件、能力和工具权限提供给 Agent Host
- 可无限嵌套的项目节点树、同层级即时拖动排序、自动连续编号、批量录入、节点状态和截图附件
- 48 小时最小实验的目标、状态和结果记录
- 搜索、标签筛选、排序、本周复盘视图
- 每周一由 NAS 自动生成复盘报告，可选通过 SMTP 发送邮件通知
- 可调用 NAS 内部 Qwen3 4B，为周报生成成果、风险、趋势和下周唯一重点；失败时自动退回统计周报
- Ideas 2.0 研发驾驶舱，汇总项目、当前阶段、节点进度与准备度
- 项目详情的阶段导航和准备度检查预览
- 项目详情内置治理工作台，支持建议确认、Profile 历史、Preflight、资料、流程能力和审计
- NAS 自动保存，支持 JSON 导入和导出
- 状态修订冲突检测、滚动备份、静态资源白名单和可选整站认证
- 桌面端三栏布局和移动端菜单

## 发布兼容基线

`GET /api/release` 返回当前发布基线、可接受的旧状态 Schema、兼容窗口截止日和
Ideas 2.0 读写 Feature Flag。默认两个开关均关闭；只有验证 v2 读取路径兼容生产数据后
才启用 `IDEA_DESK_V2_READ_MODELS_ENABLED`，写路径还必须额外启用
`IDEA_DESK_V2_WRITE_MODELS_ENABLED`。基线清单见
[`docs/PHASE0_RELEASE_BASELINE.json`](docs/PHASE0_RELEASE_BASELINE.json)。

Phase 2 的暗发布 API 使用 `X-Workspace-Id` 执行 Workspace 边界检查：

```text
GET  /api/v2/features/{featureId}/context
GET  /api/v2/features/{featureId}/context/sources
POST /api/v2/features/{featureId}/briefs
GET  /api/v2/features/{featureId}/briefs
GET  /api/v2/features/{featureId}/briefs/{briefId}
```

Brief 写入必须携带 `Idempotency-Key` 和当前 `contextHash`。规范化 Context 与 Brief
Schema 位于 `schemas/`；不可变快照、来源修订和 Brief 历史原子保存到
`data/v2-context.json`。默认 Feature Flag 关闭，因此不会改变现有 v1 数据路径。

完整 V2 路径、Workspace/认证、幂等键、`X-Request-Id`、Agent Report、异步 Job
和 Visual Review 契约见 `schemas/openapi-v2.yaml`。对应请求体由
`schemas/agent-report-v1.schema.json` 与 `schemas/visual-review-v1.schema.json` 固化。

数据的权威副本保存在 NAS；浏览器 `localStorage` 只作为离线兜底缓存。

## 项目 AI 指令与 Skill

项目详情页的“AI 着重注意”会按行保存项目约束，AI Context 返回时将其标记为最高优先级。项目 Skill 可以填写名称、调用条件、执行指令、能力和工具权限，并单独启用或停用。

`GET /api/ideas/{id}/context` 返回 `aiGuidance`；其中启用的 Skill 会进入 `skills`，并带有 `version`、`capabilities`、`toolPermissions` 和 `instructions`。这是一份声明式执行契约：Ideas 负责保存、筛选和提供上下文，真正的文件修改、测试、网络访问等动作必须由外部 Agent Host 根据工具白名单执行，项目数据不会直接执行任意代码。

## 项目治理

每个项目详情页右上角提供“项目治理”入口，地址格式为
`/governance.html?ideaId=<idea-id>`。工作台直接读取当前 Idea 的问题、目标用户、
最小版本、完成线、资料和节点进度，并生成待确认的 Product/Design Profile 与项目记忆建议。

治理流程包含建议确认或拒绝、Profile Revision 对比、Preflight 检查及 Override、
项目上下文分析、开发 Brief、资料映射、流程能力和审计记录。集成模式不会提供删除
Feature 或独立垃圾箱，返回按钮始终回到对应项目详情。

治理数据保存在对应 Idea 的 `governance` 字段中，与项目一起原子写入
`data/state.json`，并进入已有的状态修订、冲突检测和 NAS 备份流程。首次进入会执行
幂等初始化；刷新或重复打开不会重复创建相同建议。

## 验证

```bash
python3 -m unittest discover -s tests -v
python3 -m py_compile server.py
python3 scripts/quality_gate.py
```

Ideas 2.0 迁移前可用 `scripts/audit_state.py` 固化状态哈希、想法与节点数量、附件、
当前节点和 `focusId`，恢复演练流程见 [`docs/PHASE0_BASELINE.md`](docs/PHASE0_BASELINE.md)。
性能、指标、安全扫描、供应链和 RPO/RTO 门禁见
[`docs/PHASE7_OPERATIONS.md`](docs/PHASE7_OPERATIONS.md)。

部署前还应执行 `git diff --check`，并在 1440×900、1024×768、390×844 三种视口检查驾驶舱和项目详情。
