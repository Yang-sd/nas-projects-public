# 第一版数据模型

状态：已确认  
对应节点：P-007「6.设计数据模型」  
确认日期：2026-08-06

## 1. 建模原则

- 元数据与二进制文件分离；数据库只保存文件定位和校验信息。
- 所有主键使用 UUID，所有时间使用 UTC ISO 8601。
- 第一版没有账号，但保留单一 `User` 所有者关系，避免未来接入账号时重写全部表。
- 任务和创作分离：任务记录处理过程，创作记录成功结果。
- 删除先处理引用关系，再清理无引用文件，不能只删数据库记录。

## 2. 实体关系

```mermaid
erDiagram
  USER ||--o{ ASSET : owns
  USER ||--o{ FACE_PROFILE : owns
  USER ||--o{ SWAP_TASK : submits
  USER ||--o{ CREATION : owns
  USER ||--|| APP_SETTINGS : configures
  ASSET ||--o| FACE_PROFILE : provides_source
  ASSET ||--o{ SWAP_TASK : used_as_source
  FACE_PROFILE ||--o{ SWAP_TASK : used_as_target
  SWAP_TASK ||--o| CREATION : produces
  ASSET ||--o| CREATION : stores_result
```

## 3. User

第一版启动时自动创建固定本地用户 `local-owner`，界面不显示登录状态。

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | UUID/String | PK | 第一版固定为 `local-owner` |
| `displayName` | String(80) | Not Null | 本地工作区名称 |
| `createdAt` | DateTime | Not Null | 创建时间 |
| `updatedAt` | DateTime | Not Null | 更新时间 |

## 4. Asset

统一表示上传的原图、人脸来源图和生成结果文件。

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | UUID | PK | 素材 ID |
| `ownerId` | UUID/String | FK User | 所有者 |
| `purpose` | Enum | Not Null | `source / face_source / creation_output` |
| `mediaType` | Enum | Not Null | 第一版固定 `image` |
| `originalName` | String(255) | Not Null | 原始文件名 |
| `mimeType` | String(100) | Not Null | `image/jpeg` 等 |
| `sizeBytes` | BigInt | >= 1 | 文件大小 |
| `width` | Integer | > 0 | 像素宽度 |
| `height` | Integer | > 0 | 像素高度 |
| `sha256` | String(64) | Indexed | 去重和完整性校验 |
| `storageKey` | String(500) | Unique | 原文件相对路径 |
| `thumbnailKey` | String(500) | Nullable | 缩略图相对路径 |
| `status` | Enum | Not Null | `uploading / processing / ready / failed / deleted` |
| `errorCode` | String(80) | Nullable | 处理失败错误码 |
| `createdAt` | DateTime | Not Null | 创建时间 |
| `updatedAt` | DateTime | Not Null | 更新时间 |
| `deletedAt` | DateTime | Nullable | 逻辑删除时间 |

## 5. FaceProfile

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | UUID | PK | 人脸资料 ID |
| `ownerId` | UUID/String | FK User | 所有者 |
| `sourceAssetId` | UUID | FK Asset, Unique | 人脸来源图 |
| `name` | String(80) | Not Null | 用户定义名称 |
| `crop` | JSON | Not Null | `{x, y, width, height}`，取值 0-1 |
| `previewKey` | String(500) | Nullable | 对齐后预览图 |
| `engineRef` | String(500) | Nullable | 引擎特征文件或缓存引用 |
| `status` | Enum | Not Null | `processing / ready / no_face / multiple_faces / failed / deleted` |
| `createdAt` | DateTime | Not Null | 创建时间 |
| `updatedAt` | DateTime | Not Null | 更新时间 |
| `deletedAt` | DateTime | Nullable | 逻辑删除时间 |

不把人脸特征向量直接返回给前端。`engineRef` 只供处理服务读取。

## 6. SwapTask

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | UUID | PK | 任务 ID |
| `ownerId` | UUID/String | FK User | 所有者 |
| `sourceAssetId` | UUID | FK Asset | 源图片 |
| `faceProfileId` | UUID | FK FaceProfile | 目标人脸 |
| `status` | Enum | Not Null | `queued / processing / completed / failed / cancelled` |
| `stage` | Enum | Nullable | `prepare / detect / swap / enhance / encode / persist` |
| `progress` | Integer | 0-100 | 真实进度 |
| `attempt` | Integer | >= 1 | 当前尝试次数 |
| `errorCode` | String(80) | Nullable | 稳定错误码 |
| `errorMessage` | String(500) | Nullable | 用户可读错误摘要 |
| `engineVersion` | String(80) | Not Null | 可复现处理版本 |
| `settingsSnapshot` | JSON | Not Null | 本次输出参数快照 |
| `createdAt` | DateTime | Not Null | 提交时间 |
| `startedAt` | DateTime | Nullable | 开始处理时间 |
| `finishedAt` | DateTime | Nullable | 结束时间 |
| `cancelledAt` | DateTime | Nullable | 取消时间 |

状态只允许以下迁移：

```text
queued -> processing -> completed
queued -> cancelled
processing -> failed
processing -> cancelled
failed -> queued (retry, attempt + 1)
```

## 7. Creation

只在任务成功并且结果文件持久化后创建。

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | UUID | PK | 创作 ID |
| `ownerId` | UUID/String | FK User | 所有者 |
| `taskId` | UUID | FK SwapTask, Unique | 来源任务 |
| `sourceAssetId` | UUID | FK Asset | 源图片快照引用 |
| `faceProfileId` | UUID | FK FaceProfile | 目标人脸引用 |
| `resultAssetId` | UUID | FK Asset, Unique | 生成结果文件 |
| `name` | String(120) | Not Null | 默认由时间和源文件名生成 |
| `createdAt` | DateTime | Not Null | 创建时间 |
| `updatedAt` | DateTime | Not Null | 更新时间 |
| `deletedAt` | DateTime | Nullable | 逻辑删除时间 |

删除 FaceProfile 后，Creation 保留名称和预览快照；不能让历史结果详情失效。

## 8. AppSettings

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `ownerId` | UUID/String | PK/FK User | 所有者 |
| `outputFormat` | Enum | Not Null | `jpeg / png / webp` |
| `outputQuality` | Integer | 1-100 | 默认 92 |
| `fileNamePattern` | String(120) | Not Null | 默认 `{source}-swap-{date}` |
| `storageRoot` | String(500) | Not Null | 用户控制的存储目录 |
| `retainFailedDays` | Integer | >= 0 | 失败任务保留天数 |
| `createdAt` | DateTime | Not Null | 创建时间 |
| `updatedAt` | DateTime | Not Null | 更新时间 |

## 9. 索引和唯一约束

- `Asset(ownerId, createdAt DESC)`：素材列表。
- `Asset(ownerId, sha256)`：重复文件检测。
- `FaceProfile(ownerId, status, createdAt DESC)`：人脸列表。
- `SwapTask(ownerId, status, createdAt DESC)`：任务状态和历史。
- `Creation(ownerId, createdAt DESC)`：创作列表。
- `Creation.taskId` 和 `Creation.resultAssetId` 唯一，避免同一任务重复落库。

## 10. 删除规则

1. 删除 Creation：逻辑删除记录，结果 Asset 无其他引用时进入文件清理队列。
2. 删除源 Asset：存在处理中任务时拒绝；只有历史 Creation 引用时保留快照引用并要求确认。
3. 删除 FaceProfile：存在处理中任务时拒绝；历史 Creation 保留展示快照。
4. 删除失败任务：清理临时文件，不删除源 Asset 和 FaceProfile。
5. 文件清理成功后再把 Asset 标记为 `deleted`；失败时保留重试记录。

## 11. 第一版 API 数据边界

- 列表接口返回缩略图 URL，不返回原始二进制内容。
- 详情接口按需返回原图或结果的受控下载 URL。
- `engineRef`、绝对存储路径和内部堆栈不返回前端。
- Task 状态更新必须校验合法迁移，前端不能直接写任意状态。
- 上传接口先创建 `uploading` Asset，文件校验通过后变为 `ready`。

## 12. 完成定义

- User、Asset、FaceProfile、SwapTask、Creation、AppSettings 的职责和关系明确。
- 上传、换脸、结果保存和删除都有可落库的数据结构。
- 状态枚举、迁移、索引和删除规则明确。
- 数据模型可以直接用于后续 SQLite/PostgreSQL Schema 和 API DTO。

