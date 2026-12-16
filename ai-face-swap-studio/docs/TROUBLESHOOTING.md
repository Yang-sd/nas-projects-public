# 故障排查

## 页面显示服务离线

检查 `http://127.0.0.1:8000/healthz`，再查看 `storage/data/logs/api.log`。

## 任务一直等待

运行 `scripts/start-worker.sh`，检查 worker 日志和 Settings 的队列深度。

Worker 启动时会检查遗留的 `processing` 任务。首次中断会增加 attempt 并重新排队；达到
`WORKER_MAX_ATTEMPTS` 后任务以 `worker_interrupted` 结束，需要人工确认输入和运行环境后
再从界面重试。

## 推理资源或 Provider 失败

- `resource_unavailable`：可用内存或磁盘低于 `.env` 中的 Worker 下限，释放资源后重试。
- `provider_unavailable`：配置的推理 Provider 无法创建或执行 Session，检查模型与设备。
- `out_of_memory`：本次推理触发内存不足；Worker 已清空模型 Session，降低分辨率或并发后重试。

这些故障不会生成作品记录，未完成输出文件会被清理。

## 视频失败

确认格式为 MP4、MOV 或 AVI，时长不超过 60 秒，磁盘有足够临时空间。

## 恢复失败

停止全部服务，确认备份包含 `manifest.json`、数据库文件和 `media.tar.gz`。
