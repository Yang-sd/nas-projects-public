# 本地文件存储目录规划

状态：已确认  
对应节点：P-014「12.建立本地文件存储目录规划」  
确认日期：2026-08-06

```text
storage/
├── database/
│   └── app.db
└── data/
    ├── uploads/
    │   ├── source/
    │   └── faces/
    ├── creations/
    ├── thumbnails/
    ├── temp/
    └── logs/
```

## 目录规则

- `database`：开发 SQLite 文件；PostgreSQL 部署时可以为空。
- `uploads/source`：用户上传的原始创作素材。
- `uploads/faces`：人脸资料来源图和引擎文件。
- `creations`：成功任务生成的最终文件。
- `thumbnails`：可以重新生成的预览图。
- `temp`：上传分片和处理中间文件，任务结束后清理。
- `logs`：Worker 和媒体引擎日志，不保存敏感图片内容。

## 命名和引用

- 磁盘文件名使用 UUID，不直接使用用户文件名。
- 数据库保存相对 `STORAGE_ROOT` 的 `storageKey`，不保存机器绝对路径。
- 原始文件名只作为元数据和下载文件名。
- 写入采用临时文件加原子重命名，数据库提交前验证最终文件存在。

## 生命周期

1. 上传先写入 `temp`，校验通过后移动到 `uploads`。
2. Worker 结果先写入 `temp`，编码完成后移动到 `creations`。
3. 缩略图丢失时按需重建，不影响原文件。
4. 删除先检查数据库引用，文件清理成功后再完成记录状态迁移。
5. 备份至少包含数据库、`uploads` 和 `creations`；`thumbnails`、`temp` 和 `logs` 可排除。

## 安全限制

- API 只接受允许的图片格式和大小。
- 所有路径在服务端生成并校验位于 `STORAGE_ROOT` 内。
- 不执行用户上传文件，不信任文件扩展名。
- 下载接口使用数据库记录定位文件，不能接收任意文件路径。

