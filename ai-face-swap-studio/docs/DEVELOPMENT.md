# 开发说明

## 环境要求

- Node.js 20+
- pnpm 9+
- Python 3.11+
- SQLite 3；部署 PostgreSQL 时使用 PostgreSQL 16+

## 检查命令

```bash
pnpm --dir frontend typecheck
pnpm --dir frontend build
ruff check backend worker tests
pytest
python -m worker.app.main --once
```

## API 响应

成功和失败都使用同一结构：

```json
{
  "ok": true,
  "data": {},
  "error": null,
  "meta": {}
}
```

错误时 `ok` 为 `false`，`error` 包含稳定 `code` 和用户可读 `message`。

## 数据库切换

开发默认值：

```text
DATABASE_URL=sqlite:///./storage/database/app.db
```

PostgreSQL 示例：

```text
DATABASE_URL=postgresql+psycopg://face_swap:<password>@127.0.0.1:5432/face_swap
```

模型不使用 SQLite 专属字段，测试会把所有表编译为 PostgreSQL DDL，提前发现方言不兼容。

