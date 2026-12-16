# AI Face Swap Studio

个人使用的 AI 换脸创作平台，面向已获得素材授权的图片、视频和 GIF 创作。

项目按[想法台项目节点](https://ideas.example.com/#/idea/21ec23a5-f609-4a56-a59d-b766c915a8e1)逐期推进。当前工程包含 React + TypeScript 前端、FastAPI 后端、Python Worker、SQLAlchemy 数据层和本地文件存储。

## 项目结构

```text
frontend/    React、TypeScript、Vite 和页面路由
backend/     FastAPI、统一响应、数据库和系统 API
worker/      独立后台任务进程
storage/     SQLite、上传文件、结果和临时文件
tests/       API、数据库和 Worker 测试
docs/        产品蓝图、架构和开发文档
```

## 本地启动

```bash
cp .env.example .env
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
pnpm --dir frontend install
```

启动后端：

```bash
source .venv/bin/activate
uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```

启动前端：

```bash
pnpm --dir frontend dev --host 127.0.0.1 --port 5173
```

启动 Worker：

```bash
source .venv/bin/activate
python -m worker.app.main
```

前端地址：<http://127.0.0.1:5173>

API 文档：<http://127.0.0.1:8000/docs>

健康检查：<http://127.0.0.1:8000/healthz>

默认启用 `PRIVATE_LOCAL_MODE=true`。该模式删除公网发布、多人内测、人工发布签名和
生产部署等项目门禁，允许本人直接使用 Preview/Landmark 引擎；系统仍保留模型许可证、
素材授权、路径隔离、失败回退和本地数据删除约束。它不代表高质量模型或公开服务已经验收。

## 验证与基准

```bash
.venv/bin/python -m ruff check backend worker scripts tests
.venv/bin/python -m pytest -q
pnpm --dir frontend test
pnpm --dir frontend test:e2e
pnpm --dir frontend typecheck
pnpm --dir frontend build
```

使用固定公共领域样本运行可复现性能基准：

```bash
.venv/bin/python scripts/benchmark_engine.py \
  --dataset benchmarks/datasets/public-domain-v1.json \
  --case obama-target-biden-identity \
  --engine-version preview-v3 \
  --output storage/data/benchmarks/preview.png \
  --report storage/data/benchmarks/preview.json
```

Runner 会生成完整 JSON 报告，并向 `storage/data/benchmarks/benchmark-runs.jsonl` 和
`benchmark-runs.csv` 追加每轮耗时、阶段、RSS、CPU、I/O、模型与流水线 provenance。

构建并校验扩展公共领域回归集：

```bash
.venv/bin/python scripts/build_public_domain_dataset.py
.venv/bin/python scripts/validate_benchmark_dataset.py \
  storage/data/benchmarks/datasets/public-domain-v1-expanded.json
```

生成器通过 Wikimedia Commons API 复核许可，当前固定 10 个源肖像、100 个图片用例和
8 个 GIF 用例。媒体保存在忽略的 benchmark 存储目录，Git 只保存种子、生成规则、质量
门槛和评分表模板。

验证完成后先预览、再删除公共测试媒体及其工作区派生记录；JSON、JSONL、CSV 报告和
许可元数据会保留：

```bash
.venv/bin/python scripts/cleanup_test_media.py --dry-run
.venv/bin/python scripts/cleanup_test_media.py --confirm
```

按标签或用例运行可续跑 Suite：

```bash
.venv/bin/python scripts/benchmark_suite.py \
  --dataset storage/data/benchmarks/datasets/public-domain-v1-expanded.json \
  --engine-version preview-v3 \
  --engine-version landmark-preview-v1 \
  --tag low_light \
  --run-id low-light-v1

# 中断后使用完全相同的配置继续
.venv/bin/python scripts/benchmark_suite.py \
  --dataset storage/data/benchmarks/datasets/public-domain-v1-expanded.json \
  --engine-version preview-v3 \
  --engine-version landmark-preview-v1 \
  --tag low_light \
  --run-id low-light-v1 \
  --resume
```

同一 `runId` 默认拒绝覆盖；Suite 固定随机顺序，支持 case glob、标签、Provider、数量和
参数筛选，并持续写入实验 manifest、逐例 JSONL/CSV、独立报告与汇总。

## 配置

开发环境默认使用 `storage/database/app.db`。将 `DATABASE_URL` 改成 PostgreSQL URL 即可使用同一套模型连接 PostgreSQL。

所有配置见 [`.env.example`](.env.example)，目录和数据生命周期见[存储目录规划](docs/STORAGE_LAYOUT.md)。

## 文档

- [第一版产品范围](docs/V1_SCOPE.md)
- [视觉参数表](docs/VISUAL_PARAMETERS.md)
- [页面路由图](docs/ROUTES.md)
- [导航信息架构](docs/NAVIGATION_IA.md)
- [页面状态表](docs/PAGE_STATES.md)
- [第一版数据模型](docs/DATA_MODEL.md)
- [工程架构](docs/ARCHITECTURE.md)
- [开发说明](docs/DEVELOPMENT.md)
- [存储目录规划](docs/STORAGE_LAYOUT.md)
- [全局页面框架](docs/UI_FOUNDATION.md)
- [图片换脸任务链路](docs/IMAGE_SWAP_PIPELINE.md)
- [用户使用说明](docs/USER_GUIDE.md)
- [隐私说明](docs/PRIVACY.md)
- [更新流程](docs/UPDATE_FLOW.md)
- [故障排查](docs/TROUBLESHOOTING.md)
- [开放许可肖像测试报告](docs/OPEN_IMAGE_TEST_REPORT.md)
- [模型许可决策](docs/MODEL_LICENSE_POLICY.md)
- [效果与性能测试规范](docs/QUALITY_BENCHMARK_SPEC.md)
- [Apple M1 Max 性能矩阵](docs/M1_DEVICE_MATRIX.md)
- [preview-v3 固定基线](docs/PREVIEW_V3_BASELINE.md)
- [高质量引擎架构决策](docs/ADR_HIGH_QUALITY_ENGINE.md)
- [性能门槛](benchmarks/performance-budget.yml)
- [质量门槛](benchmarks/quality-thresholds.yml)
- [全路由测试矩阵](benchmarks/test-matrix.yml)
