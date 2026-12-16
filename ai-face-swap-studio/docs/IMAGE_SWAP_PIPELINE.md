# 图片换脸任务链路

## 当前引擎边界

当前默认 `FACE_SWAP_ENGINE=preview`，使用 OpenCV Haar 人脸定位与 Pillow/OpenCV 本地预览合成。它用于验证素材校验、任务队列、进度、参数、缓存、历史记录、结果预览和下载的完整工程链路，不代表最终 AI 身份换脸质量。

安装清单中已校验的 YuNet 后，可显式选择 `landmark-preview-v1`。该模式使用五点关键点对齐、源/目标蒙版交集和局部 Lab 调色，减少固定框错位，但仍是传统图像融合，不能替代神经身份模型。`high-quality-v1` 在授权模型与适配器缺失时由 API 直接拒绝。

生产级身份模型应通过 worker 引擎适配层接入 InsightFace/ONNX 等经过验证的推理实现，并单独管理模型权重、GPU 运行时和授权合规要求。未安装对应引擎时 worker 会明确返回 `engine_not_configured`，不会静默降级或冒充 AI 推理结果。

## 任务流程

1. 前端选择 1 至 8 张 PNG、JPG 或 WebP 源图和一个已检测人脸。
2. API 校验状态、格式、边长和总像素，保存强度、融合与输出格式快照。
3. Worker 原子领取队列任务，按任务记录的不可变引擎版本执行并逐阶段写入进度和耗时 trace。
4. 缓存键由源图、人脸、参数和引擎版本共同计算；命中时复制已有结果。
5. 新结果写入 `Asset` 和 `Creation`，自动出现在 My Creations。
6. 失败任务可重新排队，等待中或处理中任务可取消。

## 阶段 Trace 与资源遥测

`TaskStageTrace` 为每个 attempt 保存 `queue`、任务读取、缓存、引擎准备、检测、对齐、
协调、融合、编码/保存、结果读取和数据库持久化阶段。阶段耗时使用单调时钟；墙钟时间只
用于开始/结束时间戳。每条记录包含引擎、流水线、Provider、输入尺寸、请求人脸数，以及
阶段开始和结束时的进程 RSS/CPU、系统 CPU/内存和磁盘可用量。缓存复制与真实引擎执行
使用不同阶段，可直接区分。

生产 Worker 在阶段边界采样，避免高频遥测影响任务；离线 Benchmark Runner 以 20 ms
间隔采样峰值 RSS。Trace 通过任务 API 的 `performance.stages` 返回，随对应任务和 attempt
保留，任务删除时由外键级联清理。日志和 trace 不写原图内容或人脸 embedding。

## 模型管理

```bash
python scripts/model_manager.py list
python scripts/model_manager.py install yunet-2023mar
python scripts/model_manager.py verify yunet-2023mar
```

模型二进制保存在 `storage/data/models`，不进入 Git 或默认镜像。许可边界见
`docs/MODEL_LICENSE_POLICY.md`，引擎决策见 `docs/ADR_HIGH_QUALITY_ENGINE.md`。

## 基准测试

`scripts/benchmark_engine.py` 可直接运行图片引擎，区分预热与正式次数并输出 JSON 报告；
`scripts/benchmark_suite.py` 支持固定顺序、筛选和断点续跑。任务 API 同时返回总耗时和
每阶段 trace。PNG 使用无损中等压缩，替代耗时较高的
`optimize=True`；公共领域 2K 样本中，`preview-v3` p50 从约 1.72 秒降至 0.58 秒，文件
体积约增加 6%。

## 默认限制

- 单次批量最多 20 个 API 任务，页面一次最多选择 8 张源图。
- 上传文件最大 50 MB。
- 图片最大边长 8192 像素，总像素不超过 3200 万。
- Worker 默认将处理边长限制为 2048 像素。
