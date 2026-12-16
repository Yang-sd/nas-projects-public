# 全局页面框架

状态：已确认  
对应节点：P-015「三、全局页面框架」  
确认日期：2026-08-07

## 1. 设计令牌和主题

实现位置：`frontend/src/styles.css`、`frontend/src/components/ThemeProvider.tsx`

- 正式颜色变量使用 `--color-*` 命名，覆盖背景、表面、文本、边框、主色、强调、成功、警告、危险、处理和焦点状态。
- 同一组语义变量同时提供浅色和深色值，页面组件不直接判断主题。
- 主题选择保存在 `face-studio-theme`，首次进入跟随系统偏好。
- HTML 启动脚本在 React 渲染前应用主题，避免页面闪烁。
- 圆角、控件高度、字体和阴影同样使用全局变量。

## 2. 字体和图标

- 界面字体：`Inter, Noto Sans SC, system-ui`。
- ID、路径和文件信息使用系统等宽字体变量。
- 字号不随视口缩放，字间距为 `0`。
- 图标统一使用 `lucide-react`，普通导航图标 `18px`，紧凑状态图标 `14-16px`。
- 图标按钮必须通过 `IconButton` 提供 `aria-label` 和 Tooltip。

## 3. Topbar

实现位置：`frontend/src/components/Topbar.tsx`

- 固定高度 `56px`，包含移动端菜单、面包屑、服务状态、上传入口、主题切换和帮助。
- 服务状态覆盖连接中、正常和离线。
- 面包屑当前项承担顶部选中状态，不重复左侧一级导航。
- Hover、Active、Focus Visible 和移动端收缩状态使用统一控件规则。
- 小屏隐藏工作区前缀和服务文字，保留当前页面、上传和图标操作。

## 4. Sidebar

实现位置：`frontend/src/components/Sidebar.tsx`

- 桌面宽度 `224px`，分为工作台、资源库、Settings 和存储状态。
- 当前路由使用浅主色背景、主色文字和左侧指示条。
- Face Swap 非选中时保留强调色，突出核心工作流。
- 小于 `1024px` 时变为抽屉；菜单按钮打开，选择路由、关闭按钮或遮罩关闭。
- 抽屉层级、遮罩颜色和过渡时间由全局变量控制。

## 5. 通用控件

实现位置：`frontend/src/components/Button.tsx`、`frontend/src/components/FormControls.tsx`

- `Button`：Primary、Secondary、Danger、Ghost，支持普通/紧凑、禁用和 Loading。
- `IconButton`：固定尺寸、可访问名称、Active 状态。
- `Field`：统一 Label、Hint、Error 和宽表单布局。
- `TextInput`、`SelectInput`：统一默认、Hover、Focus、Disabled 状态。
- Settings Output 已使用这些组件并通过 localStorage 保存，作为通用控件的真实接入点。

## 6. 页面反馈状态

实现位置：`frontend/src/components/Feedback.tsx`、`frontend/src/components/ToastProvider.tsx`

- `EmptyState`：空列表、详情不存在和 404。
- `ErrorState`：错误摘要和可选重试操作。
- `Skeleton`、`LoadingState`：固定尺寸加载占位，避免布局跳动。
- `ToastProvider`：Success、Error、Info，最多同时显示 3 条，自动关闭并支持手动关闭。
- Dashboard 使用 Skeleton、Error 和 Empty；Settings Storage 使用 Loading 和 Error；Settings Output 使用 Success Toast。

## 7. 响应式基线

| 断点 | 行为 |
| --- | --- |
| `>= 1024px` | 固定侧边栏和完整 Topbar |
| `< 1024px` | 侧边栏抽屉、菜单按钮出现 |
| `< 820px` | 页面边距缩小、换脸工作区纵向排列 |
| `< 560px` | Topbar 压缩、表单单列、工具栏纵向排列 |

所有固定控件和媒体容器都有明确尺寸，最长文字通过换行或省略处理，页面不能产生横向滚动。

## 8. 完成定义

- P-016 至 P-023 对应能力均有独立组件或正式设计令牌。
- 基础页面已实际使用公共组件，不存在仅声明未接入的组件。
- 浅色、深色、桌面、平板和手机状态可切换并保持布局稳定。
- TypeScript、生产构建和浏览器视觉检查通过。

