# AI Novel Studio

面向中文长篇小说的创作工作台，使用 Vue 3 前端、FastAPI 服务和可替换的本地 AI CLI。
项目、章节、版本、批注、AI 候选、锁稿快照和故事记忆由同一服务管理；详细的产品路线
仍见 [`PROJECT-PLAN.md`](PROJECT-PLAN.md)，其中的规划不等于已交付功能。

产品范围与评测边界见 [`docs/PRODUCT_SCOPE.md`](docs/PRODUCT_SCOPE.md) 和
[`docs/QUALITY_RUBRIC.md`](docs/QUALITY_RUBRIC.md)。

## 运行

```bash
pnpm --dir web-vue install --frozen-lockfile
pnpm --dir web-vue build
python3 -m pip install -r requirements-fastapi.txt
PYTHONPATH=src python3 -m ai_novel_studio.fastapi_main \
  --host 127.0.0.1 --port 8131 \
  --data data/novel-studio.json \
  --web-root web-vue/dist
```

web-vue/src is the only maintained frontend source. The generated web-vue/dist
directory is the NAS runtime artifact; the root web/ directory is retained
only for legacy compatibility routes. Run the source-of-truth check before
publishing:

```bash
python3 scripts/check-frontend-source.py
```

启动后打开 `http://127.0.0.1:8131/`。服务会提供 `web-vue/dist/` 中的前端构建产物和 API。
旧标准库服务仍由 `python3 -m ai_novel_studio` 提供，主要用于兼容和历史部署，不是 Vue/FastAPI
工作台的启动入口。

### NAS 启动

生产服务使用 `current` 指向的 `releases/<版本>/`，由 `scripts/nas-runtime.sh` 解析物理路径并核对进程。
首次升级时如还没有 `current`，脚本可识别旧的 `.migration-vue-fastapi-20261002/`。
每个版本包含独立的 `.venv`、Python 代码和 Vue 构建。共享目录 `config/`、`logs/`、`data/`、`run/` 和 `backups/` 位于项目根目录。
服务监听 `127.0.0.1:8131`，使用 PostgreSQL 和统一登录。

```bash
cd /var/services/homes/appuser/project/ai-novel-studio
scripts/nas-start.sh
scripts/nas-status.sh
scripts/nas-stop.sh
```

构建后用 `python3 scripts/stage-nas.py nas 版本号` 上传并校验新版本。该步骤只准备版本目录。
在 NAS 根目录使用 `python3 scripts/nas-release.py releases/版本号` 切换，启动检查失败时回退。
`python3 scripts/nas-release.py previous` 可主动回滚应用代码。管理脚本检查 `/healthz` 及匿名项目 API 返回的 401。
数据库备份和恢复独立于应用回滚。部署说明见 [迁移和回滚手册](docs/MIGRATION-VUE-FASTAPI.md)。

### 语音生成

章节语音通过可配置的 Qwen3-TTS 服务生成。小说服务默认请求
`http://127.0.0.1:7862/synthesize`，当前代码提供 Serena 中文女声音色，最多接收 60,000 字符，
按段落拆分为不超过 360 字符的任务，并以 WAV 分段供工作台播放。可用 `NOVEL_TTS_ENDPOINT` 指定服务地址。
是否有可用的 TTS 进程、模型及其部署位置属于运行环境状态，不能仅由代码确认。

两个本地 AI CLI 会自动从 `PATH` 探测；如服务管理器没有继承交互式 shell 的 PATH，
请设置绝对路径：

```bash
export NOVEL_CODEX_COMMAND="/path/to/codex"
export NOVEL_CLAUDE_COMMAND="/path/to/claude"
export NOVEL_CODEX_MODEL="gpt-5.6-sol"
export NOVEL_CLAUDE_MODEL="opus"
export NOVEL_CLAUDE_EFFORT="max"
export NOVEL_AGENT_TIMEOUT_SECONDS="900"
```

可用接口：

- `GET /healthz`
- `GET /v1/ai/providers`
- `GET /v1/projects`
- `GET /v1/projects/{id}`
- `GET /v1/projects/{id}?view=workspace`（工作台精简响应）
- `GET /v1/projects/{id}/chapters/{chapterId}`
- `POST /v1/projects`
- `PUT /v1/projects/{id}/creative-brief`
- `PUT /v1/projects/{id}/story-bible`
- `GET|PUT /v1/projects/{id}/story-state`
- `GET /v1/projects/{id}/memory-graph`
- `GET /v1/projects/{id}/outline`
- `GET /v1/projects/{id}/outline/templates`
- `POST|PUT /v1/projects/{id}/outline/nodes`（新增/编辑大纲节点）
- `DELETE /v1/projects/{id}/outline/nodes/{nodeId}`
- `PUT /v1/projects/{id}/outline/nodes/{nodeId}/status`
- `PUT /v1/projects/{id}/outline/nodes/{nodeId}/order`
- `POST /v1/projects/{id}/outline/template`
- `GET|POST /v1/projects/{id}/research-sources`
- `PUT /v1/projects/{id}/research-sources/{sourceId}`
- `POST /v1/projects/{id}/chapters`
- `POST /v1/projects/{id}/chapters/{chapterId}/revisions`
- `GET /v1/projects/{id}/chapters/{chapterId}/context`
- `GET /v1/projects/{id}/chapters/{chapterId}/snapshots`
- `GET /v1/projects/{id}/export/markdown` 或 `GET /v1/projects/{id}/export?format=markdown`
- `GET /v1/projects/{id}/export/txt` 或 `GET /v1/projects/{id}/export?format=txt`
- `PUT /v1/projects/{id}/chapters/{chapterId}/notes`（保存正文选区备注）
- `POST /v1/projects/{id}/chapters/{chapterId}/lock`
- `POST /v1/projects/{id}/chapters/{chapterId}/quality-check`
- `POST /v1/projects/{id}/chapters/{chapterId}/tts`
- `POST /v1/projects/{id}/copy`
- `POST /v1/projects/{id}/archive`
- `POST /v1/projects/{id}/unarchive`
- `POST /v1/projects/{id}/ai/generate`
- `POST /v1/projects/{id}/ai/optimize`
- `POST /v1/projects/{id}/ai/accept`
- `POST /v1/projects/{id}/ai/reject`
- `GET /v1/projects/{id}/ai/runs`
- `GET /v1/projects/{id}/ai/reviews?chapterId={chapterId}`
- `GET /v1/projects/{id}/ai/logic-checks?chapterId={chapterId}`
- `GET /v1/projects/{id}/ai/jobs/{jobId}/events`（SSE 实时生成事件）
- `DELETE /v1/projects/{id}`

正文发布导出只包含按章节顺序排列的标题和当前修订正文，使用 UTF-8 下载文件名；项目 ZIP
备份接口仍用于完整项目数据的恢复。格式边界和响应示例见
[`docs/PUBLICATION_EXPORT.md`](docs/PUBLICATION_EXPORT.md)。

AI 生成任务分为 `enrich`、`outline`、`chapter`、`review` 和 `logic_check`。生成结果先作为候选返回，
必须调用 `ai/accept` 才会写入正式项目；放弃候选调用 `ai/reject`。详细配置见
[`docs/AI-INTEGRATION.md`](docs/AI-INTEGRATION.md)。

章节候选还可以通过 `ai/optimize` 执行“审查 → 定向修订 → 再审查”；最多修订两轮，默认一轮、目标分数 85。
优化过程只在候选稿之间流转，最终稿仍待作者接受；高严重度问题会阻止自动通过。

接受后的 AI 审查报告会按章节保存，包含连续性、人物、节奏、规则和语言五项分数、权重以及问题证据；
章节工作区会用雷达图和按低分排序的修订依据展示。旧项目中只有总分的历史报告会保留，但需要重新审查后才能绘制分项雷达图。

`logic_check` 会在正文之后检查物理逻辑、感官逻辑、比喻合理性、因果关系、人物状态、场景连续性、AI 套话
和恐怖氛围是否牺牲逻辑。八项各占 12.5%，总分和 `verdict` 由服务端重算；报告接受后仍不会修改正文，
作者可以按当前或历史报告生成新的章节候选，再人工确认是否保存。校验前端会阻止未保存正文进入 AI 校验。

FastAPI 的 `NovelRuntime` 负责 AI 和语音任务。服务端支持 SSE，Vue 通过轮询获取进度，刷新后凭项目和任务编号重新连接。
NAS 使用单个 Uvicorn 工作进程。`novel.ai_jobs` 记录任务状态和结果，创建任务时清理七天前的快照。
服务中断时正在执行的生成在下次查询时标记为中断，由作者重试。`novel.ai_candidates` 和运行记录在同一事务写入，
可通过 `GET /v1/projects/{id}/ai/runs/{runId}/candidate` 重新读取待确认的候选。接受或拒绝后移除对应待处理记录。
每次保存只更新当前项目，按旧版本号检查冲突。删除显式指定项目，写入失败时恢复内存中的项目。
遇到 Provider 超时、执行失败或格式错误，任务会在服务端延迟后自动重试一次，项目正文仍只在候选被接受后写入。
章节工作区的“版本历史”支持悬浮或点击查看各次修订；历史版本只读预览，复制到编辑器并保存后才会创建新的人工版本。

章节每次修改都会保留不可变版本；锁稿后拒绝正文修改，必须显式解锁后再产生新版本。
这个约束用于保证后续 AI 续写、审校和模型切换都有可追溯输入。
章节候选可携带 `statePatch`；接受正文不会自动提交它。锁稿时，Vue 会明确提交作者确认的状态补丁，后端仍保留旧客户端兼容逻辑。
记忆体状态有查询 API 和独立章节上下文 API；章节、审阅、逻辑检查和批注改写 prompt 会读取已确认的 `storyState`、相关锁稿状态，
并对 `<project_context>` 使用默认 48,000 个 Unicode 字符的严格上限。人物关系图、研究来源、快照及已实现边界见
[`docs/MEMORY_SYSTEM_V1.md`](docs/MEMORY_SYSTEM_V1.md)。
未设置 `NOVEL_DATABASE_URL` 时，项目默认原子写入 `data/novel-studio.json` 并保留 `.bak`；设置该变量后，
FastAPI 服务使用 PostgreSQL，将每个完整项目（正文、版本、批注、故事设定和报告）保存为
`novel.projects.document` 中的一个 JSONB 文档。相同配置也会将 TTS 任务和 WAV 分段存入
`novel.tts_jobs` 与 `novel.tts_segments`。数据库不可用时服务启动失败，不会静默回退到 JSON；迁移前需显式导入并回读校验：

```bash
NOVEL_DATABASE_URL='postgresql://...' python3 scripts/migrate-json-to-postgres.py \
  --source data/novel-studio.json
```

迁移脚本要求源文件非空、目标为空（或与源完全一致），并读取回验；源 JSON 不会被修改。
TTS 迁移也要求目标为空或数据完全一致；音频在 PostgreSQL 中使用 `BYTEA`，需纳入 PG
备份容量评估。
详情见 [`docs/STORAGE_ADAPTERS_T046.md`](docs/STORAGE_ADAPTERS_T046.md)。
项目列表支持 `query`、`archived=true|false` 和
`sort=updated_desc|updated_asc|title_asc|title_desc` 查询参数。
项目响应包含递增 `version`；故事圣经、章节创建和章节修订可提交
`expectedVersion`，过期写入返回 `409 project_version_conflict`。

## 验证

当前已实现和未完成验收项见 [`docs/PRODUCT_SCOPE.md`](docs/PRODUCT_SCOPE.md)。Vue 3 + FastAPI、
共享 PostgreSQL/TTS 存储、统一登录、备份和回滚流程见 [`docs/MIGRATION-VUE-FASTAPI.md`](docs/MIGRATION-VUE-FASTAPI.md)。
认证开关、数据库是否配置、前端构建版本和 TTS 可用性都必须从目标运行环境单独核验。

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
