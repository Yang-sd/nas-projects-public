# Changelog

## Unreleased

- 增加显式 Preview、Landmark Preview、High Quality 引擎能力协议，禁用未授权模式。
- 增加带许可、来源、大小和 SHA-256 的模型清单及显式模型管理器。
- 接入 MIT 许可 OpenCV YuNet 五点检测和实验性关键点预览，不替代神经身份模型。
- 增加任务阶段 trace、API 总耗时与无界面 Benchmark Runner。
- 优化无损 PNG 保存，公共领域 2K 基准由约 1.7-1.8 秒降到约 0.58-0.68 秒。
- 缓存键加入流水线版本、模型 SHA 与 Provider，任务、作品和导出返回可审计 provenance。
- Benchmark Runner 增加 Git/环境快照、失败记录、RSS/CPU/I/O 与 JSONL/CSV 历史。
- 增加 Vitest 组件测试、Playwright 全一级路由与移动端回归、性能门槛和测试矩阵。
- 增加 Commons 许可校验的数据集生成器、100 个图片用例、8 个 GIF 用例与独立 SHA 校验器。

## 0.1.0 - 2026-08-07

- 完成作品、上传和人脸资源库。
- 完成图片、视频与 GIF 本地任务链路。
- 添加 AI Tools、队列、资源监控、设置与数据导出。
- 添加 Docker、一键启动、备份恢复和维护文档。
- 升级 preview-v3，以 OpenCV 实际人脸框和 seamlessClone 泊松融合替代固定位置合成。
