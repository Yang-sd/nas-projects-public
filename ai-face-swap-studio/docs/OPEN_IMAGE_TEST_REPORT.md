# 开放许可肖像测试报告

测试日期：2026-08-08

## 测试素材

两张素材均来自 Wikimedia Commons，并由 Commons API 返回 `Public domain`。

- 源图：[President Barack Obama.jpg](https://commons.wikimedia.org/wiki/File:President_Barack_Obama.jpg)，Official White House Photo by Pete Souza，2687 × 3356，1,276,121 bytes。
- 人脸参考：[Joe Biden presidential portrait.jpg](https://commons.wikimedia.org/wiki/File:Joe_Biden_presidential_portrait.jpg)，Adam Schultz，测试使用 1280px 缩略版本，1280 × 1600，315,714 bytes。

许可元数据保存在测试临时目录 `/tmp/face-studio-open-images/`，两项均无需署名即可使用；本报告仍保留作者与来源链接。

## 执行结果

- 源素材 ID：`6ca8c437-c0f9-4332-b649-4f4d57406142`
- 人脸资料 ID：`f2b15d10-a755-486d-ac13-e3eb7e17913c`
- 正确目标人脸任务：`b30c331c-ee8b-4650-9cde-5d881f71e968`
- 结果文件：`storage/data/creations/d36437c7-eb1d-4312-b693-82438b80c830.png`
- 引擎：`preview-v3`
- 输出：1640 × 2048 RGB PNG，4,037,054 bytes

输入与输出均检测到一个人脸。修改像素占 10.71%，全部位于扩展人脸区域；人脸区域外平均绝对差异为 0.0，说明背景和衣服未被修改。重复相同任务成功显示缓存命中。

## 测试中修复的问题

1. `preview-v1` 使用固定位置，错误地粘贴了大块肖像区域。
2. `preview-v2` 接入 OpenCV Haar 人脸检测，但仍有明显椭圆边界。
3. `preview-v3` 缩小人脸扩展框并使用 OpenCV `seamlessClone` 泊松融合，边界和颜色连续性明显改善。
4. 修复任务详情刷新后构建器回到默认人脸的问题，现会恢复源图、人脸、强度、融合与输出格式。
5. 修复 Settings 标签栏在 390px 视口下造成的页面横向溢出。

## 质量结论

工程链路通过：上传、检测、任务队列、进度、输出、缓存、历史、详情和下载均正常。`preview-v3` 能生成位置正确、边界连续的传统融合预览，但仍存在轻微颈部肤色差异和发际线不自然，不等同于 InsightFace 等身份保持模型的生产质量。

## 关键点预览与性能复测

新增 `landmark-preview-v1` 后，使用同一素材完成 YuNet 五点检测、仿射对齐、源/目标
人脸蒙版求交、Lab 调色与融合。开发中发现并修复 OpenCV `seamlessClone` 会原地改写
目标数组和蒙版视图的问题；修复前会出现矩形污染，现固定回归要求蒙版外背景保持不变。

关键点版没有矩形/椭圆边界，五官位置稳定，但输出更接近两个人脸的传统 morph，身份
保持仍弱于真正的神经换脸。因此它只作为可选实验预览，默认仍为 `preview-v3`，
`high-quality-v1` 在授权模型缺失时明确禁用。

M1 Max、1640 × 2048 PNG、相同输入的 CLI warm 结果：

| 引擎 | 优化前 p50 | 优化后 p50 | 优化后保存阶段 p50 | 文件体积变化 |
| --- | ---: | ---: | ---: | ---: |
| `preview-v3` | 1717.6 ms | 580.5 ms | 147.9 ms | 约 +6.2% |
| `landmark-preview-v1` | 1805.7 ms | 678.9 ms | 149.1 ms | 约 +6.2% |

主要收益来自将无损 PNG 的 `optimize=True` 改为 `compress_level=4`，像素内容不变；同时
移除了开发环境仅用于演示进度的人工等待。真实 API 任务已验证 `engineVersion`、结果、
缓存和 11 个阶段 trace 均可查询。
