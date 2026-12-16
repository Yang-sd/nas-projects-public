# 页面路由图

状态：已确认  
对应节点：P-004「3.建立页面路由图」  
确认日期：2026-08-06

## 1. 路由原则

- 第一版没有账号功能，所有路由进入同一个本地工作区。
- 每个主要工作流都有独立 URL，刷新页面后仍能返回当前页面。
- 列表筛选使用 Query 参数；具体资源使用路径参数。
- 弹窗只承载短操作。需要查看、比较或编辑完整数据时使用独立详情页。

## 2. 路由树

```text
/
├── /dashboard
├── /face-swap
│   └── /face-swap/tasks/:taskId
├── /my-faces
│   └── /my-faces/:faceProfileId
├── /my-uploads
│   └── /my-uploads/:assetId
├── /my-creations
│   └── /my-creations/:creationId
├── /settings
│   ├── /settings/output
│   ├── /settings/storage
│   └── /settings/data
└── /not-found
```

`/` 永久重定向到 `/dashboard`。不存在的地址进入 `/not-found`，保留返回 Dashboard 的操作。

## 3. 页面职责

| 路由 | 页面 | 主要职责 | 关键操作 |
| --- | --- | --- | --- |
| `/dashboard` | Dashboard | 展示最近任务、素材、人脸、创作和存储摘要 | 继续任务、快速上传、开始换脸 |
| `/face-swap` | 图片换脸工作台 | 选择源图片和目标人脸并提交任务 | 选择、上传、提交 |
| `/face-swap/tasks/:taskId` | 任务进度 | 展示处理中、成功或失败结果 | 取消、重试、查看结果 |
| `/my-faces` | My Faces | 浏览、搜索和管理人脸资料 | 上传、重命名、删除、用于换脸 |
| `/my-faces/:faceProfileId` | 人脸详情 | 查看原图、裁剪结果和引用信息 | 重命名、设为目标、删除 |
| `/my-uploads` | My Uploads | 浏览和管理源素材 | 上传、筛选、删除、用于换脸 |
| `/my-uploads/:assetId` | 素材详情 | 查看原图、元数据和关联任务 | 用于换脸、下载、删除 |
| `/my-creations` | My Creations | 浏览生成结果 | 筛选、预览、下载、删除 |
| `/my-creations/:creationId` | 创作详情 | 对比原图和结果，查看任务信息 | 下载、重新创作、删除 |
| `/settings/output` | 输出设置 | 设置格式和质量 | 保存设置 |
| `/settings/storage` | 存储设置 | 查看目录和空间信息 | 打开目录、清理无引用文件 |
| `/settings/data` | 数据管理 | 导出元数据和删除数据 | 导出、清理、恢复默认值 |

访问 `/settings` 时重定向到 `/settings/output`。

## 4. Query 参数

| 页面 | 参数 | 示例 | 说明 |
| --- | --- | --- | --- |
| My Faces | `q` | `?q=studio` | 按名称搜索 |
| My Uploads | `type` | `?type=image` | 第一版固定为 image，预留未来媒体类型 |
| My Uploads | `sort` | `?sort=newest` | `newest / oldest / name` |
| My Creations | `status` | `?status=completed` | `all / processing / completed / failed` |
| My Creations | `q` | `?q=portrait` | 搜索结果名称或任务 ID |
| Face Swap | `source` | `?source={assetId}` | 从素材详情进入时预选源图 |
| Face Swap | `face` | `?face={faceProfileId}` | 从人脸详情进入时预选目标人脸 |

筛选参数必须可复制和恢复。无效参数回退到默认筛选，不显示空白页。

## 5. 主要跳转流程

### 5.1 首次使用

```text
Dashboard
  -> My Faces 上传人脸
  -> My Uploads 上传源图
  -> Face Swap 自动带入已选择资源
  -> Task 任务进度
  -> Creation 创作详情
```

### 5.2 从素材继续创作

```text
My Uploads/:assetId
  -> /face-swap?source={assetId}
  -> 选择 FaceProfile
  -> /face-swap/tasks/:taskId
```

### 5.3 从结果重新创作

```text
My Creations/:creationId
  -> /face-swap?source={sourceAssetId}&face={faceProfileId}
```

## 6. 路由数据加载规则

- 列表页先渲染页面骨架，再读取分页数据。
- 详情页必须处理不存在、已删除和文件丢失三类情况。
- 任务详情页轮询或订阅任务状态，离开页面不取消任务。
- 删除当前资源成功后返回对应列表，并保留原筛选参数。
- 深链接加载失败时显示可恢复错误，不自动跳回 Dashboard 掩盖问题。

## 7. 完成定义

- 第一版所有页面都有稳定路径和明确职责。
- Dashboard、Face Swap、My Faces、My Uploads、My Creations、Settings 之间的跳转闭环完整。
- 列表筛选、详情深链接和 404 行为明确。
- 路由表可以直接转成前端路由配置。
