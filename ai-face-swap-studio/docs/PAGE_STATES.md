# 页面状态表

状态：已确认  
对应节点：P-006「5.建立页面状态表」  
确认日期：2026-08-06

## 1. 全局状态规范

| 状态 | 视觉表现 | 用户操作 |
| --- | --- | --- |
| Initial | 页面骨架已出现，数据尚未请求 | 无需操作 |
| Loading | 保留稳定布局，列表显示 Skeleton | 可离开页面 |
| Empty | 显示原因、真实主操作和辅助入口 | 上传或开始创作 |
| Ready | 展示真实数据和可用操作 | 正常操作 |
| Processing | 显示阶段、进度和耗时 | 查看详情或取消 |
| Success | 绿色状态、结果摘要和下一步 | 查看、下载、继续 |
| Error | 错误摘要、错误码和恢复操作 | 重试或返回 |
| Offline | 保留已加载数据，禁止会丢失的写操作 | 重连或稍后重试 |
| Deleting | 行或卡片保持原尺寸并禁用操作 | 等待完成 |

- Loading 不得用一行“加载中”替代整个页面。
- Empty 和 Error 必须区分；没有数据不是错误。
- 所有异步操作必须有明确结束状态，不能无限 Spinner。

## 2. Dashboard

| 场景 | 页面内容 | 主操作 |
| --- | --- | --- |
| 首次使用 | 0 人脸、0 素材、0 创作；显示三步启动清单 | Add first face |
| 有数据 | 最近任务、资源数量、最近创作、存储摘要 | Start Face Swap |
| 有进行中任务 | 顶部任务条显示进度和当前阶段 | View task |
| 部分加载失败 | 成功区域正常显示，失败区域提供局部重试 | Retry section |
| 存储离线 | 顶部显示离线横幅，保留缓存摘要 | Reconnect |

## 3. My Faces

| 场景 | 列表/详情表现 | 可用操作 |
| --- | --- | --- |
| Empty | 人脸上传说明、支持格式和授权提示 | Add face |
| Uploading | 新卡片占位，显示文件名和进度 | Cancel upload |
| Processing | 缩略图显示处理中，不能用于换脸 | View details |
| Ready | 显示人脸、名称、创建时间和引用数 | Use、Rename、Delete |
| No face found | 保留上传入口，说明未检测到人脸 | Replace image |
| Multiple faces | 展示检测框，让用户选择一个目标 | Confirm selection |
| Upload failed | 卡片显示失败原因 | Retry、Remove |
| Delete blocked | 说明正在被任务或创作引用 | View references |
| Search empty | 显示当前关键词和清除筛选 | Clear search |

## 4. My Uploads

| 场景 | 列表/详情表现 | 可用操作 |
| --- | --- | --- |
| Empty | 上传区和格式限制 | Upload images |
| Drag active | 上传区高亮，显示将接收的文件数量 | Drop files |
| Uploading | 每个文件独立进度和状态 | Cancel item |
| Partial success | 成功文件进入列表，失败文件保留错误 | Retry failed |
| Ready | 缩略图、文件名、尺寸、大小、时间 | Use、Download、Delete |
| Preview loading | 保留图片比例，显示 Skeleton | Close detail |
| File missing | 显示元数据和文件丢失提示 | Remove record |
| Unsupported | 说明格式或大小不符合要求 | Choose again |
| Storage full | 停止新上传，显示空间清理入口 | Open Storage |

## 5. Face Swap

| 场景 | 工作台表现 | 主操作状态 |
| --- | --- | --- |
| Initial | 源图片和目标人脸都未选择 | Disabled |
| Source selected | 显示真实源图，目标人脸区提示选择 | Disabled |
| Face selected | 显示目标人脸，源图区提示选择 | Disabled |
| Ready | 两项素材完整，展示授权确认 | Start swap |
| Submitting | 固定按钮宽度，显示正在创建任务 | Disabled |
| Queued | 任务已创建，显示排队位置 | Cancel task |
| Processing | 显示阶段、真实进度、已用时间 | Cancel task |
| Success | 展示原图和结果对比 | Download |
| Failed | 保留两项选择，显示错误和错误码 | Retry |
| Cancelled | 保留配置，说明任务已取消 | Start again |
| API offline | 保留选择，不创建任务 | Retry connection |

提交条件：源图片 Ready、目标人脸 Ready、授权确认已勾选、处理服务在线。

## 6. My Creations

| 场景 | 列表/详情表现 | 可用操作 |
| --- | --- | --- |
| Empty | 显示创建流程入口，不展示装饰图片 | Start Face Swap |
| Loading | 固定比例卡片 Skeleton | Filter disabled |
| Processing item | 卡片显示进度，可进入任务详情 | View task |
| Completed item | 清晰结果缩略图和下载入口 | Preview、Download |
| Failed item | 显示失败状态，不生成空白缩略图 | Retry、Delete |
| Preview | 原图/结果并排，元数据位于下方 | Download、Create again |
| Downloading | 下载按钮显示进度或处理中状态 | Wait |
| Delete confirm | 展示将删除的结果文件和记录 | Confirm delete |
| Search empty | 保留筛选条件和清除入口 | Clear filters |

## 7. Settings

| 场景 | 页面表现 | 可用操作 |
| --- | --- | --- |
| Loading | 表单骨架，保存按钮禁用 | 无 |
| Ready | 当前配置完整显示 | Save |
| Dirty | 顶部显示未保存状态 | Save、Discard |
| Saving | 输入保持可见但禁用 | Wait |
| Saved | 短暂显示保存成功和时间 | Continue |
| Validation error | 错误定位到具体字段 | Fix field |
| Save failed | 保留用户输入，不回滚 | Retry |
| Storage warning | 显示剩余空间和清理建议 | Open folder、Clean |

## 8. 状态文案模板

| 类型 | 模板 |
| --- | --- |
| 上传失败 | `{fileName} 上传失败：{reason}` |
| 任务失败 | `任务未完成（{errorCode}）：{message}` |
| 文件丢失 | `找不到原文件。记录仍保留在资料库中。` |
| 存储不足 | `剩余空间不足 {requiredSize}，请先清理存储。` |
| 删除确认 | `删除后无法恢复，同时会删除对应文件。` |
| 离线 | `无法连接本地服务，已加载的内容仍可查看。` |

错误文案必须包含用户可以执行的下一步，不显示原始堆栈。

## 9. 完成定义

- 六个核心页面的空、加载、处理、成功和失败状态明确。
- 上传、换脸、下载和删除都有中间态和恢复操作。
- 状态不会改变固定媒体容器、按钮和工具栏尺寸。
- 文案模板能直接用于前端状态组件和后端错误映射。

