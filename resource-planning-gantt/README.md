# Resource Planning Gantt Chart

一个面向中小团队、交付负责人、PM/PMO 的人力资源项目排期工作台。项目把团队、成员、项目周期、优先级、状态、操作记录统一放在一个可部署的前后端分离系统里，帮助团队快速判断谁在负责什么、项目排到哪一天、哪些任务需要转交或调整。

## 项目能做什么

- 资源排期：用甘特图按天查看项目周期，支持双周和一个月时间范围切换。
- 项目调整：支持项目拖动、首尾拉伸、上下移动负责人，以及组织管理中的项目转交。
- 组织管理：维护团队、成员、负责人关系，团队负责人和管理员才可进入组织管理。
- 账号权限：统一账号中心登录，Gantt 只保存影子账号用于角色权限和操作审计；普通成员只能看/用与自己相关的核心功能。
- 个人资料：用户可修改姓名、密码、文字头像，并上传 PNG/JPG/WebP/GIF 头像，最大 10MB。
- 记录中心：展示版本更新记录和操作记录，关键 CRUD、导出、查看动作都会写入后端。
- 数据导出：可导出当前 MySQL 数据快照 JSON，便于备份和排查。
- Docker 部署：提供 Docker Compose 和纯 Docker 两种部署方式。

## 技术架构

- 前端：React 19 + TypeScript + Vite
- 静态服务：Nginx，反向代理 `/api`
- 后端：Flask + SQLAlchemy + Alembic + Gunicorn
- 数据库：MySQL 8；NAS 轻量部署复用现有 MySQL 实例，避免额外 PostgreSQL 常驻资源
- 部署形态：三容器，`web` + `api` + `mysql`

更多细节见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 一键部署

如果机器已经安装 Docker，最快的方式是直接运行单容器镜像：

```bash
docker volume create resource-planning-data
docker run -d \
  --name resource-planning \
  -p 8080:8080 \
  -v resource-planning-data:/var/lib/mysql \
  ghcr.io/yang-sd/resource-planning-gantt-chart:latest
```

访问地址：

```text
http://127.0.0.1:8080
```

如果你是从源码部署，也可以使用纯 Docker 脚本：

```bash
git clone git@github.com:Yang-sd/Resource_Planning_Gantt_Chart-.git
cd Resource_Planning_Gantt_Chart-
bash scripts/docker-up.sh
```

当前功能分支的 GitHub Actions 会先发布 `single-container` 测试标签；合并到 `main` 后会发布 `latest` 稳定标签。

默认访问地址：

```text
前端：http://127.0.0.1:8080
后端：http://127.0.0.1:8000/api/health
MySQL：127.0.0.1:3306
```

如果 `8080` 已被占用，可以指定端口：

```bash
WEB_PORT=8081 bash scripts/docker-up.sh
```

更多部署、升级、停止和清理说明见 [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)。

## 统一账号

生产模式统一从 `https://gantt.example.com/sso/login` 登录。账号中心使用独立 SQLite 会话库和 HttpOnly、跨子域 Cookie，Gantt 业务库不再保存可用的项目登录密码。

首次创建或轮换统一账号：

```bash
ACCOUNT_PASSWORD='use-a-strong-password' \
  python -m backend.manage set-account-center-user --username exampleuser --role admin
```

生产环境不要把真实密码写入 Git、镜像或前端。新增成员只创建 Gantt 影子账号，真实账号和密码应在统一账号中心维护。

## 本地开发

前端开发：

```bash
pnpm install
pnpm dev
```

后端开发：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements-dev.txt
python -m backend.manage init-db
gunicorn --bind 0.0.0.0:8000 backend.wsgi:app
```

前端开发地址：

```text
http://127.0.0.1:5173
```

## 测试

```bash
pnpm lint
pnpm build
.venv/bin/pytest backend/tests -q
WEB_PORT=8081 bash scripts/docker-smoke.sh
```

后端测试使用真实 MySQL 容器，不用 SQLite 替代。完整测试说明见 [docs/TESTING.md](docs/TESTING.md)。

## 常用命令

| 场景 | 命令 |
| --- | --- |
| 拉镜像单容器运行 | `docker run -d --name resource-planning -p 8080:8080 -v resource-planning-data:/var/lib/mysql ghcr.io/yang-sd/resource-planning-gantt-chart:latest` |
| 源码构建单容器 | `bash scripts/docker-single-up.sh` |
| 停止源码单容器 | `bash scripts/docker-single-down.sh` |
| 单容器冒烟测试 | `bash scripts/docker-single-smoke.sh` |
| 纯 Docker 启动 | `bash scripts/docker-up.sh` |
| 指定前端端口启动 | `WEB_PORT=8081 bash scripts/docker-up.sh` |
| 停止并删除容器，保留 MySQL 数据 | `bash scripts/docker-down.sh` |
| 停止并删除容器，同时清空 MySQL 数据卷 | `bash scripts/docker-down.sh --purge-data` |
| Docker 冒烟测试 | `WEB_PORT=8081 bash scripts/docker-smoke.sh` |
| Compose 启动 | `docker compose up --build -d` |
| Compose 停止 | `docker compose down` |

## 文档目录

- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)：部署、升级、停止、清理、端口配置。
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)：系统架构、数据模型、API、权限说明。
- [docs/TESTING.md](docs/TESTING.md)：测试策略、命令、验收清单。
- [docs/CHANGELOG.md](docs/CHANGELOG.md)：版本迭代记录。
- [docs/product-uiux-dev-plan.md](docs/product-uiux-dev-plan.md)：产品定位与 UI/UX 设计原则。
