# 本地 AI 接入说明

## Provider

工作台只允许两个 Provider：`codex` 和 `claude`。浏览器只能提交 Provider 名称，不能提交命令；服务端使用参数数组调用 CLI，并显式关闭 shell。

| Provider | 默认命令 | 安全选项 |
| --- | --- | --- |
| Codex | `codex exec` | `--ephemeral`、`--sandbox read-only`、`--skip-git-repo-check` |
| Claude | `claude --print` | `--no-session-persistence`、`--permission-mode plan`、禁用工具 |

## 配置

如果命令在 `PATH` 中，不需要额外配置。NAS 或服务管理器环境建议写绝对路径：

```bash
export NOVEL_CODEX_COMMAND="/path/to/codex"
export NOVEL_CLAUDE_COMMAND="/path/to/claude"
export NOVEL_CODEX_MODEL="gpt-5.6-sol"
export NOVEL_CLAUDE_MODEL="opus"
export NOVEL_CLAUDE_EFFORT="max"
export NOVEL_AGENT_TIMEOUT_SECONDS="900"
```

`NOVEL_CLAUDE_EFFORT` 支持 `low`、`medium`、`high`、`xhigh` 和 `max`。
当前 NAS 管理脚本给 Codex 默认设置 `gpt-5.6-sol`，给 Claude 设置 `opus` 和 `max`；
Codex 命令与模型可通过进程环境覆盖，脚本会固定 Claude 模型/强度默认值。服务任务超时默认 15 分钟。
这些是启动脚本的默认值，不代表某次运行实际选择的 Provider 或可用模型。

命令变量可以包含固定参数，但不会经过 shell 解释；服务端用 `shlex.split` 解析后再以参数列表执行。不要把 API 密钥写进项目 JSON 或浏览器请求。

## API

- `GET /v1/ai/providers`：读取两个本地 Provider 的可执行状态。
- `POST /v1/projects/{id}/ai/generate`：生成候选，不写入正式创作内容。
- `POST /v1/projects/{id}/ai/optimize`：对章节候选执行审查、定向修订和复审，不写入正式创作内容。
- `POST /v1/projects/{id}/ai/accept`：接受候选并写入创意简报、故事圣经、大纲或章节。
- `POST /v1/projects/{id}/ai/reject`：放弃候选并记录状态。
- `GET /v1/projects/{id}/ai/runs`：读取运行记录。
- `GET /v1/projects/{id}/ai/logic-checks?chapterId={chapterId}`：读取章节的逻辑/感官校验历史。

任务值：

- `enrich`：丰富创意，输出标题、主线、钩子、主题、世界观和人物种子。
- `outline`：输出故事圣经和卷章大纲。
- `chapter`：按章节生成正文候选；已有章节会产生新修订，没有章节会创建第一章候选。
- `review`：输出结构化问题和建议，接受后保存为项目的最近审阅记录。
- `logic_check`：检查正文的物理、感官、比喻、因果、人物状态、场景连续性、AI 套话和恐怖氛围逻辑，接受后按章节保存报告。

`logic_check` 的八项检查各占 12.5%。服务端根据分项分数和问题严重度重新计算总分与 `verdict`，不信任模型自行提交的总分。
报告接受后仍不会修改正文；章节生成请求可以通过 `logicCheckRunId` 引用当前候选或已接受的校验报告，生成新的章节候选。

`ai/optimize` 需要提交 `candidateRunId`，默认执行一轮修订并在修订后复审；可通过 `maxRounds` 设置为
`0-2`，通过 `targetScore` 设置目标分数。优化只在候选稿之间流转，作者仍需调用 `ai/accept` 才会写入正文。

## 候选原则

生成只会追加 `aiRuns` 元数据和项目版本号，不会覆盖 `creativeBrief`、`storyBible` 或章节正文。候选稿暂存在服务端，接受请求只需提交运行 ID 和版本号，避免把长篇正文在浏览器与服务端之间重复上传；服务重启或候选过期后需要重新生成。接受时服务端再次校验 JSON 结构和 `expectedVersion`；版本过期返回 `409 project_version_conflict`。

## NAS 注意事项

同步代码或技能文件不会重启 NAS 服务。当前下载任务期间不要执行重启、套件升级或会中断磁盘 IO 的操作；完成同步后按现有进程管理方式启动新代码即可。
