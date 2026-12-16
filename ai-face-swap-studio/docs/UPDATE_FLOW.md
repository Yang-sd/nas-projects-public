# 更新流程

1. 执行 `scripts/backup.sh` 创建数据库与媒体快照。
2. 执行 `scripts/update.sh` 拉取代码、安装依赖并构建前端。
3. 运行 Pytest、Ruff 和前端构建。
4. 重启 API 与 worker，检查健康接口和资源监控。
5. 出现回归时执行 `scripts/restore.sh <备份目录>`。
