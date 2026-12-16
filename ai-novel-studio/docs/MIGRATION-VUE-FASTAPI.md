# Vue 3 + FastAPI 迁移与回滚手册

本文描述 Vue/FastAPI、共享 PostgreSQL 与 NAS 统一登录的构建、部署和回滚要求。
以下路径选择来自当前管理脚本；它不能证明 NAS 正在运行的进程、构建哈希或数据源。部署前先核验目标环境，切换前必须完成备份、迁移校验和匿名访问拦截验证。

## 生产发布与回滚

从源码工作区构建 Vue 并运行检查。`python3 scripts/stage-nas.py nas 版本号` 将代码、测试、前端及校验清单上传至 `releases/版本号/`。脚本复制现有虚拟环境，依赖有变化时需先在新目录验证依赖。SSH 也可使用 `nas-tailscale`。

在 NAS 项目根目录运行 `scripts/nas-status.sh` 核对当前版本，确认没有正在调用的模型和语音任务，并备份 PostgreSQL 中的 `novel` 数据。`python3 scripts/nas-release.py releases/版本号` 在文件锁内切换 `current` 和 `previous`，检查进程、健康状态和匿名项目 API。失败时自动恢复旧进程。主动回滚使用 `python3 scripts/nas-release.py previous`。回滚不会恢复数据库快照。

`config/novel.env`、`logs/`、`run/`、`data/`、`backups/` 与具体版本无关。线上服务只开启一个写入进程，监听 `127.0.0.1:8131`，统一登录必需。备份范围包含 `projects`、`tts_jobs`、`tts_segments`、`ai_jobs` 和 `ai_candidates`。以下 JSON 导入步骤仅用于初次迁移。

## 不可变的正式数据边界

上线前必须确认以下路径（以 NAS 实际项目根目录为准）：

```text
data/novel-studio.json       # JSON 仓储启用时的项目数据文件
data/novel-studio.json.bak   # JSON 仓储最近一次原子写入前的副本
data/tts/                    # 文件型 TTS artifact（若使用文件型 TTS 存储）
$NOVEL_TTS_OUTPUT_DIR        # TTS 服务生成/传输期间使用的临时输出目录
```

当设置 `NOVEL_DATABASE_URL` 后，小说服务把项目文档保存在 PostgreSQL `novel.projects` JSONB 表中，
TTS job 和 WAV 段分别使用 `novel.tts_jobs` 与 `novel.tts_segments`。未设置该变量时，项目使用 JSON 仓储，
TTS artifact 使用文件仓储。迁移脚本不会改写 JSON 源文件。`data/tts` 及临时 TTS 输出不在项目 JSON 内，
不能只备份 JSON 就认为音频已备份。
项目 `/v1/projects/{id}/backup` ZIP 只包含 `project.json`，不包含 TTS 音频，
因此不能代替完整 NAS 备份。

不要在迁移过程中执行以下操作：

- 删除或覆盖正式 `data/novel-studio.json`、`.bak`、`data/tts` 或 TTS 输出目录；
- 运行会重新生成项目 ID 的“导入恢复”流程替代原文件切换；
- 把本地 `exports/`、测试 fixture 或开发环境的空 `data/` 当作线上数据；
- 在目标表已有不一致数据时覆盖数据库。

## 本地构建

在项目根目录执行：

```bash
cd /path/to/ai-novel-studio
pnpm --dir web-vue install --frozen-lockfile
pnpm --dir web-vue build
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

构建产物在 `web-vue/dist/`。FastAPI 运行依赖单独安装：

```bash
python3 -m pip install -r requirements-fastapi.txt
PYTHONPATH=src python3 -m ai_novel_studio.fastapi_main \
  --host 127.0.0.1 --port 8132 \
  --data data/novel-studio.json \
  --web-root web-vue/dist
```

先使用备用端口 `8132` 做本机验证。配置 `NOVEL_DATABASE_URL` 后，备用实例连接 PostgreSQL；
应使用 staging schema/database，不能让旧 JSON 实例与新 PG 实例同时接受写入。
生产必须启用 `NOVEL_UNIFIED_AUTH_ENABLED=true`，认证服务不可用时拒绝访问。

```bash
cp data/novel-studio.json /tmp/novel-studio-staging.json
cp -a data/tts /tmp/novel-studio-staging-tts
NOVEL_TTS_ARTIFACT_DIR=/tmp/novel-studio-staging-tts \
PYTHONPATH=src python3 -m ai_novel_studio.fastapi_main \
  --host 127.0.0.1 --port 8132 \
  --data /tmp/novel-studio-staging.json \
  --web-root web-vue/dist
```

浏览器验证至少覆盖：项目列表和两篇小说、章节正文与修订历史、批注增删改、
`expectedVersion` 冲突、锁稿/解锁、AI 候选/SSE、TTS 历史和已完成音频播放。

## NAS 备份与上线

以下示例只展示操作顺序，必须先把 `ROOT` 替换为 NAS 上实际的项目目录。执行前
停止写入或安排短暂维护窗口；不要重启 NAS 系统本身。

```bash
ROOT=/var/services/homes/appuser/project/ai-novel-studio
SERVICE_ROOT="$ROOT"
if [ -L "$ROOT/current" ]; then
  SERVICE_ROOT="$ROOT/current"
elif [ -d "$ROOT/.migration-vue-fastapi-20261002/web-vue/dist" ]; then
  SERVICE_ROOT="$ROOT/.migration-vue-fastapi-20261002"
fi
DATA_ROOT="$SERVICE_ROOT/data"
if [ -f "$ROOT/data/novel-studio.json" ]; then
  DATA_ROOT="$ROOT/data"
fi
STAMP=$(date +%Y%m%d-%H%M%S)
BACKUP="$ROOT/backups/pre-fastapi-$STAMP"
mkdir -p "$BACKUP"

# 1. 保存文件型项目源（如存在）、原子写入副本和 TTS artifact（如存在）
if [ -f "$DATA_ROOT/novel-studio.json" ]; then
  cp -p "$DATA_ROOT/novel-studio.json" "$BACKUP/novel-studio.json"
  cp -p "$DATA_ROOT/novel-studio.json.bak" "$BACKUP/novel-studio.json.bak" 2>/dev/null || true
  shasum -a 256 "$DATA_ROOT/novel-studio.json" "$BACKUP/novel-studio.json"
fi
if [ -d "$DATA_ROOT/tts" ]; then
  tar -C "$DATA_ROOT" -czf "$BACKUP/tts.tar.gz" tts
fi
# 如果 NOVEL_TTS_OUTPUT_DIR 在项目目录外，额外备份该目录。

# 2. 按平台运维流程备份 PostgreSQL；确认数据库备份可用并记录备份校验值。
```

完成部署文件同步后，暂停写入并备份 JSON（若仍使用文件源）、TTS artifacts、数据库和非秘密运行配置。
确认共享 PostgreSQL 与账号中心可用后，只在迁移前置条件满足时导入 JSON/TTS 并回读校验。生产服务由
`scripts/nas-start.sh` 选择 `SERVICE_ROOT`、数据路径和必需配置后启动；不要把 staging 手动命令直接用作生产启动命令。

如需人工检查环境变量，不要把密码、会话 Cookie 或代理共享密钥写入文档或命令历史。启动前至少确认：

```bash
cd "$ROOT"
test -f "$SERVICE_ROOT/web-vue/dist/index.html"
test -x "$SERVICE_ROOT/.venv/bin/python"
test -f "$SERVICE_ROOT/config/novel.env"
# Confirm NOVEL_DATABASE_URL and NOVEL_UNIFIED_AUTH_ENABLED=true through the
# existing secret/runtime configuration source without printing secret values.
```

调用 `scripts/nas-start.sh` 后，`/healthz` 应返回 200，匿名项目 API 应返回 401；匿名页面应跳转统一登录，
有效会话下读写正常。确认域名反代强制统一登录且上游仅绑定 loopback。当前管理脚本端口为 `8131`；
不要按旧文档将生产代理切到 `8132`。保留数据源和旧脚本至少一个回滚周期，不要立即清理。

## 数据核对清单

迁移前后核对项目/章节 ID、当前正文 SHA-256、所有版本与批注、锁稿状态、故事设定和报告，
以及 TTS job、manifest、WAV 段数量/大小/hash。任何差异都停止切换并回滚。

```bash
python3 - <<'PY'
import json
from pathlib import Path

p = json.loads(Path("data/novel-studio.json").read_text(encoding="utf-8"))
print("projects", len(p.get("projects", [])))
for project in p.get("projects", []):
    chapters = project.get("chapters", [])
    print(project.get("id"), project.get("title"), "chapters", len(chapters))
    print("  notes", sum(len(c.get("notes", [])) for c in chapters))
    print("  revisions", sum(len(c.get("revisions", [])) for c in chapters))
PY
```

另外核对两篇小说的项目 ID、每章当前正文 SHA-256、批注 `id/quote/start/end/text`、
锁稿状态、故事圣经、版本号和报告数量。任何一项不一致都停止切换并回滚，不能
通过“重新导入”来掩盖差异。

## 回滚

如果新服务健康检查失败、未登录仍能读写、账号中心验证失败、页面无法读写批注、
SSE/TTS 不可用或数据核对不一致：

1. 立即停止新 FastAPI/Uvicorn 进程，禁止继续写入正式 JSON 或 PostgreSQL。
2. 将反向代理切回维护窗口前记录并验证过的上一个服务入口；不要从旧文档推断端口，检查 `/healthz` 和项目列表。
3. 若新服务已经写入正式 JSON，先保留当前文件作为取证副本；不要直接删除。
4. 只有在确认需要恢复时，才在维护窗口内用迁移前备份覆盖正式 JSON，并同时恢复
   对应的 `data/tts`/TTS 输出备份；恢复后计算 SHA-256 并检查项目/章节/批注数量。
5. 保留新服务日志、备份和哈希记录，定位问题后在 staging 副本重试。

回滚只恢复到最后一次已验证的备份，不会删除任何原始备份。应用写入 PG 后回滚到 JSON
前必须先停写并导出 PG 最新状态，不能直接启动旧 JSON 服务造成数据分叉。
