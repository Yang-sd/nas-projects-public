from __future__ import annotations

import secrets

from datetime import date, datetime

from flask import current_app
from werkzeug.security import generate_password_hash

from .extensions import db
from .models import Account, Member, OperationRecord, ReleaseRecord, Task, Team
from .services import now_local


SEEDED_RELEASE_RECORDS = [
    {
        "id": "release-24",
        "version": "v1.11.2",
        "updated_at": datetime(2026, 5, 5, 8, 21),
        "features": [
            "修复刷新页面后前端没有主动读取 HttpOnly 登录 Cookie，导致已登录用户仍被带回登录页的问题。",
            "刷新进入页面时先恢复当前账号，会话有效则直接进入项目排期工作台。",
        ],
    },
    {
        "id": "release-23",
        "version": "v1.11.1",
        "updated_at": datetime(2026, 5, 5, 8, 6),
        "features": [
            "资源排期项目条交互升级为 Pointer Events，手机触控也可以拖动项目、上下移交成员和调整排期。",
            "移动端项目条两端拉伸手柄改为常显大触控区，降低误触和点不到的问题。",
            "移动端选中项目后新增编辑、删除快捷操作，解决手机无法使用右键菜单删除项目的问题。",
        ],
    },
    {
        "id": "release-22",
        "version": "v1.11.0",
        "updated_at": datetime(2026, 5, 5, 7, 50),
        "features": [
            "新增移动端响应式适配，手机访问时左侧导航压缩为顶部横向入口，减少首屏占用。",
            "总览项目清单在小屏下改为卡片式信息结构，项目、负责人、状态、优先级、周期和里程碑更容易阅读。",
            "资源排期时间轴在手机上支持横向平滑滚动，避免 14 天或一个月视图被硬挤到一屏。",
            "组织管理、记录中心和弹窗在移动端调整为更适合触控的卡片、横向列表和底部弹层。",
        ],
    },
    {
        "id": "release-21",
        "version": "v1.10.3",
        "updated_at": datetime(2026, 5, 5, 7, 20),
        "features": [
            "登录页移除默认账号密码展示，并改为空账号空密码输入，避免公网入口泄露测试口令。",
            "登录态迁移为 HttpOnly Cookie，前端不再把长期 token 存到 localStorage，降低脚本读取风险。",
            "后端新增登录失败限流、安全响应头和请求体大小限制，降低暴力尝试、点击劫持和异常大请求风险。",
            "管理员初始密码改为环境变量控制，并补充命令行改密工具，生产环境无需把真实密码写入代码。",
        ],
    },
    {
        "id": "release-20",
        "version": "v1.10.2",
        "updated_at": datetime(2026, 5, 4, 22, 20),
        "features": [
            "优化记录中心删除归档详情，改为按成员分组展示对应负责项目。",
            "每个归档项目补充日期、优先级和状态，方便回溯删除前的人力分工关系。",
        ],
    },
    {
        "id": "release-19",
        "version": "v1.10.1",
        "updated_at": datetime(2026, 5, 4, 20, 10),
        "features": [
            "删除项目组时新增二次确认，明确提示组内成员和对应项目是否同步删除，避免误删。",
            "确认删除后会先把团队、成员和项目核心字段归档到记录中心，保留历史追溯入口。",
            "记录中心新增“历史删除组人项目”下拉视图，可查看删除时间、操作人、项目组和归档明细。",
        ],
    },
    {
        "id": "release-18",
        "version": "v1.10.0",
        "updated_at": datetime(2026, 5, 4, 18, 35),
        "features": [
            "修复资源排期中同一成员的非重叠项目仍被强制上下堆叠的问题，现在会自动复用同一泳道，只有时间冲突才上下排列。",
            "修复节假日斜纹铺满空白时间轴的问题，休息日提示只保留在跨节假日项目条内部，页面干扰更少。",
            "新增 NAS 轻量部署模式和 PostgreSQL 公共数据库适配，修复 Synology Python 3.8 下类型标注、zoneinfo 和 token 解析兼容问题。",
            "新增 PostgreSQL 表和字段中文注释，数据库工具中可直接查询项目数据字典。",
        ],
    },
    {
        "id": "release-17",
        "version": "v1.9.1",
        "updated_at": datetime(2026, 4, 30, 15, 30),
        "features": [
            "资源排期新增工作日折算口径，项目条保留自然起止日期，同时展示默认可执行工作日与休息日数量。",
            "跨节假日项目会在任务条内部用斜纹切出默认不可执行区间，帮助识别五一等假期对交付节奏的影响。",
            "空白时间轴不再铺满节假日斜纹，节假日说明保留请假、加班应作为人员日历例外维护的产品规则。",
        ],
    },
    {
        "id": "release-16",
        "version": "v1.9.0",
        "updated_at": datetime(2026, 4, 26, 21, 10),
        "features": [
            "组织管理中的团队项目和成员负责项目卡片新增“转交”按钮，可直接把项目交给新的负责人。",
            "项目转交会自动同步项目所属团队，并在保存后切换到新负责人详情，降低找项目和确认归属的成本。",
            "补齐 README、部署文档、架构说明、测试说明、版本记录和 Docker 脚本注释，方便后续拉取代码后一键部署。",
        ],
    },
    {
        "id": "release-15",
        "version": "v1.8.0",
        "updated_at": datetime(2026, 4, 26, 18, 40),
        "features": [
            "个人资料弹窗支持上传 PNG、JPG、WebP 和 GIF 头像，单个文件最大 10MB，并持久化到 MySQL。",
            "头像改为独立图片接口加载，首屏基础数据只返回头像 URL，避免大图片拖慢 bootstrap。",
            "修改密码流程移除当前密码输入框，只需要填写新密码并确认，账号卡片和成员头像同步支持图片展示。",
        ],
    },
    {
        "id": "release-14",
        "version": "v1.7.1",
        "updated_at": datetime(2026, 4, 26, 12, 20),
        "features": [
            "新建成员时自动创建登录账号，初始密码随机生成，并在组织管理保存后直接提示账号信息。",
            "底部当前账号卡片支持点击打开个人资料弹窗，可修改姓名、头像文字和自己的登录密码。",
            "个人资料保存会同步成员档案、团队负责人名称和操作记录，避免账号信息与排期成员信息不一致。",
        ],
    },
    {
        "id": "release-13",
        "version": "v1.7.0",
        "updated_at": datetime(2026, 4, 26, 10, 30),
        "features": [
            "新增账号登录与角色权限体系，管理员账号拥有全部操作能力，成员账号与人员档案绑定。",
            "组织管理入口仅对管理员与团队负责人开放，团队与成员写入接口同步加入后端权限校验。",
            "导航支持独立页面地址，修复总览 tooltip 被遮挡和浏览器标签图标缓存不更新的问题。",
        ],
    },
    {
        "id": "release-12",
        "version": "v1.6.3",
        "updated_at": datetime(2026, 4, 22, 21, 50),
        "features": [
            "总览页项目表头与数据列重新统一列宽和内边距，负责人、状态、优先级、周期、里程碑对齐更稳定。",
            "项目清单增加更清晰的行区分样式，列表浏览时更容易锁定当前行，减少看错行的情况。",
        ],
    },
    {
        "id": "release-11",
        "version": "v1.6.2",
        "updated_at": datetime(2026, 4, 22, 21, 36),
        "features": [
            "左侧导航顺序微调，将组织管理入口下移一位，浏览路径更贴近先排期后管理的使用节奏。",
            "记录中心继续补齐最新页面调整，确保本地版本历史与当前界面保持一致。",
        ],
    },
    {
        "id": "release-10",
        "version": "v1.6.1",
        "updated_at": datetime(2026, 4, 22, 21, 28),
        "features": [
            "组织管理页移除成员周容量字段，成员清单、成员详情与成员编辑表单统一精简。",
            "成员编辑仅保留姓名、角色、所属团队和头像文字四个核心信息，减少无效维护项。",
            "成员信息卡片与详情指标重新收敛，只保留当前管理动作真正需要的内容。",
        ],
    },
    {
        "id": "release-9",
        "version": "v1.6.0",
        "updated_at": datetime(2026, 4, 22, 21, 5),
        "features": [
            "资源排期改为固定工作台布局，顶部筛选与日期头常驻，纵向浏览时不再带着整页一起滚动。",
            "成员行支持从左侧姓名区域直接左键拖拽调整上下顺序，排期视图与成员管理顺序同步。",
            "资源排期纵向滚动条改为隐藏式滚动，保留触控板与鼠标滚动体验，页面右侧不再出现明显长滚动条。",
        ],
    },
    {
        "id": "release-8",
        "version": "v1.5.0",
        "updated_at": datetime(2026, 4, 22, 20, 10),
        "features": [
            "总览页改为固定工作台布局，压缩顶部统计、筛选与表格行高，页面整体不再上下滚动。",
            "组织管理页与总览页统一改为局部滚动结构，团队列表与关联项目支持在各自区域内独立滚动。",
            "左侧导航精简为总览、组织管理、资源排期与记录中心四个主入口，并补齐记录中心版本更新记录。",
        ],
    },
    {
        "id": "release-7",
        "version": "v1.4.0",
        "updated_at": datetime(2026, 4, 22, 18, 20),
        "features": [
            "组织管理从弹窗迁移为独立页面，统一为团队视图与成员视图双工作台。",
            "团队与成员管理改为左侧目录加右侧详情编辑的主从结构，并补充搜索、筛选计数与安全删除校验。",
            "组织管理页头部信息、统计卡片与操作区重新梳理，新增成员入口移动到团队详情操作区。",
        ],
    },
    {
        "id": "release-6",
        "version": "v1.3.0",
        "updated_at": datetime(2026, 4, 22, 11, 40),
        "features": [
            "法定节假日默认标记，并补充调休工作日展示，支持在排期中直接识别休假与补班日期。",
            "总览列表支持批量选择与批量删除，记录中心可追踪对应的增删改与导出动作。",
            "项目清单补齐项目执行周期列，并继续优化优先级标签、行内信息密度和负责人识别效率。",
        ],
    },
    {
        "id": "release-5",
        "version": "v1.2.0",
        "updated_at": datetime(2026, 4, 21, 22, 10),
        "features": [
            "项目条支持停留提示、整体拖动、首尾拉伸与上下移动负责人，排期调整更接近真实甘特交互。",
            "资源排期支持按天丝滑横向浏览，优化触控板与鼠标横向滑动并降低浏览器误回退。",
            "日期展示补充月份信息，今天日期加入淡色高亮，并把默认时间窗口收敛到更适合日常查看的短周期视图。",
        ],
    },
    {
        "id": "release-4",
        "version": "v1.1.0",
        "updated_at": datetime(2026, 4, 21, 19, 20),
        "features": [
            "资源排期支持按天丝滑横向浏览，优化触控板与鼠标横向滑动并降低浏览器误回退。",
            "项目条支持停留提示、整体拖动、首尾拉伸和上下换负责人，今天日期增加淡色高亮。",
            "导航与总览信息密度同步优化，项目清单新增项目执行周期列并提升优先级标签可读性。",
        ],
    },
    {
        "id": "release-3",
        "version": "v1.0.0",
        "updated_at": datetime(2026, 4, 21, 13, 30),
        "features": [
            "新增记录中心页面，支持按下拉框切换更新记录与操作记录。",
            "组织管理支持团队与成员的新增、编辑、删除与安全校验。",
            "甘特图项目条统一按照 P0 - P5 优先级颜色进行展示。",
        ],
    },
    {
        "id": "release-2",
        "version": "v0.9.0",
        "updated_at": datetime(2026, 4, 20, 17, 50),
        "features": [
            "月度资源排期视图支持整月日期展示与前后月份切换。",
            "支持在空白日期区域拖拽创建项目周期，并直接绑定负责人。",
            "Docker 本地部署链路可用，支持直接在本机容器中运行。",
        ],
    },
    {
        "id": "release-1",
        "version": "v0.8.0",
        "updated_at": datetime(2026, 4, 19, 16, 20),
        "features": [
            "页面整体切换为 Figma gantt dashboard 风格的中文业务界面。",
            "项目详情编辑、本地保存与基础筛选能力完成。",
            "团队、成员、项目三层数据结构完成建模。",
        ],
    },
]


def _seed_default_accounts() -> None:
    """Create the first login accounts when the auth table is empty."""

    if db.session.query(Account.id).first() is not None:
        return

    current_time = now_local()
    account_specs = [
        {
            "id": "account-admin",
            "username": "admin",
            "password": current_app.config["ADMIN_INITIAL_PASSWORD"],
            "role": "admin",
            "member_id": None,
            "display_name": "管理员",
            "avatar": "管",
        },
        {
            "id": "account-linqing",
            "username": "linqing",
            "password": secrets.token_urlsafe(32),
            "role": "team_lead",
            "member_id": "linqing",
            "display_name": None,
            "avatar": None,
        },
        {
            "id": "account-zhouyi",
            "username": "zhouyi",
            "password": secrets.token_urlsafe(32),
            "role": "team_lead",
            "member_id": "zhouyi",
            "display_name": None,
            "avatar": None,
        },
        {
            "id": "account-xuheng",
            "username": "xuheng",
            "password": secrets.token_urlsafe(32),
            "role": "team_lead",
            "member_id": "xuheng",
            "display_name": None,
            "avatar": None,
        },
        {
            "id": "account-mina",
            "username": "mina",
            "password": secrets.token_urlsafe(32),
            "role": "member",
            "member_id": "mina",
            "display_name": None,
            "avatar": None,
        },
    ]

    existing_member_ids = {
        member_id
        for (member_id,) in db.session.query(Member.id).filter(Member.id.in_(["linqing", "zhouyi", "xuheng", "mina"]))
    }
    accounts = []

    for spec in account_specs:
        member_id = spec["member_id"]
        if member_id is not None and member_id not in existing_member_ids:
            continue

        accounts.append(
            Account(
                id=spec["id"],
                username=spec["username"],
                password_hash=generate_password_hash(spec["password"], method="pbkdf2:sha256"),
                role=spec["role"],
                display_name=spec["display_name"],
                avatar=spec["avatar"],
                member_id=member_id,
                is_active=True,
                created_at=current_time,
                updated_at=current_time,
            )
        )

    db.session.add_all(accounts)


def _backfill_account_profiles() -> None:
    """Fill profile fields for databases created before editable profiles."""

    for account in db.session.query(Account).all():
        if account.member is not None:
            account.display_name = None
            account.avatar = None
            continue

        if not account.display_name:
            account.display_name = "管理员" if account.role == "admin" else account.username
        if not account.avatar:
            account.avatar = (account.display_name or account.username or "用")[:1]
        account.updated_at = now_local()


def _seed_missing_release_records() -> None:
    """Append release records that are newer than an existing database seed."""

    existing_versions = {version for (version,) in db.session.query(ReleaseRecord.version).all()}
    missing_records = [
        ReleaseRecord(**record)
        for record in SEEDED_RELEASE_RECORDS
        if record["version"] not in existing_versions
    ]
    db.session.add_all(missing_records)


def seed_database() -> None:
    has_any_data = db.session.query(Team.id).first() is not None
    if has_any_data:
        _seed_missing_release_records()
        _seed_default_accounts()
        _backfill_account_profiles()
        db.session.commit()
        return

    teams = [
        Team(
            id="strategy",
            name="产品策略组",
            lead="林青",
            color="#5568ff",
            sort_order=0,
            created_at=now_local(),
            updated_at=now_local(),
        ),
        Team(
            id="design",
            name="体验设计组",
            lead="周亦",
            color="#22c55e",
            sort_order=1,
            created_at=now_local(),
            updated_at=now_local(),
        ),
        Team(
            id="delivery",
            name="前端交付组",
            lead="许衡",
            color="#06b6d4",
            sort_order=2,
            created_at=now_local(),
            updated_at=now_local(),
        ),
    ]
    db.session.add_all(teams)

    members = [
        Member(
            id="linqing",
            name="林青",
            role="产品负责人",
            team_id="strategy",
            avatar="林",
            capacity_hours=40,
            sort_order=0,
            created_at=now_local(),
            updated_at=now_local(),
        ),
        Member(
            id="mina",
            name="米娜",
            role="项目运营",
            team_id="strategy",
            avatar="米",
            capacity_hours=36,
            sort_order=1,
            created_at=now_local(),
            updated_at=now_local(),
        ),
        Member(
            id="zhouyi",
            name="周亦",
            role="设计负责人",
            team_id="design",
            avatar="周",
            capacity_hours=40,
            sort_order=2,
            created_at=now_local(),
            updated_at=now_local(),
        ),
        Member(
            id="xuheng",
            name="许衡",
            role="前端工程师",
            team_id="delivery",
            avatar="许",
            capacity_hours=44,
            sort_order=3,
            created_at=now_local(),
            updated_at=now_local(),
        ),
    ]
    db.session.add_all(members)

    tasks = [
        Task(
            id="alpha",
            title="资源排期工作台重构",
            owner_id="linqing",
            team_id="strategy",
            progress=72,
            status="进行中",
            priority="P0",
            start_date=date(2026, 4, 21),
            duration=4,
            sort_order=0,
            summary="统一桌面端与移动浏览器信息架构，确保一屏内完成资源分配、进度查看和风险识别。",
            milestone="4 月 28 日设计冻结",
            created_at=datetime(2026, 4, 21, 9, 10),
            updated_at=datetime(2026, 4, 21, 9, 10),
        ),
        Task(
            id="beta",
            title="客户交付彩排",
            owner_id="mina",
            team_id="strategy",
            progress=43,
            status="风险",
            priority="P1",
            start_date=date(2026, 4, 26),
            duration=3,
            sort_order=1,
            summary="需要补齐导出模板和风险清单，当前最大阻塞是客户评审时间和素材确认。",
            milestone="5 月 1 日对外彩排",
            created_at=datetime(2026, 4, 21, 10, 35),
            updated_at=datetime(2026, 4, 21, 10, 35),
        ),
        Task(
            id="gamma",
            title="中文化视觉升级",
            owner_id="zhouyi",
            team_id="design",
            progress=88,
            status="进行中",
            priority="P2",
            start_date=date(2026, 4, 22),
            duration=5,
            sort_order=2,
            summary="对齐 Figma gantt dashboard 的版式关系，并将核心文案、状态和操作全部本地化。",
            milestone="4 月 27 日视觉定稿",
            created_at=datetime(2026, 4, 21, 11, 20),
            updated_at=datetime(2026, 4, 21, 11, 20),
        ),
        Task(
            id="delta",
            title="时间线交互开发",
            owner_id="xuheng",
            team_id="delivery",
            progress=57,
            status="进行中",
            priority="P1",
            start_date=date(2026, 4, 23),
            duration=6,
            sort_order=3,
            summary="补齐搜索、筛选、时间调整、详情编辑和本地持久化，形成真正可演示的 MVP。",
            milestone="4 月 30 日联调完成",
            created_at=datetime(2026, 4, 21, 13, 5),
            updated_at=datetime(2026, 4, 21, 13, 5),
        ),
        Task(
            id="epsilon",
            title="导出模块验证",
            owner_id="xuheng",
            team_id="delivery",
            progress=100,
            status="已完成",
            priority="P5",
            start_date=date(2026, 4, 28),
            duration=2,
            sort_order=4,
            summary="JSON、打印视图与 Docker 部署链路已经跑通。",
            milestone="已完成",
            created_at=datetime(2026, 4, 20, 18, 20),
            updated_at=datetime(2026, 4, 20, 18, 20),
        ),
        Task(
            id="zeta",
            title="团队周报运营面板",
            owner_id="mina",
            team_id="strategy",
            progress=18,
            status="计划中",
            priority="P3",
            start_date=date(2026, 4, 27),
            duration=2,
            sort_order=5,
            summary="为 PMO 增加风险摘要和里程碑播报，方便每周例会快速汇报。",
            milestone="5 月 3 日上线",
            created_at=datetime(2026, 4, 21, 8, 30),
            updated_at=datetime(2026, 4, 21, 8, 30),
        ),
    ]
    db.session.add_all(tasks)

    _seed_missing_release_records()

    operations = [
        OperationRecord(
            id="operation-1",
            actor="系统",
            action="历史迁移",
            target="记录中心",
            detail="已启用更新记录与操作记录双表视图。",
            created_at=datetime(2026, 4, 21, 13, 30),
        )
    ]
    db.session.add_all(operations)
    _seed_default_accounts()
    _backfill_account_profiles()
    db.session.commit()
