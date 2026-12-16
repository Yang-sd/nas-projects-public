# Local AI Model Hub

本地优先的多模型能力中台。当前首个可运行切片包含模型注册、许可证闸门、能力路由、
隐私模式、本地任务状态和一个零依赖 HTTP API；完整路线保留在
[`PROJECT-PLAN.md`](PROJECT-PLAN.md)。

首版目标用户、部署边界、应用数量和初始并发假设记录在
[`docs/PRODUCT_SCOPE.md`](docs/PRODUCT_SCOPE.md)。
术语和架构决策模板分别见 [`docs/GLOSSARY.md`](docs/GLOSSARY.md) 与
[`docs/ADR-000-template.md`](docs/ADR-000-template.md)。

## 运行

```bash
PYTHONPATH=src python3 -m local_ai_model_hub --host 127.0.0.1 --port 8130
```

可用接口：

- `GET /healthz`
- `GET /v1/capabilities`
- `GET /v1/contracts/jobs`
- `GET /v1/contracts/execution-modes`
- `GET /v1/contracts/artifacts`
- `GET /v1/contracts/routing`
- `GET /v1/contracts/application-policy`
- `GET /v1/contracts/api`
- `GET /v1/models`
- `GET /v1/jobs/{id}`
- `POST /v1/models`
- `POST /v1/router/dispatch`
- `POST /v1/jobs/{id}/cancel`
- `POST /v1/jobs/{id}/fail`
- `POST /v1/jobs/{id}/requeue`
- `POST /v1/jobs/claim`
- `POST /v1/jobs/{id}/lease`
- `POST /v1/jobs/{id}/result`
- `POST /v1/jobs/reclaim-expired`
- `POST /v1/jobs/sweep-timeouts`
- `DELETE /v1/models/{id}`
- `DELETE /v1/jobs/{id}`

路由请求示例：

```json
{
  "capability": "text",
  "mode": "privacy",
  "requiredDevice": "metal",
  "maxAttempts": 3,
  "timeoutSeconds": 300,
  "input": {"prompt": "写一个故事大纲"},
  "idempotencyKey": "novel-outline-001"
}
```

`privacy` 模式只选择本地模型。未完成许可证审核、未启用或不支持对应能力的模型不会
进入候选集。任务在内存中调度，状态、租约和结果可通过状态文件持久化；实际模型执行器
仍由后续 Worker 适配器接入。
相同幂等键与相同请求会返回原任务；复用幂等键但改变能力、模式或输入会返回冲突。
路由支持 `auto`、`quality`、`speed`、`privacy` 和 `cost` 模式，并可用
`requiredDevice` 限定 `metal`、`cuda`、`cpu` 等运行设备。
任务失败上报可声明 `retryable`；可重试失败会在 `maxAttempts` 内重新排队，耗尽后
进入 `dead_letter`。超时扫描对 `loading`、`running`、`saving` 任务应用相同规则，
管理员可将 `failed` 或 `dead_letter` 任务重新入队。每次状态变化均保存在任务事件中。
Worker 通过 `/v1/jobs/claim` 获取带过期时间的租约和令牌；未续租的 `loading`、`running`、
`saving` 任务会按同一重试策略自动回队，达到 `maxAttempts` 后进入 `dead_letter`，从而允许
其他 Worker 接管。结果提交必须带 `workerId`、`leaseToken` 和结果幂等键；相同任务和幂等键的
重复提交只返回已保存结果，不会重复生成或改变任务事件。租约、结果和提交键均写入状态文件，
控制面重启后仍可安全恢复。
默认状态原子写入 `data/hub.json` 并保留 `.bak` 回滚副本。活跃任务引用的
模型不能删除，任务必须进入完成、失败或取消终态后才能删除；可用 `--data`
指定其他状态文件。

## 验证

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
