# 导航信息架构

状态：已确认  
对应节点：P-005「4.建立导航信息架构」  
确认日期：2026-08-06

## 1. 导航目标

- 让用户始终知道素材在哪里、当前任务在哪里、结果在哪里。
- 把高频创作动作放在一级导航，把低频配置放在底部。
- 同一资源只保留一个主入口，避免 Dashboard、列表和详情各自形成不同操作逻辑。
- 导航标签使用用户语言，不暴露数据库或处理引擎术语。

## 2. 一级导航

桌面端使用固定左侧导航，宽度 `224px`。导航从上到下分为三个区域。

### 2.1 工作台

| 顺序 | 标签 | 图标 | 路由 | 说明 |
| --- | --- | --- | --- | --- |
| 1 | Dashboard | `layout-dashboard` | `/dashboard` | 工作区概览和最近活动 |
| 2 | Face Swap | `scan-face` | `/face-swap` | 开始图片换脸，使用主色强调 |

### 2.2 资源库

| 顺序 | 标签 | 图标 | 路由 | 说明 |
| --- | --- | --- | --- | --- |
| 3 | My Faces | `contact-round` | `/my-faces` | 人脸资料 |
| 4 | My Uploads | `images` | `/my-uploads` | 原始素材 |
| 5 | My Creations | `sparkles` | `/my-creations` | 生成结果 |

资源库标签右侧可显示数量，但不能因为数量变化改变导航宽度。数量超过 999 显示 `999+`。

### 2.3 系统

| 顺序 | 标签 | 图标 | 路由 | 说明 |
| --- | --- | --- | --- | --- |
| 6 | Settings | `settings` | `/settings/output` | 输出、存储和数据管理 |

Settings 固定在导航底部。底部同时展示存储状态：正常、空间不足、离线。

## 3. 顶部栏

顶部栏高度 `56px`，承载当前页面上下文，不重复一级导航。

从左到右：

1. 移动端菜单按钮，桌面端隐藏。
2. 面包屑，例如 `My Creations / 2026-08-06 作品`。
3. 当前任务入口；有进行中任务时显示状态和进度。
4. 快速上传按钮，打开资源上传菜单。
5. 存储状态和剩余空间。
6. 帮助菜单。

第一版没有账号功能，因此不显示登录、注册、通知中心或用户切换菜单。可以保留一个本地工作区标识，但不能伪装成已登录账号。

## 4. 二级导航

### 4.1 Settings

Settings 使用页面内 Tabs：

- Output：输出格式、质量和文件命名。
- Storage：存储目录、空间和缓存。
- Data：元数据导出、清理和重置。

Tabs 改变路由，刷新后保持选中项。

### 4.2 列表筛选

My Faces、My Uploads、My Creations 的搜索和筛选属于页面工具栏，不进入左侧导航。

- 搜索框位于工具栏左侧。
- 类型、状态和排序使用下拉菜单或分段控件。
- 批量操作只有选中资源后出现，不能常驻占用空间。
- 清除筛选使用 `x` 图标按钮，并提供 Tooltip。

## 5. 页面内主操作

| 页面 | 主操作 | 次操作 |
| --- | --- | --- |
| Dashboard | Start Face Swap | Upload files |
| Face Swap | Start swap | Clear selection |
| My Faces | Add face | Search、Select、Delete |
| My Uploads | Upload images | Search、Select、Delete |
| My Creations | Start new creation | Filter、Download、Delete |
| Creation detail | Download | Create again、Delete |
| Settings | Save changes | Restore defaults |

每个页面最多一个视觉主按钮。删除不能与主操作使用相同颜色和位置。

## 6. 导航行为

- 当前一级导航使用主色文字、浅主色背景和左侧指示条。
- 进入资源详情时，对应资源库一级导航仍保持选中。
- 浏览器前进和后退必须恢复路由、筛选和滚动位置。
- 有未保存设置时离开 Settings，需要提示保存或放弃。
- 上传和换脸任务在切换页面后继续运行，顶部栏提供返回入口。
- 键盘顺序为：跳到主内容、一级导航、顶部操作、页面内容。

## 7. 移动端导航

- 小于 `1024px` 时左侧导航变为抽屉，通过菜单图标打开。
- 抽屉打开后锁定页面滚动，`Esc`、点击遮罩或选择导航项后关闭。
- 不使用底部五项导航，因为 Settings 和资源详情会让入口数量持续增加。
- Face Swap 主操作保留在页面内容中，不放进抽屉底部。

## 8. 信息归属

| 信息 | 唯一归属 |
| --- | --- |
| 人脸名称、预览、引用数量 | My Faces / Face detail |
| 原始文件、尺寸、上传时间 | My Uploads / Asset detail |
| 任务进度、错误、重试 | Face Swap task detail |
| 生成结果、下载、删除 | My Creations / Creation detail |
| 输出格式和质量 | Settings / Output |
| 存储位置和空间 | Settings / Storage |

Dashboard 只展示摘要并链接到唯一归属页面，不复制完整管理功能。

## 9. 完成定义

- 六个一级入口的顺序、标签、图标和路由明确。
- 顶部栏、Settings Tabs、列表筛选和移动端抽屉职责明确。
- 每个核心信息只有一个管理归属。
- 导航规则可以直接映射到前端布局组件。

