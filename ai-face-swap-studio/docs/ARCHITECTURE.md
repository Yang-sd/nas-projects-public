# 工程架构

## 目录职责

| 目录 | 职责 | 运行方式 |
| --- | --- | --- |
| `frontend` | React 页面、路由、组件和 API 客户端 | Vite |
| `backend` | HTTP API、配置、数据库和存储状态 | Uvicorn |
| `worker` | 轮询任务并执行媒体处理 | Python module |
| `storage` | SQLite、上传文件、缩略图、结果和临时文件 | 本地目录/NAS Volume |
| `tests` | API、数据库兼容性和 Worker 测试 | Pytest |

## 请求链路

```text
Browser
  -> Vite / static frontend
  -> FastAPI /api/v1
  -> SQLAlchemy
  -> SQLite (development) or PostgreSQL (deployment)
  -> storage/data

Worker
  -> SQLAlchemy queued tasks
  -> versioned image/video processing engine
  -> storage/data/creations
  -> task and creation records
```

前端只访问 API，不直接访问数据库绝对路径。后端负责元数据和文件生命周期，Worker 只处理任务，不提供公网端口。

`/api/v1/performance/estimate` 使用 `benchmarks/image-eta-model.json` 的保守实测桶，按性能预设、
处理边长、人脸数和输出格式返回 ETA、峰值内存与预算状态。任务快照保存同一预设和
`processMaxSide`，避免前端估算与 Worker 实际执行参数漂移。

## Worker 故障边界

- 队列使用状态条件更新原子 claim；单 Worker 重启时，未完成任务最多自动回收一次，达到
  `WORKER_MAX_ATTEMPTS` 后以 `worker_interrupted` 失败，不会永久卡在 processing。
- 推理前检查可用内存和磁盘下限。资源不足、Provider 不可用和 OOM 分别记录
  `resource_unavailable`、`provider_unavailable` 和 `out_of_memory`，不写入 Creation。
- 模型 Session 在同一进程内按模型路径复用；Provider/OOM 故障会清空缓存，避免继续复用
  损坏或失效的运行时状态。
- 每次尝试保留 queue、各处理阶段、资源快照和失败码。输出只在文件读取成功后与任务、
  Asset、Creation 一起持久化；失败时清理未完成结果文件。
