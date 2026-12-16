# 故事记忆体 V1

## 1. 目标

故事记忆体是项目级动态事实层。当前实现可以保存、读取锁稿时明确提交的结构化状态，并供关系图、章节上下文 API 和确定性质检使用。**实际 AI 生成提示词目前不包含 `storyState`**，因此不能假定记忆数据已用于下一章写作。

它解决四类问题：

- 人物关系、人物状态和人物交叉事件随章节推进而变化。
- 技能、知识、物品和地点不能只依赖模型上下文记忆。
- 每章的目的、下一步目标、场景和时间线需要可追溯。
- 现实研究资料必须有来源，并与小说虚构事实分开。

## 2. 数据边界

记忆体序列化在项目记录的 `storyState` 字段中。存储后端取决于运行配置：未设置 `NOVEL_DATABASE_URL` 时使用 JSON 仓储；配置后 FastAPI 使用 PostgreSQL 的整项目 JSONB 文档。数据库迁移与回滚流程见 [`MIGRATION-VUE-FASTAPI.md`](MIGRATION-VUE-FASTAPI.md)。

- `storyBible`：稳定设定和作者确认的长期规则。
- `storyState`：锁稿后确认的动态事实，包括人物、关系、物品、能力、事件、章节计划、场景、时间线和研究来源。
- `chapterSnapshots`：锁稿修订号、正文 SHA-256、状态补丁、提交后的状态和是否提交状态的标记。
- `memoryChanges`：通过带章节 ID 的状态补丁锁稿时，由服务端根据补丁记录的变更历史；单独更新 `storyState` 不产生这类历史。

状态集合最多各含 5,000 条记录，合并时使用稳定 `id` 覆盖或新增，不使用名称作为主键。省略记录不会删除既有记录；当前没有删除型 patch。人物改名不会改变关系边中使用的 ID。

## 3. 记忆体模型

```text
storyState
├── characters       年龄、性格、状态、技能、知识、所在地点
├── locations        地点和状态
├── abilities        能力变化
├── factions         势力
├── events           参与者、地点、结果、章节
├── relationships    sourceId、targetId、关系类型、关系状态、章节
├── items            持有者、获得章节、失去章节、物品详情
├── foreshadowing    伏笔状态
├── chapterPlans     本章目的、目标、下一步目标、地点、时间线
├── scenes           场景作用、地点、时间、参与人物
├── timeline         故事内时间和事件顺序
├── researchSources  查询词、来源、摘录、事实、可信度、确认状态
└── memoryChanges    created、updated、died 等服务端变更记录
```

人物关系图由 `characters` 和 `relationships` 投影生成。前端以 `protagonistId` 为中心展示射线图；关系缺少人物实体时只显示为 `reference` 节点，不自动创建正式人物。

## 4. 提交流程

```text
AI 生成章节候选
  -> 提取 purpose / objective / nextObjective / locations / scenes / timeline
  -> 生成候选 statePatch
  -> 作者接受正文候选
  -> 作者检查状态变更预览
  -> 锁稿并确认 statePatch
  -> 服务端按稳定 ID 合并 storyState
  -> 生成 chapterSnapshot 和 memoryChanges
  -> 下一章上下文读取最新状态
```

AI 候选不会直接修改 `storyState`。接受章节正文后，`statePatch` 仍只是待确认候选；锁稿弹窗允许作者提交补丁，也可只锁正文而跳过本次状态提交。锁稿快照在两种情况下都会建立，`stateConfirmed` 用来区分是否提交状态。

锁稿请求示例：

```json
{
  "expectedVersion": 12,
  "statePatch": {
    "characters": [{"id": "c1", "status": "injured", "lastChapterId": "ch-8"}],
    "items": [{"id": "item-amulet", "holderId": "c1", "status": "held"}],
    "chapterPlans": [{"id": "plan-ch-8", "chapterId": "ch-8", "nextObjective": "进入黑风谷"}]
  }
}
```

## 5. 现实研究来源

研究来源只表示证据，不等于小说事实。百度、Google 或其他渠道得到的内容必须先记录，再由作者确认。

状态值：

- `candidate`：刚记录，尚未核查。
- `confirmed`：作者确认可以作为创作参考。
- `rejected`：不采用或来源不可靠。

推荐记录：

```json
{
  "id": "source-1",
  "query": "哀牢山十月天气",
  "title": "来源标题",
  "url": "https://example.com/source",
  "publisher": "发布机构",
  "excerpt": "原文摘录",
  "facts": ["来源明确支持的事实"],
  "confidence": "medium",
  "status": "candidate",
  "usedBy": ["chapter-8", "scene-8-2"]
}
```

现有接口：

- `GET /v1/projects/{id}/memory-graph`
- `GET /v1/projects/{id}/research-sources`
- `POST /v1/projects/{id}/research-sources`
- `PUT /v1/projects/{id}/research-sources/{sourceId}`
- `POST /v1/projects/{id}/chapters/{chapterId}/lock`

当前版本由作者手动粘贴来源和摘录。后续可以增加受控搜索适配器，但搜索结果仍必须经过作者确认，不能让抓取结果直接进入正文。

故事状态与研究来源的接口包括：

- `GET|PUT /v1/projects/{id}/story-state`
- `GET /v1/projects/{id}/memory-graph`
- `GET|POST /v1/projects/{id}/research-sources`
- `PUT /v1/projects/{id}/research-sources/{sourceId}`
- `GET /v1/projects/{id}/chapters/{chapterId}/context`
- `GET /v1/projects/{id}/chapters/{chapterId}/snapshots`
- `POST /v1/projects/{id}/chapters/{chapterId}/quality-check`

## 6. 上下文使用

章节上下文 API 会返回项目资料、大纲、故事圣经、完整 `storyState`、未解决伏笔以及最多五章的先前摘要。序列化结果超过 24,000 字符时会移除大纲、缩短部分时间线并减少摘要数，但裁剪后不会再次保证低于该阈值。

AI prompt 由独立构造器生成，当前包含项目资料、故事圣经、大纲、最近章节摘要，以及目标章和前三章的有限正文摘录；它**不包含 `storyState`**。章节上下文接口的 24,000 字符阈值也不是生成提示词的总预算。生成提示词中大纲和故事圣经各自最多 30,000 字符，`chapterContext` 最多 14,000 字符，并非 token-aware 的总量限制。

`quality-check` 确定性规则目前只检查：已死亡人物姓名是否出现在本章、计划伏笔是否逾期、故事圣经独占时间线事件是否重叠，以及是否存在相邻重复句式。人物状态倒退、物品持有冲突、地点/能力/知识状态、关系端点和计划目标推进不在这项检查的覆盖范围内。AI review 和 logic/感官校验是单独的模型候选流程，不是确定性记忆体检查。

## 7. 后续迭代

当前已实现状态存储、关系图、锁稿快照、研究来源记录和候选确认边界。后续按优先级实现：

1. 记忆体实体编辑器和状态补丁差异视图。
2. 人物关系历史回放和按章节过滤。
3. 物品、能力、知识的专用详情面板。
4. 现实资料搜索适配器、去重和多来源交叉验证。
5. 将已确认的相关故事状态安全地接入章节生成上下文，并补充带证据的状态一致性检查。
