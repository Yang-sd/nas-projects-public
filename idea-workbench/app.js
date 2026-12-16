(function () {
  'use strict';

  const STORAGE_KEY = 'idea-desk-v1';
  const STATE_VERSION = 5;
  const WEEKLY_TIMEZONE = 'Asia/Shanghai';
  const WEEKLY_TIMEZONE_OFFSET = 8 * 60 * 60 * 1000;
  const WEEKLY_REPORT_LIMIT = 52;
  const WEEKLY_ITEM_LIMIT = 100;
  const ROUTES = ['all', 'inbox', 'try', 'later', 'done', 'dashboard', 'weekly'];
  const STATUS_LABELS = { inbox: '收件箱', try: '准备尝试', later: '以后再说', done: '已完成' };
  const EXPERIMENT_LABELS = { not_started: '还没开始', in_progress: '进行中', completed: '已完成' };
  const NODE_STATUS_LABELS = { not_started: '未开始', in_progress: '进行中', completed: '已完成' };
  const PROJECT_FILE_EXTENSIONS = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp', 'pdf', 'txt', 'md', 'csv', 'json', 'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'zip']);
  const MAX_PROJECT_FILE_BYTES = 50 * 1024 * 1024;
  const $ = (selector, parent) => (parent || document).querySelector(selector);
  const $$ = (selector, parent) => Array.from((parent || document).querySelectorAll(selector));

  function applyTheme(value) {
    localStorage.setItem('ideas-theme', value);
    if (value === 'system') delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = value;
    $$('[data-theme-value]').forEach((button) => {
      const active = button.dataset.themeValue === value;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', String(active));
    });
    const dark = value === 'dark' || (
      value === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches
    );
    $('meta[name="theme-color"]').content = dark ? '#111713' : '#f6f7f5';
  }

  function uid() {
    if (window.crypto && typeof window.crypto.randomUUID === 'function') return window.crypto.randomUUID();
    return 'idea-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
  }

  function daysAgo(days) {
    return new Date(Date.now() - days * 86400000).toISOString();
  }

  function seedIdeas() {
    return [
      {
        id: 'idea-1',
        title: '把零散想法变成下一步清单',
        problem: '我能想到很多方向，但经常停在“以后做”，没有一个轻量的地方帮我开始。',
        audience: '像我一样同时有很多念头、但经常被切换打断的人',
        mvp: '做一个本地网页，记录想法，并要求每个想法都有一个 30 分钟动作。',
        nextAction: '画出新增想法表单的第一版',
        finishLine: '让 3 个朋友记录一个想法，并完成它的 30 分钟动作',
        status: 'try',
        tags: ['系统', '效率'],
        interest: 5,
        value: 4,
        ease: 4,
        experimentStatus: 'in_progress',
        experimentGoal: '验证“下一步动作”是否能让我真正开始',
        experimentResult: '',
        createdAt: daysAgo(4),
        updatedAt: daysAgo(0)
      },
      {
        id: 'idea-2',
        title: '给网页收藏夹加一个“以后再说”清理器',
        problem: '收藏夹里堆了很多“有空再看”的链接，最后既没有看，也找不到。',
        audience: '收藏很多资料、但不想维护复杂知识库的人',
        mvp: '支持导入书签，按主题分组，然后每天只推送三条待处理链接。',
        nextAction: '找出浏览器书签导出的数据结构',
        finishLine: '连续使用 7 天，清理掉 30 个积压收藏',
        status: 'inbox',
        tags: ['工具', '浏览器'],
        interest: 4,
        value: 4,
        ease: 3,
        experimentStatus: 'not_started',
        experimentGoal: '先确认自己是否真的愿意每天处理三条',
        experimentResult: '',
        createdAt: daysAgo(2),
        updatedAt: daysAgo(1)
      },
      {
        id: 'idea-3',
        title: '一周一个微型产品实验',
        problem: '我想做很多产品，但总是把第一个版本想得太大，迟迟没有发布。',
        audience: '想练习产品能力、但容易陷入长期项目的人',
        mvp: '每周选一个问题，周一验证，周三做出原型，周日公开复盘。',
        nextAction: '列出下周可以在 48 小时内验证的三个问题',
        finishLine: '完成 4 周，并公开 4 篇实验记录',
        status: 'later',
        tags: ['实验', '输出'],
        interest: 5,
        value: 5,
        ease: 2,
        experimentStatus: 'not_started',
        experimentGoal: '验证固定节奏能不能降低启动成本',
        experimentResult: '',
        createdAt: daysAgo(8),
        updatedAt: daysAgo(5)
      },
      {
        id: 'idea-4',
        title: '把学习笔记变成可回顾的提问卡',
        problem: '记了很多笔记，但回看的时候只是重新阅读，很少真正回忆和使用。',
        audience: '需要长期学习、希望把知识变成能力的人',
        mvp: '每篇笔记只生成 3 个问题，按间隔重复安排下一次回顾。',
        nextAction: '选一篇最近的笔记，手工写出 3 个问题',
        finishLine: '用 10 篇笔记跑通一轮回顾',
        status: 'try',
        tags: ['学习', '方法'],
        interest: 4,
        value: 5,
        ease: 3,
        experimentStatus: 'not_started',
        experimentGoal: '比较提问式回顾和再次阅读的记忆感受',
        experimentResult: '',
        createdAt: daysAgo(10),
        updatedAt: daysAgo(3)
      },
      {
        id: 'idea-5',
        title: '用语音快速收集灵感',
        problem: '走路时想到的东西，等能打字的时候已经忘了一半。',
        audience: '经常在移动中产生灵感的人',
        mvp: '用手机语音备忘录先收集，再集中整理成一句话标题。',
        nextAction: '把最近 5 条语音整理成可以搜索的标题',
        finishLine: '一周内不再丢掉移动中想到的 10 个念头',
        status: 'done',
        tags: ['习惯', '收集'],
        interest: 4,
        value: 3,
        ease: 5,
        experimentStatus: 'completed',
        experimentGoal: '确认先录音再整理，比当场打字更容易坚持',
        experimentResult: '确实更快，关键是给每条语音补一个标题。',
        createdAt: daysAgo(16),
        updatedAt: daysAgo(2)
      }
    ];
  }

  function textValue(value, fallback) {
    if (typeof value === 'string') return value;
    if (value === null || value === undefined) return fallback || '';
    return String(value);
  }

  function normalizeStringList(values, limit, maximumLength) {
    return (Array.isArray(values) ? values : [])
      .filter((value) => typeof value === 'string' && value.trim())
      .map((value) => value.slice(0, maximumLength))
      .slice(0, limit);
  }

  function timestampValue(value, fallback) {
    if (!value) return fallback;
    const parsed = new Date(value);
    return Number.isFinite(parsed.getTime()) ? parsed.toISOString() : fallback;
  }

  function optionalTimestampValue(value) {
    return timestampValue(value, null);
  }

  function nonnegativeInteger(value, maximum) {
    const parsed = Number(value);
    if (!Number.isFinite(parsed)) return 0;
    return Math.min(maximum ?? Number.MAX_SAFE_INTEGER, Math.max(0, Math.trunc(parsed)));
  }

  function boundedText(value, maximum, fallback) {
    return textValue(value, fallback).slice(0, maximum);
  }

  function safeHistoryId(value) {
    const id = textValue(value);
    return id.length <= 200 && /^[A-Za-z0-9._:-]+$/.test(id) ? id : '';
  }

  function dateOnlyValue(value) {
    const raw = textValue(value);
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(raw);
    if (!match) return '';
    const parsed = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
    return parsed.getUTCFullYear() === Number(match[1])
      && parsed.getUTCMonth() === Number(match[2]) - 1
      && parsed.getUTCDate() === Number(match[3]) ? raw : '';
  }

  function scoreValue(value) {
    return Math.max(1, Math.min(5, Number(value) || 3));
  }

  function normalizeFile(file, prefix) {
    const source = file && typeof file === 'object' ? file : {};
    return {
      ...source,
      id: textValue(source.id) || prefix + '-' + uid(),
      name: textValue(source.name, '未命名资料'),
      url: textValue(source.url),
      type: textValue(source.type),
      size: Math.max(0, Number(source.size) || 0),
      uploadedAt: timestampValue(source.uploadedAt, new Date().toISOString())
    };
  }

  function normalizeNode(node, index) {
    const source = node && typeof node === 'object' ? node : {};
    const now = new Date().toISOString();
    const status = NODE_STATUS_LABELS[source.status] ? source.status : 'not_started';
    const updatedAt = timestampValue(source.updatedAt, now);
    return {
      ...source,
      id: textValue(source.id) || 'node-' + uid(),
      code: textValue(source.code, 'P-' + String(index + 1).padStart(3, '0')),
      title: textValue(source.title, '未命名节点'),
      content: textValue(source.content),
      status,
      completedAt: status === 'completed' ? optionalTimestampValue(source.completedAt) || updatedAt : null,
      attachments: Array.isArray(source.attachments) ? source.attachments.map((file) => normalizeFile(file, 'attachment')) : [],
      children: Array.isArray(source.children) ? source.children.map((child, childIndex) => normalizeNode(child, childIndex)) : [],
      createdAt: timestampValue(source.createdAt, now),
      updatedAt
    };
  }

  function normalizeAiGuidance(value) {
    const source = value && typeof value === 'object' && !Array.isArray(value) ? value : {};
    const skills = Array.isArray(source.skills) ? source.skills : [];
    return {
      attention: normalizeStringList(source.attention, 20, 2000),
      skills: skills.slice(0, 50).map((skill) => {
        const item = skill && typeof skill === 'object' && !Array.isArray(skill) ? skill : {};
        return {
          id: textValue(item.id) || 'skill-' + uid(),
          name: boundedText(item.name, 160, '新 Skill'),
          description: boundedText(item.description, 2000),
          instructions: boundedText(item.instructions, 12000),
          whenToUse: boundedText(item.whenToUse, 2000),
          capabilities: normalizeStringList(item.capabilities, 20, 120),
          toolPermissions: normalizeStringList(item.toolPermissions, 20, 120),
          enabled: item.enabled !== false,
          version: Math.max(1, Math.trunc(Number(item.version) || 1))
        };
      })
    };
  }

  function safeProjectDocUrl(value) {
    const raw = textValue(value).trim();
    if (!raw || raw.length > 2000) return '';
    try {
      const parsed = new URL(raw);
      return ['http:', 'https:'].includes(parsed.protocol) && parsed.hostname && !parsed.username && !parsed.password && parsed.href.length <= 2000
        ? parsed.href
        : '';
    } catch (error) {
      return '';
    }
  }

  function normalizeArchitectureDiagram(value) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
    const diagram = normalizeFile(value, 'architecture-diagram');
    const extension = String(diagram.name || '').split('.').pop().toLowerCase();
    const imageExtensions = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp']);
    if (!diagram.url.startsWith('/uploads/') || !imageExtensions.has(extension) || !diagram.type.startsWith('image/')) return null;
    return diagram;
  }

  function normalizeProjectDocs(value) {
    const source = value && typeof value === 'object' && !Array.isArray(value) ? value : {};
    const fields = ['architecture', 'structure', 'api', 'database', 'services', 'deployment', 'reuse'];
    const docs = { version: 1 };
    fields.forEach((field) => { docs[field] = boundedText(source[field], 12000); });
    docs.architectureDiagram = normalizeArchitectureDiagram(source.architectureDiagram);
    docs.links = (Array.isArray(source.links) ? source.links : []).slice(0, 30).map((link) => {
      const item = link && typeof link === 'object' && !Array.isArray(link) ? link : {};
      return {
        id: safeHistoryId(item.id) || 'doc-link-' + uid(),
        title: boundedText(item.title, 160),
        url: safeProjectDocUrl(item.url)
      };
    }).filter((link) => link.title && link.url);
    docs.updatedAt = optionalTimestampValue(source.updatedAt);
    return docs;
  }

  function normalizeIdea(idea, index) {
    const source = idea && typeof idea === 'object' ? idea : {};
    const now = new Date().toISOString();
    const rawTags = Array.isArray(source.tags) ? source.tags : textValue(source.tags).split(',');
    const status = STATUS_LABELS[source.status] ? source.status : 'inbox';
    const experimentStatus = EXPERIMENT_LABELS[source.experimentStatus] ? source.experimentStatus : 'not_started';
    const updatedAt = timestampValue(source.updatedAt, now);
    const normalized = {
      ...source,
      id: textValue(source.id) || 'idea-' + (index + 1) + '-' + uid(),
      title: textValue(source.title, '未命名想法'),
      problem: textValue(source.problem),
      audience: textValue(source.audience),
      mvp: textValue(source.mvp),
      nextAction: textValue(source.nextAction),
      finishLine: textValue(source.finishLine),
      status,
      completedAt: status === 'done' ? optionalTimestampValue(source.completedAt) || updatedAt : null,
      tags: rawTags.map((tag) => textValue(tag).trim()).filter(Boolean).slice(0, 8),
      interest: scoreValue(source.interest),
      value: scoreValue(source.value),
      ease: scoreValue(source.ease),
      experimentStatus,
      experimentGoal: textValue(source.experimentGoal),
      experimentResult: textValue(source.experimentResult),
      aiGuidance: normalizeAiGuidance(source.aiGuidance),
      projectDocs: normalizeProjectDocs(source.projectDocs),
      files: Array.isArray(source.files) ? source.files.map((file) => normalizeFile(file, 'file')) : [],
      nodes: Array.isArray(source.nodes) ? source.nodes.map((node, nodeIndex) => normalizeNode(node, nodeIndex)) : [],
      createdAt: timestampValue(source.createdAt, now),
      updatedAt
    };
    normalized.currentNodeId = findProjectNode(normalized, textValue(source.currentNodeId))?.id || null;
    return normalized;
  }

  function normalizeWeeklyNodeReference(reference) {
    const source = reference && typeof reference === 'object' && !Array.isArray(reference) ? reference : null;
    if (!source) return null;
    const id = safeHistoryId(source.id);
    if (!id) return null;
    return {
      ...source,
      id,
      code: boundedText(source.code, 32),
      title: boundedText(source.title, 160),
      status: NODE_STATUS_LABELS[source.status] ? source.status : 'not_started'
    };
  }

  function normalizeWeeklyProject(project) {
    const source = project && typeof project === 'object' && !Array.isArray(project) ? project : null;
    if (!source) return null;
    const ideaId = safeHistoryId(source.ideaId);
    const title = boundedText(source.title, 160).trim();
    if (!ideaId || !title) return null;
    const progressSource = source.nodeProgress && typeof source.nodeProgress === 'object' && !Array.isArray(source.nodeProgress) ? source.nodeProgress : {};
    const completed = nonnegativeInteger(progressSource.completed, 50000);
    const inProgress = Math.min(nonnegativeInteger(progressSource.inProgress, 50000), 50000 - completed);
    const total = Math.min(50000, Math.max(completed + inProgress, nonnegativeInteger(progressSource.total, 50000)));
    return {
      ...source,
      ideaId,
      title,
      status: STATUS_LABELS[source.status] ? source.status : 'inbox',
      durationDays: nonnegativeInteger(source.durationDays, 100000),
      currentPhase: normalizeWeeklyNodeReference(source.currentPhase),
      currentNode: normalizeWeeklyNodeReference(source.currentNode),
      currentNodeSource: ['selected', 'in_progress'].includes(source.currentNodeSource) ? source.currentNodeSource : null,
      nodeProgress: {
        ...progressSource,
        total,
        completed,
        inProgress,
        percent: nonnegativeInteger(progressSource.percent, 100)
      }
    };
  }

  function normalizeWeeklyIdeaItem(item) {
    const source = item && typeof item === 'object' && !Array.isArray(item) ? item : null;
    if (!source) return null;
    const ideaId = safeHistoryId(source.ideaId);
    const title = boundedText(source.title, 160).trim();
    const timestamp = optionalTimestampValue(source.timestamp);
    if (!ideaId || !title || !timestamp) return null;
    return {
      ...source,
      ideaId,
      title,
      status: STATUS_LABELS[source.status] ? source.status : 'inbox',
      timestamp
    };
  }

  function normalizeWeeklyCompletedNodeItem(item) {
    const source = item && typeof item === 'object' && !Array.isArray(item) ? item : null;
    if (!source) return null;
    const ideaId = safeHistoryId(source.ideaId);
    const nodeId = safeHistoryId(source.nodeId);
    const ideaTitle = boundedText(source.ideaTitle, 160).trim();
    const title = boundedText(source.title, 160).trim();
    const completedAt = optionalTimestampValue(source.completedAt);
    if (!ideaId || !nodeId || !ideaTitle || !title || !completedAt) return null;
    return {
      ...source,
      ideaId,
      ideaTitle,
      nodeId,
      code: boundedText(source.code, 32),
      title,
      completedAt
    };
  }

  function normalizeWeeklyItems(items) {
    const source = items && typeof items === 'object' && !Array.isArray(items) ? items : null;
    if (!source) return null;
    const sourceLimit = nonnegativeInteger(source.limitPerCategory, 500);
    const limit = Math.min(WEEKLY_ITEM_LIMIT, Math.max(1, sourceLimit || WEEKLY_ITEM_LIMIT));
    const normalizeList = (value, normalizer) => (Array.isArray(value) ? value : [])
      .map(normalizer)
      .filter(Boolean)
      .slice(0, limit);
    const truncatedSource = source.truncated && typeof source.truncated === 'object' && !Array.isArray(source.truncated) ? source.truncated : {};
    return {
      ...source,
      limitPerCategory: limit,
      newIdeas: normalizeList(source.newIdeas, normalizeWeeklyIdeaItem),
      updatedIdeas: normalizeList(source.updatedIdeas, normalizeWeeklyIdeaItem),
      completedIdeas: normalizeList(source.completedIdeas, normalizeWeeklyIdeaItem),
      completedNodes: normalizeList(source.completedNodes, normalizeWeeklyCompletedNodeItem),
      truncated: {
        ...truncatedSource,
        newIdeas: nonnegativeInteger(truncatedSource.newIdeas),
        updatedIdeas: nonnegativeInteger(truncatedSource.updatedIdeas),
        completedIdeas: nonnegativeInteger(truncatedSource.completedIdeas),
        completedNodes: nonnegativeInteger(truncatedSource.completedNodes),
        inProgressProjects: nonnegativeInteger(truncatedSource.inProgressProjects)
      }
    };
  }

  function normalizeWeeklyReport(report) {
    const source = report && typeof report === 'object' ? report : {};
    const summary = source.summary && typeof source.summary === 'object' && !Array.isArray(source.summary) ? source.summary : {};
    const delivery = source.delivery && typeof source.delivery === 'object' && !Array.isArray(source.delivery) ? source.delivery : {};
    const aiSource = source.aiInsights && typeof source.aiInsights === 'object' && !Array.isArray(source.aiInsights) ? source.aiInsights : {};
    const weekStart = dateOnlyValue(source.weekStart);
    const weekEnd = dateOnlyValue(source.weekEnd);
    const generatedAt = optionalTimestampValue(source.generatedAt);
    if (!weekStart || !weekEnd || !generatedAt) return null;
    const expectedEnd = new Date(Date.parse(weekStart + 'T00:00:00Z') + 7 * 86400000).toISOString().slice(0, 10);
    if (weekEnd !== expectedEnd) return null;
    return {
      ...source,
      id: 'weekly-' + weekStart,
      schemaVersion: 1,
      weekStart,
      weekEnd,
      generatedAt,
      dataRevision: nonnegativeInteger(source.dataRevision),
      summary: {
        ...summary,
        newIdeas: nonnegativeInteger(summary.newIdeas),
        updatedIdeas: nonnegativeInteger(summary.updatedIdeas),
        completedIdeas: nonnegativeInteger(summary.completedIdeas),
        inProgressProjects: nonnegativeInteger(summary.inProgressProjects),
        completedNodes: nonnegativeInteger(summary.completedNodes),
        inProgressNodes: nonnegativeInteger(summary.inProgressNodes)
      },
      projects: (Array.isArray(source.projects) ? source.projects : []).map(normalizeWeeklyProject).filter(Boolean).slice(0, WEEKLY_ITEM_LIMIT),
      items: normalizeWeeklyItems(source.items),
      aiInsights: {
        ...aiSource,
        status: ['disabled', 'pending', 'succeeded', 'failed'].includes(aiSource.status) ? aiSource.status : 'disabled',
        model: typeof aiSource.model === 'string' ? aiSource.model.slice(0, 120) : null,
        generatedAt: optionalTimestampValue(aiSource.generatedAt),
        summary: String(aiSource.summary || '').slice(0, 1200),
        achievements: normalizeStringList(aiSource.achievements, 5, 300),
        risks: normalizeStringList(aiSource.risks, 5, 300),
        nextWeekFocus: String(aiSource.nextWeekFocus || '').slice(0, 600),
        trends: normalizeStringList(aiSource.trends, 4, 300),
        errorCode: safeHistoryId(aiSource.errorCode) || null
      },
      delivery: {
        ...delivery,
        status: ['pending', 'sent', 'failed'].includes(delivery.status) ? delivery.status : 'pending',
        attempts: nonnegativeInteger(delivery.attempts, 10),
        lastAttemptAt: optionalTimestampValue(delivery.lastAttemptAt),
        sentAt: optionalTimestampValue(delivery.sentAt),
        errorCode: safeHistoryId(delivery.errorCode) || null
      }
    };
  }

  function normalizeWeeklyReports(reports) {
    const byId = new Map();
    (Array.isArray(reports) ? reports : []).slice(-WEEKLY_REPORT_LIMIT).forEach((report) => {
      const normalized = normalizeWeeklyReport(report);
      if (normalized) byId.set(normalized.id, normalized);
    });
    return Array.from(byId.values())
      .sort((left, right) => String(left.weekStart).localeCompare(String(right.weekStart)))
      .slice(-WEEKLY_REPORT_LIMIT);
  }

  function normalizeState(source) {
    const input = source && typeof source === 'object' ? source : {};
    const ideas = (Array.isArray(input.ideas) ? input.ideas : seedIdeas()).map(normalizeIdea);
    const requestedFocus = textValue(input.focusId);
    const focusId = ideas.some((idea) => idea.id === requestedFocus && idea.status === 'try')
      ? requestedFocus
      : ideas.find((idea) => idea.status === 'try')?.id || null;
    const review = input.review && typeof input.review === 'object' && !Array.isArray(input.review) ? input.review : {};
    return {
      revision: Number.isInteger(input.revision) && input.revision >= 0 ? input.revision : 0,
      ideas,
      focusId,
      weeklyReports: normalizeWeeklyReports(input.weeklyReports),
      review: {
        ...review,
        wins: textValue(review.wins),
        learnings: textValue(review.learnings),
        next: textValue(review.next)
      }
    };
  }

  function loadLocalData() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return normalizeState({ ideas: seedIdeas(), focusId: 'idea-1', review: {} });
      const parsed = JSON.parse(raw);
      if (!parsed || !Array.isArray(parsed.ideas)) throw new Error('invalid data');
      return normalizeState(parsed);
    } catch (error) {
      return normalizeState({ ideas: seedIdeas(), focusId: 'idea-1', review: {} });
    }
  }

  function dataPayload(source) {
    return {
      version: STATE_VERSION,
      schemaVersion: STATE_VERSION,
      revision: Number(source.revision) || 0,
      ideas: source.ideas,
      focusId: source.focusId,
      weeklyReports: source.weeklyReports || [],
      review: source.review
    };
  }

  async function loadWeeklyAutomation() {
    try {
      const response = await fetch('/api/weekly-automation', { cache: 'no-store' });
      if (!response.ok) throw new Error('automation unavailable');
      const payload = await response.json();
      if (!payload || typeof payload !== 'object' || Array.isArray(payload)) throw new Error('invalid automation status');
      return { ...payload, available: true };
    } catch (error) {
      return {
        available: false,
        enabled: false,
        configured: false,
        timezone: WEEKLY_TIMEZONE,
        schedule: { weekday: 'monday', time: '09:00' },
        nextRunAt: null
      };
    }
  }

  class StateConflictError extends Error {
    constructor(currentRevision) {
      super('state revision conflict');
      this.name = 'StateConflictError';
      this.currentRevision = currentRevision;
    }
  }

  async function writeRemoteData(payload, expectedRevision) {
    const response = await fetch('/api/state', {
      method: 'PUT',
      headers: {
        'Content-Type': 'application/json',
        'If-Match': '"' + String(expectedRevision) + '"'
      },
      body: JSON.stringify(payload)
    });
    const result = await response.json().catch(() => ({}));
    if (response.status === 409) throw new StateConflictError(Number(result.currentRevision) || 0);
    if (!response.ok) throw new Error('remote write failed');
    return result;
  }

  async function loadData() {
    const local = loadLocalData();
    try {
      const response = await fetch('/api/state', { cache: 'no-store' });
      if (response.ok) {
        const parsed = await response.json();
        if (!parsed || !Array.isArray(parsed.ideas)) throw new Error('invalid remote state');
        const normalized = normalizeState(parsed);
        const upgraded = Number(parsed.version) !== STATE_VERSION;
        let renumbered = false;
        normalized.ideas.forEach((idea) => {
          if (renumberProjectNodes(idea)) renumbered = true;
        });
        return { ...normalized, persistence: 'nas', renumbered, upgraded, upgradePending: renumbered || upgraded };
      }
      if (response.status !== 404) throw new Error('remote read failed');
      local.ideas.forEach((idea) => renumberProjectNodes(idea));
      const result = await writeRemoteData(dataPayload(local), 0);
      return { ...local, revision: Number(result.revision) || 1, persistence: 'nas', migrated: true };
    } catch (error) {
      return { ...local, persistence: 'local' };
    }
  }

  const initial = loadLocalData();
  const state = {
    ideas: initial.ideas,
    focusId: initial.focusId,
    weeklyReports: initial.weeklyReports,
    weeklyAutomation: {},
    review: initial.review,
    revision: initial.revision,
    persistence: 'local',
    route: { page: 'all', id: null },
    query: '',
    tag: 'all',
    sort: 'updated'
  };
  const projectUi = {
    expandedNodes: new Set(),
    bulkIdeaId: null
  };
  const nodeDrag = {
    pointerId: null,
    startX: 0,
    startY: 0,
    offsetY: 0,
    ideaId: null,
    nodeId: null,
    parentNodeId: null,
    handle: null,
    source: null,
    container: null,
    placeholder: null,
    ghost: null,
    active: false
  };

  function parseRoute() {
    const value = location.hash.replace(/^#\/?/, '');
    const parts = value.split('/').filter(Boolean);
    if (parts[0] === 'idea' && parts[1]) return { page: 'idea', id: decodeURIComponent(parts[1]) };
    return { page: ROUTES.includes(parts[0]) ? parts[0] : 'all', id: null };
  }

  function navigate(path) {
    const target = '#/' + path;
    if (location.hash === target) {
      state.route = parseRoute();
      renderApp();
      return;
    }
    location.hash = target;
  }

  let saveQueue = Promise.resolve();

  function saveData(message) {
    const payload = dataPayload(state);
    localStorage.setItem(STORAGE_KEY, JSON.stringify(payload));
    const status = $('#saveStatus');
    if (status) status.textContent = message || (state.persistence === 'nas' ? '已保存到 NAS' : '仅保存在本机');
    window.clearTimeout(saveData.timer);
    saveData.timer = window.setTimeout(() => {
      if (!status) return;
      if (state.persistence === 'conflict') status.textContent = '检测到数据冲突';
      else status.textContent = state.persistence === 'nas' ? '已保存到 NAS' : '仅保存在本机';
    }, 1800);
    saveQueue = saveQueue.then(async () => {
      if (state.persistence === 'conflict') return false;
      try {
        const result = await writeRemoteData(payload, state.revision);
        state.revision = Number(result.revision) || state.revision + 1;
        state.persistence = 'nas';
        localStorage.setItem(STORAGE_KEY, JSON.stringify(dataPayload(state)));
        return true;
      } catch (error) {
        if (error instanceof StateConflictError) {
          state.persistence = 'conflict';
          if (status) status.textContent = '检测到数据冲突';
          showToast('NAS 上有更新版本，请刷新页面后继续');
        } else {
          state.persistence = 'local';
          if (status) status.textContent = '仅保存在本机';
          showToast('NAS 暂时不可用，已保存在本机');
        }
        return false;
      }
    });
    return saveQueue;
  }

  function escapeHTML(value) {
    return String(value ?? '')
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;')
      .replaceAll('"', '&quot;')
      .replaceAll("'", '&#039;');
  }

  function formatRelative(iso) {
    const timestamp = new Date(iso).getTime();
    if (!Number.isFinite(timestamp)) return '刚刚';
    const hours = Math.max(0, Math.floor((Date.now() - timestamp) / 3600000));
    if (hours < 1) return '刚刚';
    if (hours < 24) return hours + ' 小时前';
    const days = Math.floor(hours / 24);
    if (days < 7) return days + ' 天前';
    return new Date(iso).toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric' });
  }

  function formatTimestamp(iso) {
    const date = new Date(iso);
    if (!Number.isFinite(date.getTime())) return '时间未知';
    return date.toLocaleString('zh-CN', {
      month: 'numeric',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false
    });
  }

  function parkedDays(iso) {
    return Math.max(1, Math.floor((Date.now() - new Date(iso).getTime()) / 86400000));
  }

  function scoreOf(idea) {
    const interest = Number(idea.interest) || 0;
    const value = Number(idea.value) || 0;
    const ease = Number(idea.ease) || 0;
    return Math.max(0, Math.min(10, Math.round(((interest * 0.45 + value * 0.4 + ease * 0.15) / 5) * 100) / 10));
  }

  function statusCount(status) {
    return state.ideas.filter((idea) => idea.status === status).length;
  }

  function ideaById(id) {
    return state.ideas.find((idea) => idea.id === id) || null;
  }

  function focusIdea() {
    return ideaById(state.focusId) && ideaById(state.focusId).status === 'try'
      ? ideaById(state.focusId)
      : state.ideas.find((idea) => idea.status === 'try') || null;
  }

  function currentWeekCompleted() {
    const { start, end } = weekBounds();
    return state.ideas.filter((idea) => idea.status === 'done' && inPeriod(idea.completedAt || idea.updatedAt, start, end));
  }

  function projectNodesOf(idea) {
    if (!Array.isArray(idea.nodes)) idea.nodes = [];
    return idea.nodes;
  }

  function projectFilesOf(idea) {
    if (!Array.isArray(idea.files)) idea.files = [];
    return idea.files;
  }

  function formatFileSize(bytes) {
    const size = Number(bytes) || 0;
    if (size < 1024) return size + ' B';
    if (size < 1024 * 1024) return Math.round(size / 1024) + ' KB';
    return Math.round((size / 1024 / 1024) * 10) / 10 + ' MB';
  }

  function projectFileIcon(file) {
    const extension = String(file.name || '').split('.').pop().toLowerCase();
    if (['png', 'jpg', 'jpeg', 'gif', 'webp'].includes(extension)) return 'image';
    if (['xls', 'xlsx', 'csv'].includes(extension)) return 'file-spreadsheet';
    if (['ppt', 'pptx'].includes(extension)) return 'presentation';
    if (['json', 'md', 'txt'].includes(extension)) return 'file-code-2';
    if (extension === 'zip') return 'archive';
    return 'file-text';
  }

  function aiProjectUrl(idea) {
    return location.origin + '/api/ideas/' + encodeURIComponent(idea.id) + '/context';
  }

  function projectFileMarkup(idea, file) {
    return '<div class="project-file-row"><div class="project-file-icon"><i data-lucide="' + projectFileIcon(file) + '"></i></div><div class="project-file-copy"><a href="' + escapeHTML(file.url) + '" download="' + escapeHTML(file.name || '项目资料') + '">' + escapeHTML(file.name || '未命名资料') + '</a><span>' + escapeHTML(formatFileSize(file.size)) + ' · ' + escapeHTML(formatTimestamp(file.uploadedAt || idea.updatedAt)) + '</span></div><a class="project-file-action" href="' + escapeHTML(file.url) + '" download="' + escapeHTML(file.name || '项目资料') + '" aria-label="下载' + escapeHTML(file.name || '项目资料') + '" data-tooltip="下载"><i data-lucide="download"></i></a><button class="project-file-action danger" data-action="remove-project-file" data-id="' + idea.id + '" data-file-id="' + file.id + '" type="button" aria-label="删除' + escapeHTML(file.name || '项目资料') + '" data-tooltip="删除"><i data-lucide="trash-2"></i></button></div>';
  }

  function projectMaterialsMarkup(idea) {
    const files = projectFilesOf(idea);
    const totalBytes = files.reduce((total, file) => total + (Number(file.size) || 0), 0);
    const fileRows = files.map((file) => projectFileMarkup(idea, file)).join('');
    const guidance = idea.aiGuidance || { attention: [], skills: [] };
    const skillRows = guidance.skills.map((skill) => '<div class="ai-skill-row" data-skill-id="' + escapeHTML(skill.id) + '"><div class="ai-skill-row-head"><input class="text-input" data-skill-field="name" data-skill-id="' + escapeHTML(skill.id) + '" value="' + escapeHTML(skill.name) + '" aria-label="Skill 名称" /><label class="toggle-field"><input type="checkbox" data-skill-field="enabled" data-skill-id="' + escapeHTML(skill.id) + '"' + (skill.enabled ? ' checked' : '') + ' />启用</label><button class="icon-button danger-icon" data-action="remove-ai-skill" data-id="' + idea.id + '" data-skill-id="' + escapeHTML(skill.id) + '" type="button" aria-label="删除 Skill" data-tooltip="删除 Skill"><i data-lucide="trash-2"></i></button></div><input class="text-input" data-skill-field="description" data-skill-id="' + escapeHTML(skill.id) + '" value="' + escapeHTML(skill.description) + '" placeholder="一句话说明它解决什么问题" /><textarea class="text-input" data-skill-field="instructions" data-skill-id="' + escapeHTML(skill.id) + '" rows="3" placeholder="Skill 的执行指令、步骤和输出要求">' + escapeHTML(skill.instructions) + '</textarea><div class="form-row"><input class="text-input" data-skill-field="whenToUse" data-skill-id="' + escapeHTML(skill.id) + '" value="' + escapeHTML(skill.whenToUse) + '" placeholder="什么时候调用" /><input class="text-input" data-skill-field="capabilities" data-skill-id="' + escapeHTML(skill.id) + '" value="' + escapeHTML(skill.capabilities.join(', ')) + '" placeholder="能力：例如 code, test" /></div><input class="text-input" data-skill-field="toolPermissions" data-skill-id="' + escapeHTML(skill.id) + '" value="' + escapeHTML(skill.toolPermissions.join(', ')) + '" placeholder="允许的工具权限：例如 read, apply_patch, test" /></div>').join('');
    return '<section class="editor-section project-materials-section"><div class="project-materials-head"><div class="editor-section-head"><span>02</span><div><h2>项目资料</h2><p>PRD、设计稿和开发资料统一保存在这里。</p></div></div><label class="button compact-button primary-button project-upload-button"><i data-lucide="upload"></i>上传资料<input data-project-files data-id="' + idea.id + '" type="file" accept=".png,.jpg,.jpeg,.gif,.webp,.pdf,.txt,.md,.csv,.json,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.zip" multiple hidden /></label></div>' +
      '<div class="ai-project-entry"><div><span>AI 项目地址</span><input id="aiProjectUrl" value="' + escapeHTML(aiProjectUrl(idea)) + '" readonly /></div><button class="icon-button" data-action="copy-ai-project-url" data-id="' + idea.id + '" type="button" aria-label="复制 AI 项目地址" data-tooltip="复制地址"><i data-lucide="copy"></i></button></div>' +
      '<section class="ai-guidance-panel"><div class="ai-guidance-head"><div><span class="field-label">AI 着重注意</span><p>每行一条。AI 读取项目时会优先遵守这些要求。</p></div><i data-lucide="sparkles"></i></div><textarea class="text-input" data-ai-attention rows="4" placeholder="例如：优先复用现有组件；不要引入新依赖；先运行测试再修改代码">' + escapeHTML(guidance.attention.join('\n')) + '</textarea><div class="ai-guidance-head ai-skills-head"><div><span class="field-label">项目 Skills</span><p>开发类项目可以放多个 Skill，AI 会读取调用条件和工具权限。</p></div><button class="button compact-button ghost-button" data-action="add-ai-skill" data-id="' + idea.id + '" type="button"><i data-lucide="plus"></i>添加 Skill</button></div><div class="ai-skill-list">' + (skillRows || '<p class="muted-copy">还没有项目 Skill。</p>') + '</div></section>' +
      '<div class="project-files-drop" data-project-drop data-id="' + idea.id + '">' + (files.length ? '<div class="project-files-summary"><strong>' + files.length + ' 个文件</strong><span>' + escapeHTML(formatFileSize(totalBytes)) + '</span></div><div class="project-file-list">' + fileRows + '</div>' : '<div class="project-files-empty"><i data-lucide="files"></i><div><strong>还没有项目资料</strong><span>拖入文件，或使用上传按钮选择多个文件。</span></div></div>') + '<span class="project-upload-status" aria-live="polite"></span></div></section>';
  }

  function walkProjectNodes(nodes, callback) {
    (nodes || []).forEach((node) => {
      callback(node);
      walkProjectNodes(node.children, callback);
    });
  }

  function findProjectNode(idea, nodeId) {
    let match = null;
    walkProjectNodes(projectNodesOf(idea), (node) => {
      if (!match && node.id === nodeId) match = node;
    });
    return match;
  }

  function nextProjectNodeNumber(idea) {
    let highest = 0;
    walkProjectNodes(projectNodesOf(idea), (node) => {
      const match = /^P-(\d+)$/.exec(node.code || '');
      if (match) highest = Math.max(highest, Number(match[1]));
    });
    const nextNumber = Math.max(highest + 1, Number(idea.nodeSequence) || 1);
    idea.nodeSequence = nextNumber + 1;
    return nextNumber;
  }

  function autoNodeAction(node) {
    return node ? '执行 ' + node.code + '：' + node.title : '';
  }

  function renumberProjectNodes(idea, removedCodes) {
    const nodesByOldCode = new Map();
    const previousAction = idea.nextAction || '';
    let changed = false;
    let sequence = 1;
    walkProjectNodes(projectNodesOf(idea), (node) => {
      nodesByOldCode.set(node.code, node);
      const nextCode = 'P-' + String(sequence).padStart(3, '0');
      if (node.code !== nextCode) changed = true;
      node.code = nextCode;
      sequence += 1;
    });
    if (Number(idea.nodeSequence) !== sequence) changed = true;
    idea.nodeSequence = sequence;
    const actionMatch = /^执行 (P-\d+)：/.exec(idea.nextAction || '');
    if (actionMatch) {
      const currentNode = findProjectNode(idea, idea.currentNodeId);
      if (currentNode) idea.nextAction = autoNodeAction(currentNode);
      else if (removedCodes?.has(actionMatch[1])) idea.nextAction = '';
      else {
        const referencedNode = nodesByOldCode.get(actionMatch[1]);
        if (referencedNode) idea.nextAction = autoNodeAction(referencedNode);
      }
    }
    return changed || previousAction !== (idea.nextAction || '');
  }

  function createProjectNode(code, title) {
    const now = new Date().toISOString();
    return {
      id: 'node-' + uid(),
      code,
      title: title || '新节点',
      content: '',
      status: 'not_started',
      completedAt: null,
      attachments: [],
      children: [],
      createdAt: now,
      updatedAt: now
    };
  }

  function nodeListStats(nodes) {
    const stats = { total: 0, completed: 0, inProgress: 0 };
    walkProjectNodes(nodes, (node) => {
      stats.total += 1;
      if (node.status === 'completed') stats.completed += 1;
      if (node.status === 'in_progress') stats.inProgress += 1;
    });
    stats.percent = stats.total ? Math.round((stats.completed / stats.total) * 100) : 0;
    return stats;
  }

  function projectNodeStats(idea) {
    return nodeListStats(projectNodesOf(idea));
  }

  function nodeContains(root, nodeId) {
    if (!root || !nodeId) return false;
    if (root.id === nodeId) return true;
    return (root.children || []).some((child) => nodeContains(child, nodeId));
  }

  function currentProjectStage(idea) {
    return projectNodesOf(idea).find((root) => nodeContains(root, idea.currentNodeId)) || null;
  }

  function projectIdeas() {
    return state.ideas.filter((idea) => projectNodesOf(idea).length || projectFilesOf(idea).length);
  }

  function projectReadiness(idea) {
    const checks = [
      { key: 'problem', label: '问题定义', passed: Boolean(idea.problem.trim()), blocking: true },
      { key: 'audience', label: '目标用户', passed: Boolean(idea.audience.trim()), blocking: false },
      { key: 'mvp', label: '最小版本', passed: Boolean(idea.mvp.trim()), blocking: true },
      { key: 'experiment', label: '验证目标', passed: Boolean(idea.experimentGoal.trim()), blocking: false },
      { key: 'finish', label: '完成线', passed: Boolean(idea.finishLine.trim()), blocking: false },
      { key: 'files', label: '项目资料', passed: projectFilesOf(idea).length > 0, blocking: false },
      { key: 'nodes', label: '执行节点', passed: projectNodeStats(idea).total > 0, blocking: true },
      { key: 'current', label: '当前节点', passed: Boolean(findProjectNode(idea, idea.currentNodeId)), blocking: true },
      { key: 'next', label: '下一步动作', passed: Boolean(idea.nextAction.trim()), blocking: false }
    ];
    const passed = checks.filter((check) => check.passed).length;
    const missing = checks.filter((check) => !check.passed);
    const status = missing.some((check) => check.blocking) ? 'blocked' : missing.length ? 'warning' : 'pass';
    return { checks, missing, passed, status, percent: Math.round((passed / checks.length) * 100) };
  }

  function readinessStatusMarkup(readiness) {
    const labels = { pass: 'PASS', warning: 'WARNING', blocked: 'BLOCKED' };
    const icons = { pass: 'badge-check', warning: 'triangle-alert', blocked: 'circle-x' };
    return '<span class="readiness-status ' + readiness.status + '"><i data-lucide="' + icons[readiness.status] + '"></i>' + labels[readiness.status] + '</span>';
  }

  function projectCockpitMarkup(idea) {
    const stats = projectNodeStats(idea);
    const readiness = projectReadiness(idea);
    const currentNode = findProjectNode(idea, idea.currentNodeId);
    const currentStage = currentProjectStage(idea);
    const stages = projectNodesOf(idea).map((stage) => {
      const stageStats = nodeListStats([stage]);
      const current = currentStage?.id === stage.id;
      return '<button class="phase-step' + (current ? ' is-current' : '') + (stageStats.percent === 100 ? ' is-complete' : '') + '" data-action="open-stage" data-id="' + escapeHTML(idea.id) + '" data-node-id="' + escapeHTML(stage.id) + '" type="button"><span class="phase-step-code">' + escapeHTML(stage.code) + '</span><span class="phase-step-main"><strong>' + escapeHTML(stage.title) + '</strong><small>' + stageStats.completed + ' / ' + stageStats.total + ' 完成</small></span><span class="phase-step-progress"><i style="width:' + stageStats.percent + '%"></i></span></button>';
    }).join('');
    const checks = readiness.checks.map((check) =>
      '<span class="preflight-check ' + (check.passed ? 'is-ready' : 'is-missing') + '"><i data-lucide="' + (check.passed ? 'check' : 'minus') + '"></i>' + escapeHTML(check.label) + '</span>'
    ).join('');
    const missingCopy = readiness.missing.length
      ? '还缺：' + readiness.missing.map((check) => check.label).join('、')
      : '现有项目信息已覆盖全部基础检查项。';
    return '<section class="project-cockpit" aria-labelledby="projectCockpitTitle"><div class="project-cockpit-head"><div><p class="eyebrow">IDEAS 2.0 · PROJECT CONTROL</p><h2 id="projectCockpitTitle">项目驾驶舱</h2><p>从现有资料和节点实时计算，不改变项目原始数据。</p></div>' + readinessStatusMarkup(readiness) + '</div>' +
      '<div class="cockpit-metrics"><div><span>交付进度</span><strong>' + stats.percent + '%</strong><small>' + stats.completed + ' / ' + stats.total + ' 节点</small></div><div><span>当前阶段</span><strong>' + escapeHTML(currentStage?.code || '未指定') + '</strong><small>' + escapeHTML(currentStage?.title || '请选择执行节点') + '</small></div><div><span>准备度</span><strong>' + readiness.percent + '%</strong><small>' + readiness.passed + ' / ' + readiness.checks.length + ' 项</small></div><div><span>项目资料</span><strong>' + projectFilesOf(idea).length + '</strong><small>文档与附件</small></div></div>' +
      (currentNode ? '<div class="cockpit-current"><span><i data-lucide="circle-dot"></i>当前执行</span><strong>' + escapeHTML(currentNode.code + ' · ' + currentNode.title) + '</strong><small>' + escapeHTML(idea.nextAction || autoNodeAction(currentNode)) + '</small></div>' : '<div class="cockpit-current is-empty"><span><i data-lucide="circle-dashed"></i>当前执行</span><strong>还没有指定节点</strong><small>从下方节点树选择一个当前执行项。</small></div>') +
      (stages ? '<div class="phase-rail" aria-label="项目阶段">' + stages + '</div>' : '') +
      '<div class="preflight-preview"><div class="preflight-preview-head"><div><span>准备度检查预览</span><small>' + escapeHTML(missingCopy) + '</small></div><strong>' + readiness.percent + '%</strong></div><div class="preflight-checks">' + checks + '</div></div></section>';
  }

  function removeProjectNode(nodes, nodeId) {
    for (let index = 0; index < nodes.length; index += 1) {
      if (nodes[index].id === nodeId) return nodes.splice(index, 1)[0];
      const removed = removeProjectNode(nodes[index].children || [], nodeId);
      if (removed) return removed;
    }
    return null;
  }

  function projectNodeAttachmentMarkup(idea, node, attachment) {
    return '<figure class="node-attachment"><a href="' + escapeHTML(attachment.url) + '" target="_blank" rel="noopener"><img src="' + escapeHTML(attachment.url) + '" alt="' + escapeHTML(attachment.name || '节点截图') + '" loading="lazy" decoding="async" /></a><figcaption><span>' + escapeHTML(attachment.name || '截图') + '</span><button data-action="remove-node-attachment" data-id="' + idea.id + '" data-node-id="' + node.id + '" data-attachment-id="' + attachment.id + '" type="button" aria-label="删除截图"><i data-lucide="x"></i></button></figcaption></figure>';
  }

  function projectNodeMarkup(idea, node, parentNodeId) {
    if (!Array.isArray(node.children)) node.children = [];
    if (!Array.isArray(node.attachments)) node.attachments = [];
    if (!NODE_STATUS_LABELS[node.status]) node.status = 'not_started';
    const expanded = projectUi.expandedNodes.has(node.id);
    const current = idea.currentNodeId === node.id;
    const statusOptions = Object.entries(NODE_STATUS_LABELS).map(([status, label]) =>
      '<option value="' + status + '"' + (node.status === status ? ' selected' : '') + '>' + label + '</option>'
    ).join('');
    const attachments = node.attachments.map((attachment) => projectNodeAttachmentMarkup(idea, node, attachment)).join('');
    const children = expanded ? node.children.map((child) => projectNodeMarkup(idea, child, node.id)).join('') : '';
    return '<article class="project-node node-status-' + (node.status || 'not_started') + (current ? ' is-current' : '') + '" data-node-id="' + node.id + '" data-parent-node-id="' + (parentNodeId || '') + '" data-node-code="' + escapeHTML(node.code) + '">' +
      '<div class="project-node-row"><button class="node-drag-handle" data-node-drag data-id="' + idea.id + '" data-node-id="' + node.id + '" data-parent-node-id="' + (parentNodeId || '') + '" type="button" aria-label="上下拖动 ' + escapeHTML(node.code) + '" data-tooltip="拖动排序"><i data-lucide="grip-vertical"></i></button><button class="node-toggle" data-action="toggle-node" data-node-id="' + node.id + '" type="button" aria-label="' + (expanded ? '收起' : '展开') + escapeHTML(node.code) + '"><i data-lucide="chevron-' + (expanded ? 'down' : 'right') + '"></i></button><span class="node-code">' + escapeHTML(node.code) + '</span><input class="node-title-input" data-node-field="title" data-id="' + idea.id + '" data-node-id="' + node.id + '" value="' + escapeHTML(node.title || '') + '" maxlength="160" aria-label="' + escapeHTML(node.code) + ' 节点标题" /><select class="node-status-select" data-node-field="status" data-id="' + idea.id + '" data-node-id="' + node.id + '" aria-label="' + escapeHTML(node.code) + ' 节点状态">' + statusOptions + '</select><span class="node-child-count">' + node.children.length + ' 子节点</span><button class="node-icon-button current-node-button' + (current ? ' is-active' : '') + '" data-action="set-current-node" data-id="' + idea.id + '" data-node-id="' + node.id + '" type="button" aria-label="' + (current ? '取消当前执行节点' : '设为当前执行节点') + '" data-tooltip="' + (current ? '取消当前节点' : '设为当前节点') + '"><i data-lucide="' + (current ? 'circle-dot' : 'circle') + '"></i></button><button class="node-icon-button add-child-button" data-action="add-child-node" data-id="' + idea.id + '" data-node-id="' + node.id + '" type="button" aria-label="添加子节点" data-tooltip="添加子节点"><i data-lucide="list-plus"></i></button><button class="node-icon-button danger" data-action="delete-node" data-id="' + idea.id + '" data-node-id="' + node.id + '" type="button" aria-label="删除节点" data-tooltip="删除节点"><i data-lucide="trash-2"></i></button></div>' +
      '<div class="project-node-expanded"' + (expanded ? '' : ' hidden') + '><div class="project-node-body"><label><span>节点记录</span><textarea data-node-field="content" data-id="' + idea.id + '" data-node-id="' + node.id + '" rows="3" placeholder="记录说明、执行结果、AI 处理备注等">' + escapeHTML(node.content || '') + '</textarea></label><div class="node-attachments"><div class="node-attachments-head"><span>截图与图片</span><label class="node-upload-button"><i data-lucide="image-plus"></i>添加截图<input data-node-upload data-id="' + idea.id + '" data-node-id="' + node.id + '" type="file" accept="image/png,image/jpeg,image/gif,image/webp" hidden /></label></div><div class="node-attachment-grid">' + (attachments || '<span class="node-attachment-empty">还没有截图</span>') + '</div></div></div>' +
      (children ? '<div class="project-node-children">' + children + '</div>' : '') + '</div></article>';
  }

  function projectTreeMarkup(idea) {
    const nodes = projectNodesOf(idea);
    const stats = projectNodeStats(idea);
    const progress = stats.total ? Math.round((stats.completed / stats.total) * 100) : 0;
    const bulkOpen = projectUi.bulkIdeaId === idea.id;
    return '<section class="project-tree-section"><div class="project-tree-head"><div><p class="eyebrow">PROJECT NODES</p><h2>项目节点</h2><p>用连续编号拆解项目，AI 可以按编号记录进度或标记完成。</p></div><div class="project-tree-actions"><button class="button compact-button ghost-button" data-action="toggle-bulk-nodes" data-id="' + idea.id + '" type="button"><i data-lucide="clipboard-list"></i>批量录入</button><button class="button compact-button primary-button" data-action="add-root-node" data-id="' + idea.id + '" type="button"><i data-lucide="plus"></i>添加根节点</button></div></div>' +
      '<div class="project-node-summary"><div><strong>' + stats.completed + '</strong><span>/ ' + stats.total + ' 已完成</span></div><div class="node-progress-track"><span style="width:' + progress + '%"></span></div><span>' + stats.inProgress + ' 个进行中</span></div>' +
      '<div class="bulk-node-panel"' + (bulkOpen ? '' : ' hidden') + '><label for="bulkNodeInput">批量粘贴节点</label><p>每行一个节点；使用两个空格或 Tab 表示下一级。</p><textarea id="bulkNodeInput" rows="8" placeholder="产品范围\n  个人版页面\n    图片上传\n    图片预览\n  数据管理\n    删除与恢复"></textarea><div><button class="button compact-button ghost-button" data-action="toggle-bulk-nodes" data-id="' + idea.id + '" type="button">取消</button><button class="button compact-button primary-button" data-action="import-bulk-nodes" data-id="' + idea.id + '" type="button"><i data-lucide="import"></i>导入节点</button></div></div>' +
      '<div class="project-tree">' + (nodes.length ? nodes.map((node) => projectNodeMarkup(idea, node, null)).join('') : '<div class="project-tree-empty"><i data-lucide="list-tree"></i><div><strong>还没有项目节点</strong><span>添加一个根节点，或一次粘贴完整的项目清单。</span></div></div>') + '</div></section>';
  }

  function flatProjectNodes(idea) {
    const flattened = [];
    function append(nodes, depth) {
      (nodes || []).forEach((node) => {
        flattened.push({ node, depth });
        append(node.children, depth + 1);
      });
    }
    append(projectNodesOf(idea), 0);
    return flattened;
  }

  function executionWorkspaceMarkup(idea) {
    const nodes = flatProjectNodes(idea);
    const currentNode = findProjectNode(idea, idea.currentNodeId);
    const nodeOptions = nodes.map(({ node, depth }) =>
      '<option value="' + node.id + '"' + (idea.currentNodeId === node.id ? ' selected' : '') + '>' + '　'.repeat(depth) + escapeHTML(node.code + ' · ' + (node.title || '未命名节点')) + '</option>'
    ).join('');
    return '<section class="execution-workspace"><div class="editor-section-head execution-head"><span>05</span><div><h2>把它往前推一步</h2><p>当前行动、完成线和项目节点使用同一套执行结构。</p></div></div><div class="execution-fields"><div><label class="field-label" for="detailCurrentNode">当前执行节点</label><select class="text-input" id="detailCurrentNode" name="currentNodeId"' + (nodes.length ? '' : ' disabled') + '><option value="">' + (nodes.length ? '暂不指定' : '请先添加项目节点') + '</option>' + nodeOptions + '</select></div><div><label class="field-label" for="detailNextAction">下一步动作</label><input class="text-input input-large" id="detailNextAction" name="nextAction" value="' + escapeHTML(idea.nextAction) + '" placeholder="选择节点后自动生成，也可以补充说明" /></div><div><label class="field-label" for="detailFinishLine">完成线</label><textarea class="text-input" id="detailFinishLine" name="finishLine" rows="2">' + escapeHTML(idea.finishLine) + '</textarea></div></div>' +
      (currentNode ? '<div class="current-node-strip"><span class="node-code">' + escapeHTML(currentNode.code) + '</span><strong>' + escapeHTML(currentNode.title) + '</strong><span class="node-status-text ' + currentNode.status + '">' + NODE_STATUS_LABELS[currentNode.status || 'not_started'] + '</span></div>' : '') + projectTreeMarkup(idea) + '</section>';
  }

  function tagsMarkup(tags) {
    if (!tags || !tags.length) return '<span class="tag">未分类</span>';
    return tags.slice(0, 3).map((tag) => '<span class="tag">' + escapeHTML(tag) + '</span>').join('');
  }

  function statusPill(idea) {
    return '<span class="status-pill ' + idea.status + '">' + STATUS_LABELS[idea.status] + '</span>';
  }

  function statusMenuMarkup(idea) {
    const options = Object.entries(STATUS_LABELS).map(([status, label]) =>
      '<button class="status-menu-option ' + (idea.status === status ? 'is-current' : '') + '" data-action="move" data-status="' + status + '" data-id="' + idea.id + '" type="button" role="menuitem"><span class="status-menu-dot ' + status + '"></span>' + label + (idea.status === status ? '<i data-lucide="check"></i>' : '') + '</button>'
    ).join('');
    return '<div class="status-menu-wrap"><button class="quick-status" data-action="status-menu" data-id="' + idea.id + '" type="button" aria-label="快速修改状态：' + escapeHTML(idea.title) + '" aria-expanded="false" data-tooltip="快速改状态"><i data-lucide="arrow-right-left"></i></button><div class="status-menu" role="menu" hidden><span class="status-menu-title">移动到</span>' + options + '</div></div>';
  }

  function emptyState(icon, title, copy, action) {
    return '<div class="empty-list"><div class="empty-list-icon"><i data-lucide="' + icon + '"></i></div><strong>' + title + '</strong><p>' + copy + '</p>' + (action || '') + '</div>';
  }

  function pageHeader(eyebrow, title, copy, action) {
    return '<section class="route-header"><div><p class="eyebrow">' + eyebrow + '</p><h1 class="route-title">' + title + '</h1><p class="route-copy">' + copy + '</p></div>' + (action ? '<div class="route-actions">' + action + '</div>' : '') + '</section>';
  }

  function basicIdeaRow(idea) {
    return '<article class="idea-row" data-action="open-idea" data-id="' + idea.id + '" tabindex="0" aria-label="打开想法：' + escapeHTML(idea.title) + '">' +
      '<span class="row-accent ' + idea.status + '"></span>' +
      '<div class="row-main"><div class="row-title-line"><h3 class="row-title">' + escapeHTML(idea.title) + '</h3>' + statusPill(idea) + '</div>' +
      '<p class="row-description">' + escapeHTML(idea.problem || '还没有补充它想解决的问题') + '</p>' +
      '<div class="row-bottom">' + tagsMarkup(idea.tags) + (idea.nextAction ? '<span class="row-next"><i data-lucide="arrow-right"></i>' + escapeHTML(idea.nextAction) + '</span>' : '') + '<span class="row-updated"><i data-lucide="clock-3"></i>更新于 ' + formatTimestamp(idea.updatedAt) + '</span></div></div>' +
      '<div class="row-tools">' + statusMenuMarkup(idea) + '<button class="quick-delete" data-action="delete" data-id="' + idea.id + '" type="button" aria-label="快速删除：' + escapeHTML(idea.title) + '" data-tooltip="快速删除"><i data-lucide="trash-2"></i></button><div class="row-score"><span class="score-label">验证优先级</span><span class="score-value">' + scoreOf(idea) + '<small>/10</small></span></div></div></article>';
  }

  function filteredAllIdeas() {
    const query = state.query.trim().toLowerCase();
    const result = state.ideas.filter((idea) => {
      if (state.tag !== 'all' && !idea.tags.includes(state.tag)) return false;
      if (!query) return true;
      return [idea.title, idea.problem, idea.nextAction, idea.audience, ...idea.tags].join(' ').toLowerCase().includes(query);
    });
    result.sort((left, right) => {
      if (state.sort === 'score') return scoreOf(right) - scoreOf(left);
      if (state.sort === 'created') return new Date(right.createdAt) - new Date(left.createdAt);
      if (state.sort === 'title') return left.title.localeCompare(right.title, 'zh-CN');
      return new Date(right.updatedAt) - new Date(left.updatedAt);
    });
    return result;
  }

  function allResultsMarkup() {
    const ideas = filteredAllIdeas();
    const filtered = state.query.trim() || state.tag !== 'all';
    return '<div class="list-meta"><span>' + (ideas.length ? '显示 ' + ideas.length + ' 个想法' : '没有匹配的想法') + '</span>' +
      (filtered ? '<button class="clear-filter" data-action="clear-filter" type="button">清除筛选</button>' : '') + '</div>' +
      '<div class="idea-list">' + (ideas.length ? ideas.map(basicIdeaRow).join('') : emptyState('search-x', '没有找到匹配的想法', '换一个关键词，或者清除当前筛选。')) + '</div>';
  }

  function renderAllPage() {
    const tags = Array.from(new Set(state.ideas.flatMap((idea) => idea.tags))).sort((a, b) => a.localeCompare(b, 'zh-CN'));
    const focus = focusIdea();
    return pageHeader('IDEA LIBRARY', '全部想法', '完整索引负责查找和比较；真正的处理工作交给其他页面。', '<button class="button primary-button" data-action="capture" type="button"><i data-lucide="plus"></i>新想法</button>') +
      '<section class="summary-strip" aria-label="想法统计">' +
      '<a href="#/inbox"><span>待整理</span><strong>' + statusCount('inbox') + '</strong></a>' +
      '<a href="#/try"><span>实验中</span><strong>' + statusCount('try') + '</strong></a>' +
      '<a href="#/later"><span>暂存</span><strong>' + statusCount('later') + '</strong></a>' +
      '<a href="#/done"><span>已完成</span><strong>' + statusCount('done') + '</strong></a></section>' +
      (focus ? '<section class="focus-ribbon"><div class="focus-ribbon-label"><i data-lucide="target"></i><span>当前专注</span></div><div class="focus-ribbon-main"><strong>' + escapeHTML(focus.title) + '</strong><span>' + escapeHTML(focus.nextAction || '补充下一步动作') + '</span></div><button class="mini-button" data-action="open-idea" data-id="' + focus.id + '" type="button">继续推进<i data-lucide="arrow-right"></i></button></section>' : '') +
      '<section class="route-section"><div class="section-heading"><div><h2>想法索引</h2><p>搜索、筛选并比较所有记录。</p></div><span class="title-count">' + state.ideas.length + '</span></div>' +
      '<div class="toolbar"><label class="search-box" for="searchInput"><i data-lucide="search"></i><input id="searchInput" type="search" value="' + escapeHTML(state.query) + '" placeholder="搜索标题、问题或标签" autocomplete="off" /></label><div class="toolbar-selects">' +
      '<label class="select-label" for="sortSelect"><span>排序</span><select id="sortSelect"><option value="updated"' + (state.sort === 'updated' ? ' selected' : '') + '>最近更新</option><option value="score"' + (state.sort === 'score' ? ' selected' : '') + '>优先验证</option><option value="created"' + (state.sort === 'created' ? ' selected' : '') + '>最近记录</option><option value="title"' + (state.sort === 'title' ? ' selected' : '') + '>按名称</option></select></label>' +
      '<label class="select-label" for="tagSelect"><span>标签</span><select id="tagSelect"><option value="all">全部</option>' + tags.map((tag) => '<option value="' + escapeHTML(tag) + '"' + (state.tag === tag ? ' selected' : '') + '>' + escapeHTML(tag) + '</option>').join('') + '</select></label></div></div>' +
      '<div id="allResults">' + allResultsMarkup() + '</div></section>';
  }

  function dashboardProjectMarkup(idea) {
    const stats = projectNodeStats(idea);
    const readiness = projectReadiness(idea);
    const currentNode = findProjectNode(idea, idea.currentNodeId);
    const stage = currentProjectStage(idea);
    return '<article class="dashboard-project-row"><button class="dashboard-project-main" data-action="open-idea" data-id="' + escapeHTML(idea.id) + '" type="button"><span class="dashboard-project-status ' + escapeHTML(idea.status) + '"></span><span class="dashboard-project-copy"><span class="dashboard-project-title"><strong>' + escapeHTML(idea.title) + '</strong>' + statusPill(idea) + '</span><small>' + escapeHTML(currentNode ? currentNode.code + ' · ' + currentNode.title : '尚未指定当前执行节点') + '</small></span></button><div class="dashboard-project-stage"><span>当前阶段</span><strong>' + escapeHTML(stage?.code || '—') + '</strong><small>' + escapeHTML(stage?.title || '未开始') + '</small></div><div class="dashboard-project-progress"><span><small>节点进度</small><strong>' + stats.percent + '%</strong></span><div><i style="width:' + stats.percent + '%"></i></div><small>' + stats.completed + ' / ' + stats.total + '</small></div><div class="dashboard-project-readiness"><small>准备度</small>' + readinessStatusMarkup(readiness) + '<span>' + readiness.percent + '%</span></div><button class="icon-button" data-action="open-idea" data-id="' + escapeHTML(idea.id) + '" type="button" aria-label="打开项目：' + escapeHTML(idea.title) + '"><i data-lucide="arrow-right"></i></button></article>';
  }

  function renderDashboardPage() {
    const projects = projectIdeas().sort((left, right) => new Date(right.updatedAt) - new Date(left.updatedAt));
    const totals = projects.reduce((summary, idea) => {
      const stats = projectNodeStats(idea);
      summary.nodes += stats.total;
      summary.completed += stats.completed;
      summary.inProgress += stats.inProgress;
      if (projectReadiness(idea).status === 'pass') summary.ready += 1;
      return summary;
    }, { nodes: 0, completed: 0, inProgress: 0, ready: 0 });
    const overall = totals.nodes ? Math.round((totals.completed / totals.nodes) * 100) : 0;
    const rows = projects.map(dashboardProjectMarkup).join('');
    return pageHeader('PRODUCT DEVELOPMENT OS', '研发驾驶舱', '把项目准备度、当前阶段和交付进度放在同一张工作视图里。', '<button class="button primary-button" data-action="capture" type="button"><i data-lucide="plus"></i>新项目想法</button>') +
      '<section class="dashboard-metrics" aria-label="研发概览"><div><span>项目</span><strong>' + projects.length + '</strong><small>含资料或执行节点</small></div><div><span>总体进度</span><strong>' + overall + '%</strong><small>' + totals.completed + ' / ' + totals.nodes + ' 节点</small></div><div><span>进行中节点</span><strong>' + totals.inProgress + '</strong><small>需要持续推进</small></div><div><span>基础检查通过</span><strong>' + totals.ready + '</strong><small>准备度预览 PASS</small></div></section>' +
      '<section class="dashboard-flow"><div class="section-heading"><div><h2>项目执行流</h2><p>优先处理有当前节点但仍有准备度缺项的项目。</p></div><span class="title-count">' + projects.length + '</span></div><div class="dashboard-project-list">' + (rows || emptyState('layout-dashboard', '还没有研发项目', '为想法添加项目资料或执行节点后，它会进入驾驶舱。', '<button class="button primary-button" data-action="capture" type="button"><i data-lucide="plus"></i>记录项目想法</button>')) + '</div></section>';
  }

  function renderInboxPage() {
    const ideas = state.ideas.filter((idea) => idea.status === 'inbox').sort((a, b) => new Date(b.createdAt) - new Date(a.createdAt));
    const list = ideas.length ? ideas.map((idea) =>
      '<article class="triage-card"><div class="triage-card-top"><div><span class="triage-time">' + formatRelative(idea.createdAt) + '</span><h3>' + escapeHTML(idea.title) + '</h3></div><span class="score-chip">' + scoreOf(idea) + '/10</span></div>' +
      '<p>' + escapeHTML(idea.problem || '还没有补充它想解决的问题。') + '</p><div class="triage-tags">' + tagsMarkup(idea.tags) + '</div>' +
      '<div class="triage-actions"><button class="button compact-button primary-button" data-action="move" data-status="try" data-id="' + idea.id + '" type="button"><i data-lucide="flask-conical"></i>准备尝试</button><button class="button compact-button ghost-button" data-action="move" data-status="later" data-id="' + idea.id + '" type="button"><i data-lucide="archive"></i>以后再说</button><button class="text-button" data-action="open-idea" data-id="' + idea.id + '" type="button">补充详情<i data-lucide="arrow-right"></i></button></div></article>'
    ).join('') : emptyState('inbox', '收件箱已经清空', '新想法仍会先在这里停一下，等你决定下一步。', '<button class="button primary-button" data-action="capture" type="button"><i data-lucide="plus"></i>记录想法</button>');
    return pageHeader('CAPTURE & TRIAGE', '收件箱', '这里只有一个任务：接住新想法，并决定它接下来去哪里。', '<span class="page-count"><strong>' + ideas.length + '</strong> 待整理</span>') +
      '<section class="quick-capture"><form id="quickCaptureForm"><div class="quick-capture-icon"><i data-lucide="lightbulb"></i></div><label for="quickCaptureInput">脑中刚刚冒出了什么？</label><div class="quick-capture-row"><input id="quickCaptureInput" name="title" required maxlength="80" placeholder="先写一句话，不用完整" /><button class="button primary-button" type="submit">记下</button></div></form></section>' +
      '<section class="decision-lane" aria-label="收件箱处理流程"><div><span>01</span><strong>有价值吗</strong><small>问题是否真实</small></div><i data-lucide="arrow-right"></i><div><span>02</span><strong>现在做吗</strong><small>注意力是否允许</small></div><i data-lucide="arrow-right"></i><div><span>03</span><strong>放到哪里</strong><small>尝试或暂存</small></div></section>' +
      '<section class="route-section"><div class="section-heading"><div><h2>待整理</h2><p>每次只判断一条，不在这里展开项目。</p></div></div><div class="triage-list">' + list + '</div></section>';
  }

  function renderTryPage() {
    const ideas = state.ideas.filter((idea) => idea.status === 'try').sort((a, b) => scoreOf(b) - scoreOf(a));
    const focus = focusIdea();
    const candidates = ideas.map((idea) =>
      '<article class="experiment-card ' + (focus && focus.id === idea.id ? 'is-focus' : '') + '"><div class="experiment-card-head"><div>' + statusPill(idea) + '<h3>' + escapeHTML(idea.title) + '</h3></div><span class="score-value">' + scoreOf(idea) + '<small>/10</small></span></div>' +
      '<div class="experiment-facts"><div><span>要验证</span><strong>' + escapeHTML(idea.experimentGoal || '还没有定义验证目标') + '</strong></div><div><span>下一步</span><strong>' + escapeHTML(idea.nextAction || '还没有下一步动作') + '</strong></div><div><span>完成线</span><strong>' + escapeHTML(idea.finishLine || '还没有设定完成线') + '</strong></div></div>' +
      '<div class="experiment-card-footer"><span class="experiment-state"><i data-lucide="activity"></i>' + EXPERIMENT_LABELS[idea.experimentStatus || 'not_started'] + '</span><div><button class="text-button" data-action="focus" data-id="' + idea.id + '" type="button">' + (focus && focus.id === idea.id ? '取消专注' : '设为专注') + '</button><button class="mini-button" data-action="open-idea" data-id="' + idea.id + '" type="button">编辑计划</button><button class="mini-button" data-action="done" data-id="' + idea.id + '" type="button"><i data-lucide="check"></i>完成</button></div></div></article>'
    ).join('');
    return pageHeader('48-HOUR EXPERIMENTS', '准备尝试', '把值得做的方向压缩成小实验，用事实决定是否继续。', '<button class="button primary-button" data-action="capture" type="button"><i data-lucide="plus"></i>添加实验</button>') +
      (focus ? '<section class="focus-stage"><div class="focus-stage-mark"><i data-lucide="target"></i></div><div class="focus-stage-copy"><span>当前专注 · 只保留一个</span><h2>' + escapeHTML(focus.title) + '</h2><p><i data-lucide="arrow-right"></i>' + escapeHTML(focus.nextAction || '补充下一步动作') + '</p></div><div class="focus-stage-actions"><span class="experiment-state">' + EXPERIMENT_LABELS[focus.experimentStatus || 'not_started'] + '</span><button class="button ghost-button" data-action="open-idea" data-id="' + focus.id + '" type="button">打开实验</button></div></section>' : emptyState('target', '还没有当前专注', '从收件箱挑一个值得验证的想法，开始第一个小实验。', '<a class="button primary-button" href="#/inbox">去收件箱挑选</a>')) +
      '<section class="route-section"><div class="section-heading"><div><h2>实验队列</h2><p>按验证优先级排列，当前专注以外的项目保持等待。</p></div><span class="title-count">' + ideas.length + '</span></div><div class="experiment-grid">' + (candidates || emptyState('flask-conical', '实验队列是空的', '先把一个想法移到准备尝试。')) + '</div></section>';
  }

  function renderLaterPage() {
    const ideas = state.ideas.filter((idea) => idea.status === 'later').sort((a, b) => new Date(b.updatedAt) - new Date(a.updatedAt));
    const rows = ideas.map((idea) =>
      '<article class="parking-row"><div class="parking-age"><strong>' + parkedDays(idea.updatedAt) + '</strong><span>天</span></div><div class="parking-main"><div class="row-title-line"><h3>' + escapeHTML(idea.title) + '</h3>' + tagsMarkup(idea.tags) + '</div><p>' + escapeHTML(idea.problem || '还没有补充问题描述') + '</p><span class="parking-next">上次下一步：' + escapeHTML(idea.nextAction || '未填写') + '</span></div><div class="parking-actions"><button class="mini-button" data-action="move" data-status="inbox" data-id="' + idea.id + '" type="button">重新判断</button><button class="button compact-button primary-button" data-action="move" data-status="try" data-id="' + idea.id + '" type="button"><i data-lucide="play"></i>重新启动</button></div></article>'
    ).join('');
    return pageHeader('SOMEDAY, NOT NOW', '以后再说', '暂存不是放弃。这里保护注意力，也保留未来重新启动的入口。', '<span class="page-count"><strong>' + ideas.length + '</strong> 个暂存</span>') +
      '<section class="quiet-band"><i data-lucide="archive"></i><div><strong>只有条件变化时才重启</strong><span>时间、资源或问题的重要性发生变化，再把它带回实验队列。</span></div></section>' +
      '<section class="route-section"><div class="section-heading"><div><h2>暂存清单</h2><p>按最近整理时间排列。</p></div></div><div class="parking-list">' + (rows || emptyState('archive', '这里暂时是空的', '不急着做的想法可以安心放在这里。')) + '</div></section>';
  }

  function renderDonePage() {
    const ideas = state.ideas.filter((idea) => idea.status === 'done').sort((a, b) => new Date(b.updatedAt) - new Date(a.updatedAt));
    const experiments = ideas.filter((idea) => idea.experimentStatus === 'completed').length;
    const records = ideas.map((idea) =>
      '<article class="outcome-card"><div class="outcome-icon"><i data-lucide="check"></i></div><div class="outcome-main"><div class="row-title-line"><h3>' + escapeHTML(idea.title) + '</h3><span class="outcome-date">' + formatRelative(idea.updatedAt) + '</span></div><p class="outcome-line"><span>完成线</span>' + escapeHTML(idea.finishLine || '已完成当前阶段') + '</p>' + (idea.experimentResult ? '<p class="outcome-result"><span>得到的事实</span>' + escapeHTML(idea.experimentResult) + '</p>' : '') + '<div class="row-bottom">' + tagsMarkup(idea.tags) + '</div></div><div class="outcome-actions"><button class="mini-button" data-action="open-idea" data-id="' + idea.id + '" type="button">查看记录</button><button class="text-button" data-action="move" data-status="try" data-id="' + idea.id + '" type="button">重新打开</button></div></article>'
    ).join('');
    return pageHeader('SHIPPED & LEARNED', '已完成', '这里保留结果和事实，让每次尝试都能成为下一次判断的依据。', '') +
      '<section class="completion-summary"><div><span>完成总数</span><strong>' + ideas.length + '</strong></div><div><span>完成实验</span><strong>' + experiments + '</strong></div><div><span>本周完成</span><strong>' + currentWeekCompleted().length + '</strong></div></section>' +
      '<section class="route-section"><div class="section-heading"><div><h2>成果记录</h2><p>完成不代表永远结束，只代表这一阶段已经闭环。</p></div></div><div class="outcome-list">' + (records || emptyState('circle-check', '还没有完成记录', '完成第一个小实验后，它会出现在这里。', '<a class="button primary-button" href="#/try">查看实验队列</a>')) + '</div></section>';
  }

  function weekBounds(reference) {
    const now = reference instanceof Date ? new Date(reference) : new Date();
    const shanghai = new Date(now.getTime() + WEEKLY_TIMEZONE_OFFSET);
    const day = shanghai.getUTCDay() || 7;
    shanghai.setUTCHours(0, 0, 0, 0);
    shanghai.setUTCDate(shanghai.getUTCDate() - day + 1);
    const start = new Date(shanghai.getTime() - WEEKLY_TIMEZONE_OFFSET);
    const end = new Date(start.getTime() + 7 * 86400000);
    return { start, end };
  }

  function weekRange(reference) {
    const { start, end } = weekBounds(reference);
    const sunday = new Date(end.getTime() - 1);
    const format = (date) => date.toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric', timeZone: WEEKLY_TIMEZONE });
    return format(start) + ' - ' + format(sunday);
  }

  function weeklyTimestamp(value) {
    const date = new Date(value);
    if (!Number.isFinite(date.getTime())) return '时间未知';
    return date.toLocaleString('zh-CN', {
      month: 'numeric',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
      timeZone: WEEKLY_TIMEZONE
    });
  }

  function weeklyPeriodLabel(weekStart, weekEnd) {
    const start = dateOnlyValue(weekStart);
    const end = dateOnlyValue(weekEnd);
    if (!start || !end) return '历史周报';
    const [startYear, startMonth, startDay] = start.split('-').map(Number);
    const [endYear, endMonth, endDay] = end.split('-').map(Number);
    const finalDay = new Date(Date.UTC(endYear, endMonth - 1, endDay) - 86400000);
    const startLabel = startYear === finalDay.getUTCFullYear()
      ? startMonth + '/' + startDay
      : startYear + '/' + startMonth + '/' + startDay;
    const endLabel = (startYear === finalDay.getUTCFullYear() ? '' : finalDay.getUTCFullYear() + '/')
      + (finalDay.getUTCMonth() + 1) + '/' + finalDay.getUTCDate();
    return startLabel + ' - ' + endLabel;
  }

  function inPeriod(value, start, end) {
    const timestamp = new Date(value).getTime();
    return Number.isFinite(timestamp) && timestamp >= start.getTime() && timestamp < end.getTime();
  }

  function projectAgeDays(idea) {
    const started = new Date(idea.createdAt).getTime();
    const finished = Date.now();
    if (!Number.isFinite(started) || !Number.isFinite(finished)) return 0;
    return Math.max(1, Math.ceil((finished - started) / 86400000));
  }

  function liveWeeklyReport() {
    const { start, end } = weekBounds();
    const newIdeas = state.ideas.filter((idea) => inPeriod(idea.createdAt, start, end));
    const updatedIdeas = state.ideas.filter((idea) => inPeriod(idea.updatedAt, start, end));
    const completedIdeas = state.ideas.filter((idea) => idea.status === 'done' && inPeriod(idea.completedAt || idea.updatedAt, start, end));
    const completedNodes = [];
    const touchedProjectIds = new Set();
    const executableProjects = projectIdeas().filter((idea) => projectNodesOf(idea).length > 0);
    const activeProjects = executableProjects.filter((idea) => {
      const stats = projectNodeStats(idea);
      return idea.status === 'try' || stats.inProgress > 0;
    }).sort((left, right) => new Date(right.updatedAt) - new Date(left.updatedAt));
    projectIdeas().forEach((idea) => {
      let touched = inPeriod(idea.updatedAt, start, end);
      walkProjectNodes(projectNodesOf(idea), (node) => {
        if (inPeriod(node.updatedAt, start, end)) touched = true;
        if (node.status === 'completed' && inPeriod(node.completedAt || node.updatedAt, start, end)) {
          completedNodes.push({ idea, node, timestamp: node.completedAt || node.updatedAt });
        }
      });
      if (touched) touchedProjectIds.add(idea.id);
    });
    completedNodes.sort((left, right) => new Date(right.timestamp) - new Date(left.timestamp));
    const inProgressNodes = activeProjects.reduce((count, idea) => count + projectNodeStats(idea).inProgress, 0);
    return { start, end, newIdeas, updatedIdeas, completedIdeas, completedNodes, activeProjects, touchedProjects: touchedProjectIds.size, inProgressNodes };
  }

  function weeklyAutomationMarkup() {
    const automation = state.weeklyAutomation || {};
    const available = automation.available !== false;
    const enabled = available && Boolean(automation.enabled);
    const emailConfigured = Boolean(automation.configured);
    const scheduleTime = textValue(automation.schedule?.time, '09:00');
    const schedule = '每周一 ' + scheduleTime;
    const timezone = textValue(automation.timezone, WEEKLY_TIMEZONE);
    const nextRun = automation.nextRunAt ? weeklyTimestamp(automation.nextRunAt) : '等待服务端调度';
    const heading = !available ? '自动化状态暂不可用' : enabled ? '自动周报已启用' : '自动周报未启用';
    const taskClass = !available ? 'is-waiting' : enabled ? 'is-on' : 'is-off';
    const taskIcon = !available ? 'cloud-off' : enabled ? 'check-circle-2' : 'pause-circle';
    const taskLabel = !available ? '服务连接异常' : enabled ? '定时任务运行中' : '定时任务已暂停';
    const emailClass = !available ? 'is-waiting' : emailConfigured ? 'is-on' : 'is-waiting';
    const emailLabel = !available ? '邮箱状态未知' : emailConfigured ? '邮件通知已连接' : '邮箱待配置';
    return '<section class="weekly-automation-band"><div class="weekly-automation-icon"><i data-lucide="calendar-clock"></i></div><div class="weekly-automation-main"><span>AUTOMATED WEEKLY REPORT</span><strong>' + heading + '</strong><small>' + escapeHTML(schedule) + ' · ' + escapeHTML(timezone) + ' · 下次 ' + escapeHTML(nextRun) + '</small></div><div class="weekly-automation-state"><span class="automation-state ' + taskClass + '"><i data-lucide="' + taskIcon + '"></i>' + taskLabel + '</span><span class="automation-state ' + emailClass + '"><i data-lucide="mail"></i>' + emailLabel + '</span></div></section>';
  }

  function weeklyProjectRows(projects) {
    return projects.slice(0, 12).map((idea) => {
      const stats = projectNodeStats(idea);
      const current = findProjectNode(idea, idea.currentNodeId);
      const stage = currentProjectStage(idea);
      const statusClass = stats.inProgress ? 'in_progress' : idea.status === 'done' ? 'completed' : 'not_started';
      const statusLabel = stats.inProgress ? stats.inProgress + ' 个进行中' : idea.status === 'done' ? '已完成' : STATUS_LABELS[idea.status];
      return '<article class="weekly-project-row"><button data-action="open-idea" data-id="' + escapeHTML(idea.id) + '" type="button"><strong>' + escapeHTML(idea.title) + '</strong><small>' + escapeHTML(current ? current.code + ' · ' + current.title : '尚未指定当前节点') + '</small></button><div><span>当前阶段</span><strong>' + escapeHTML(stage?.code || '—') + '</strong></div><div><span>节点进度</span><strong>' + stats.percent + '%</strong><small>' + stats.completed + ' / ' + stats.total + '</small></div><div><span>持续时间</span><strong>' + projectAgeDays(idea) + ' 天</strong><small>' + weeklyTimestamp(idea.updatedAt) + ' 更新</small></div><span class="node-status-text ' + statusClass + '">' + statusLabel + '</span></article>';
    }).join('');
  }

  function weeklyHistoryRecord(content, ideaId) {
    if (ideaById(ideaId)) {
      return '<button class="weekly-history-record" data-action="open-idea" data-id="' + escapeHTML(ideaId) + '" type="button">' + content + '<i data-lucide="arrow-up-right"></i></button>';
    }
    return '<div class="weekly-history-record">' + content + '</div>';
  }

  function weeklyHistoryIdeaRecords(items) {
    return (items || []).slice(0, 5).map((item) => weeklyHistoryRecord(
      '<span><strong>' + escapeHTML(item.title) + '</strong><small>' + weeklyTimestamp(item.timestamp) + '</small></span>',
      item.ideaId
    )).join('');
  }

  function weeklyHistoryNodeRecords(items) {
    return (items || []).slice(0, 5).map((item) => weeklyHistoryRecord(
      '<span class="weekly-history-node-copy"><span class="node-code">' + escapeHTML(item.code || '节点') + '</span><span><strong>' + escapeHTML(item.title) + '</strong><small>' + escapeHTML(item.ideaTitle) + ' · ' + weeklyTimestamp(item.completedAt) + '</small></span></span>',
      item.ideaId
    )).join('');
  }

  function weeklyHistoryProjectRecords(projects) {
    return (projects || []).slice(0, 5).map((project) => {
      const progress = project.nodeProgress || {};
      const current = project.currentNode;
      return weeklyHistoryRecord(
        '<span class="weekly-history-project-copy"><span><strong>' + escapeHTML(project.title) + '</strong><small>' + escapeHTML(current ? current.code + ' · ' + current.title : '尚未指定节点') + '</small></span><span class="weekly-history-record-meta">' + nonnegativeInteger(progress.percent, 100) + '% · ' + nonnegativeInteger(project.durationDays, 100000) + ' 天</span></span>',
        project.ideaId
      );
    }).join('');
  }

  function weeklyHistoryGroup(title, count, records, emptyLabel) {
    const total = nonnegativeInteger(count);
    const remainder = records ? Math.max(0, total - 5) : 0;
    const more = remainder ? '<p class="weekly-history-more">另有 ' + remainder + ' 条记录</p>' : '';
    return '<section class="weekly-history-group"><div><h3>' + escapeHTML(title) + '</h3><span>' + total + '</span></div><div class="weekly-history-records">' + (records ? records + more : '<p>' + escapeHTML(emptyLabel) + '</p>') + '</div></section>';
  }

  function weeklyAiInsightsMarkup(report, compact) {
    const insight = report && report.aiInsights;
    if (!insight || insight.status === 'disabled') return '';
    if (insight.status !== 'succeeded') {
      const label = insight.status === 'pending' ? '本地模型分析中' : '本次 AI 洞察未生成';
      return '<section class="weekly-ai-insights is-' + escapeHTML(insight.status) + '"><div class="weekly-ai-title"><i data-lucide="sparkles"></i><div><span>LOCAL AI · QWEN</span><h2>' + label + '</h2></div></div></section>';
    }
    const list = (title, values) => '<div class="weekly-ai-group"><h3>' + escapeHTML(title) + '</h3><ul>' + ((values || []).map((value) => '<li>' + escapeHTML(value) + '</li>').join('') || '<li>无</li>') + '</ul></div>';
    return '<section class="weekly-ai-insights' + (compact ? ' is-compact' : '') + '"><div class="weekly-ai-title"><i data-lucide="sparkles"></i><div><span>LOCAL AI · ' + escapeHTML(insight.model || 'QWEN3 4B') + '</span><h2>本地模型周报洞察</h2><p>' + escapeHTML(insight.summary) + '</p></div></div><div class="weekly-ai-grid">' + list('主要成果', insight.achievements) + list('风险与阻塞', insight.risks) + list('趋势', insight.trends) + '<div class="weekly-ai-focus"><span>下周唯一重点</span><strong>' + escapeHTML(insight.nextWeekFocus) + '</strong></div></div></section>';
  }

  function weeklyHistoryMarkup() {
    const reports = (state.weeklyReports || []).slice().sort((a, b) => String(b.weekStart).localeCompare(String(a.weekStart))).slice(0, 6);
    if (!reports.length) return '<div class="weekly-history-empty"><i data-lucide="history"></i><div><strong>还没有自动周报</strong><span>首份报告会在下一个计划时间生成并保存在这里。</span></div></div>';
    return reports.map((report, index) => {
      const summary = report.summary || {};
      const period = weeklyPeriodLabel(report.weekStart, report.weekEnd);
      const delivery = report.delivery || {};
      const emailStatus = delivery.errorCode === 'smtp_not_configured' ? 'not_configured' : delivery.status;
      const emailLabels = { sent: '邮件已发送', pending: '等待发送', failed: '发送失败', not_configured: '未配置邮箱' };
      const items = report.items || {};
      const unavailableLabel = report.items ? null : '旧版周报未保存明细';
      const details = weeklyAiInsightsMarkup(report, true) + weeklyHistoryGroup('新增想法', summary.newIdeas, weeklyHistoryIdeaRecords(items.newIdeas), unavailableLabel || '这一周没有新增想法')
        + weeklyHistoryGroup('更新想法', summary.updatedIdeas, weeklyHistoryIdeaRecords(items.updatedIdeas), unavailableLabel || '这一周没有更新想法')
        + weeklyHistoryGroup('完成想法', summary.completedIdeas, weeklyHistoryIdeaRecords(items.completedIdeas), unavailableLabel || '这一周没有完成想法')
        + weeklyHistoryGroup('完成节点', summary.completedNodes, weeklyHistoryNodeRecords(items.completedNodes), unavailableLabel || '这一周没有完成节点')
        + weeklyHistoryGroup('进行中项目', summary.inProgressProjects, weeklyHistoryProjectRecords(report.projects), '这一周没有进行中项目');
      return '<details class="weekly-history-report"' + (index === 0 ? ' open' : '') + '><summary class="weekly-history-row"><span class="weekly-history-main"><span>' + escapeHTML(period) + '</span><strong>' + nonnegativeInteger(summary.completedIdeas) + ' 个想法完成 · ' + nonnegativeInteger(summary.completedNodes) + ' 个节点完成</strong><small>生成于 ' + weeklyTimestamp(report.generatedAt) + '</small></span><span class="weekly-history-metric"><span>活跃项目</span><strong>' + nonnegativeInteger(summary.inProgressProjects) + '</strong></span><span class="weekly-history-metric"><span>本周更新</span><strong>' + nonnegativeInteger(summary.updatedIdeas) + '</strong></span><span class="weekly-email-state ' + escapeHTML(emailStatus) + '"><i data-lucide="mail"></i>' + (emailLabels[emailStatus] || '未发送') + '</span><i class="weekly-history-toggle" data-lucide="chevron-down"></i></summary><div class="weekly-history-details">' + details + '</div></details>';
    }).join('');
  }

  function renderWeeklyPage() {
    const report = liveWeeklyReport();
    const active = state.ideas.filter((idea) => idea.status === 'try');
    const focus = focusIdea();
    const latestAutomatedReport = (state.weeklyReports || []).slice().sort((a, b) => String(b.weekStart).localeCompare(String(a.weekStart)))[0];
    const completedIds = new Set(report.completedIdeas.map((idea) => idea.id));
    const newIds = new Set(report.newIdeas.map((idea) => idea.id));
    const ideaEvents = [
      ...report.completedIdeas.map((idea) => ({ idea, label: '已完成', icon: 'circle-check', timestamp: idea.completedAt || idea.updatedAt, type: 'completed' })),
      ...report.newIdeas.filter((idea) => !completedIds.has(idea.id)).map((idea) => ({ idea, label: '新想法', icon: 'sparkles', timestamp: idea.createdAt, type: 'new' })),
      ...report.updatedIdeas.filter((idea) => !completedIds.has(idea.id) && !newIds.has(idea.id)).map((idea) => ({ idea, label: '有更新', icon: 'pencil-line', timestamp: idea.updatedAt, type: 'updated' }))
    ].sort((a, b) => new Date(b.timestamp) - new Date(a.timestamp));
    const eventRows = ideaEvents.slice(0, 10).map((event) => '<button class="weekly-event-row ' + event.type + '" data-action="open-idea" data-id="' + escapeHTML(event.idea.id) + '" type="button"><span><i data-lucide="' + event.icon + '"></i></span><div><strong>' + escapeHTML(event.idea.title) + '</strong><small>' + event.label + ' · ' + weeklyTimestamp(event.timestamp) + '</small></div><i data-lucide="arrow-right"></i></button>').join('');
    const completedNodeRows = report.completedNodes.slice(0, 10).map((entry) => '<button class="weekly-node-row" data-action="open-idea" data-id="' + escapeHTML(entry.idea.id) + '" type="button"><span class="node-code">' + escapeHTML(entry.node.code) + '</span><div><strong>' + escapeHTML(entry.node.title) + '</strong><small>' + escapeHTML(entry.idea.title) + ' · ' + weeklyTimestamp(entry.timestamp) + '</small></div></button>').join('');
    return pageHeader('WEEKLY REVIEW · ' + weekRange(), '本周复盘', '自动汇总这一周的完成、推进和项目节奏，再决定下周最重要的一件事。', '') +
      weeklyAutomationMarkup() +
      '<section class="weekly-metrics" aria-label="本周实时统计"><div><span>本周更新</span><strong>' + report.updatedIdeas.length + '</strong><small>' + report.newIdeas.length + ' 个新想法</small></div><div><span>完成想法</span><strong>' + report.completedIdeas.length + '</strong><small>本周形成结果</small></div><div><span>活跃项目</span><strong>' + report.activeProjects.length + '</strong><small>' + report.inProgressNodes + ' 个节点进行中</small></div><div><span>完成节点</span><strong>' + report.completedNodes.length + '</strong><small>' + report.touchedProjects + ' 个项目有更新</small></div></section>' +
      weeklyAiInsightsMarkup(latestAutomatedReport, false) +
      '<section class="weekly-evidence-grid"><div><div class="section-heading"><div><h2>本周发生了什么</h2><p>根据创建、完成和更新时间自动整理。</p></div><span class="title-count">' + ideaEvents.length + '</span></div><div class="weekly-event-list">' + (eventRows || '<p class="muted-copy">本周还没有新增、更新或完成的想法。</p>') + '</div></div><div><div class="section-heading"><div><h2>完成的项目节点</h2><p>按最近完成时间排列。</p></div><span class="title-count">' + report.completedNodes.length + '</span></div><div class="weekly-node-list">' + (completedNodeRows || '<p class="muted-copy">本周还没有完成节点。</p>') + '</div></div></section>' +
      '<section class="weekly-projects"><div class="section-heading"><div><h2>进行中的项目</h2><p>集中查看当前阶段、进度、持续时间和最近更新时间。</p></div><span class="title-count">' + report.activeProjects.length + '</span></div><div class="weekly-project-list">' + (weeklyProjectRows(report.activeProjects) || '<p class="muted-copy">现在没有进行中的项目。</p>') + '</div></section>' +
      '<section class="weekly-history"><div class="section-heading"><div><h2>自动周报记录</h2><p>NAS 生成后会长期保留，邮件状态也会同步记录。</p></div><span class="title-count">' + (state.weeklyReports || []).length + '</span></div><div class="weekly-history-list">' + weeklyHistoryMarkup() + '</div></section>' +
      '<section class="review-layout"><form class="review-form" id="weeklyReviewForm"><div class="section-heading"><div><h2>补充你的判断</h2><p>自动统计负责事实，你只记录判断和下一步。</p></div></div>' +
      '<label class="field-label" for="reviewWins">这周真正推进了什么</label><textarea class="text-input" id="reviewWins" name="wins" rows="4" placeholder="完成、发布、验证或放弃了什么">' + escapeHTML(state.review.wins || '') + '</textarea>' +
      '<label class="field-label" for="reviewLearnings">得到的事实</label><textarea class="text-input" id="reviewLearnings" name="learnings" rows="4" placeholder="哪些假设被证明或推翻">' + escapeHTML(state.review.learnings || '') + '</textarea>' +
      '<label class="field-label" for="reviewNext">下周唯一重点</label><textarea class="text-input" id="reviewNext" name="next" rows="3" placeholder="只写一件最重要的事">' + escapeHTML(state.review.next || '') + '</textarea>' +
      '<button class="button primary-button" type="submit"><i data-lucide="save"></i>保存本周判断</button></form>' +
      '<div class="review-side"><div class="section-heading"><div><h2>下周只带走一个</h2><p>当前专注会显示在所有页面顶部。</p></div></div><div class="focus-options">' + (active.length ? active.map((idea) => '<button class="focus-option ' + (focus && focus.id === idea.id ? 'is-selected' : '') + '" data-action="focus" data-id="' + escapeHTML(idea.id) + '" type="button"><span><i data-lucide="' + (focus && focus.id === idea.id ? 'circle-dot' : 'circle') + '"></i></span><div><strong>' + escapeHTML(idea.title) + '</strong><small>' + escapeHTML(idea.nextAction || '还没有下一步动作') + '</small></div></button>').join('') : '<p class="muted-copy">还没有准备尝试的想法。</p>') + '</div>' +
      '<div class="week-evidence"><h3>本周完成</h3>' + (report.completedIdeas.length ? report.completedIdeas.map((idea) => '<button data-action="open-idea" data-id="' + escapeHTML(idea.id) + '" type="button"><i data-lucide="check"></i><span>' + escapeHTML(idea.title) + '</span></button>').join('') : '<p class="muted-copy">本周还没有完成记录。</p>') + '</div></div></section>';
  }

  function renderDetailPage(idea) {
    const isFocused = state.focusId === idea.id && idea.status === 'try';
    const docs = normalizeProjectDocs(idea.projectDocs);
    const documentedSections = ['architecture', 'structure', 'api', 'database', 'services', 'deployment', 'reuse']
      .filter((field) => docs[field].trim() || (field === 'architecture' && docs.architectureDiagram)).length;
    return '<a class="back-link" href="#/' + idea.status + '"><i data-lucide="arrow-left"></i>返回' + STATUS_LABELS[idea.status] + '</a>' +
      '<section class="detail-page-head"><div><div class="detail-page-meta">' + statusPill(idea) + '<span>更新于 ' + formatRelative(idea.updatedAt) + '</span></div><h1>' + escapeHTML(idea.title) + '</h1><p>在一个页面里完成判断、计划和实验记录。</p></div><div class="detail-page-actions"><button class="button ghost-button project-docs-entry" data-action="project-docs" data-id="' + escapeHTML(idea.id) + '" type="button"><i data-lucide="book-open-text"></i>项目文档<span>' + documentedSections + '/7</span></button><a class="button ghost-button governance-entry" href="/governance.html?ideaId=' + encodeURIComponent(idea.id) + '"><i data-lucide="shield-check"></i>项目治理</a><button class="icon-button danger-icon" data-action="delete" data-id="' + idea.id + '" type="button" aria-label="删除这个想法"><i data-lucide="trash-2"></i></button></div></section>' +
      projectCockpitMarkup(idea) +
      '<form id="detailForm" data-id="' + idea.id + '"><div class="editor-layout"><div class="editor-main">' +
      '<section class="editor-section"><div class="editor-section-head"><span>01</span><div><h2>想法本身</h2><p>先说清楚问题和最小版本。</p></div></div><div class="field-group"><label class="field-label" for="detailTitle">想法标题 <span>*</span></label><input class="text-input input-large" id="detailTitle" name="title" value="' + escapeHTML(idea.title) + '" maxlength="80" required /></div><div class="field-group"><label class="field-label" for="detailProblem">它在解决什么问题</label><textarea class="text-input" id="detailProblem" name="problem" rows="4">' + escapeHTML(idea.problem) + '</textarea></div><div class="form-row"><div><label class="field-label" for="detailAudience">可能会需要的人</label><textarea class="text-input" id="detailAudience" name="audience" rows="3">' + escapeHTML(idea.audience) + '</textarea></div><div><label class="field-label" for="detailMvp">我能做出的最小版本</label><textarea class="text-input" id="detailMvp" name="mvp" rows="3">' + escapeHTML(idea.mvp) + '</textarea></div></div></section>' + projectMaterialsMarkup(idea) +
      '</div>' +
      '<aside class="editor-rail"><section class="rail-section"><div class="editor-section-head"><span>03</span><div><h2>投入判断</h2><p>用同一把尺子比较想法。</p></div></div><div class="score-grid"><div class="score-field"><label for="interestRange">兴趣 <output id="interestOutput">' + idea.interest + '</output>/5</label><input id="interestRange" name="interest" type="range" min="1" max="5" value="' + idea.interest + '" /></div><div class="score-field"><label for="valueRange">价值 <output id="valueOutput">' + idea.value + '</output>/5</label><input id="valueRange" name="value" type="range" min="1" max="5" value="' + idea.value + '" /></div><div class="score-field"><label for="easeRange">易验证 <output id="easeOutput">' + idea.ease + '</output>/5</label><input id="easeRange" name="ease" type="range" min="1" max="5" value="' + idea.ease + '" /></div></div><div class="score-total"><span>验证优先级</span><strong id="detailScore">' + scoreOf(idea) + '<small>/10</small></strong></div></section>' +
      '<section class="rail-section experiment-box"><div class="editor-section-head"><span>04</span><div><h2>48 小时实验</h2><p>先证明它值得继续。</p></div></div><div class="field-group"><label class="field-label" for="experimentGoal">我要验证什么</label><textarea class="text-input" id="experimentGoal" name="experimentGoal" rows="3">' + escapeHTML(idea.experimentGoal) + '</textarea></div><div class="field-group"><label class="field-label" for="experimentResult">结果记录</label><textarea class="text-input" id="experimentResult" name="experimentResult" rows="3">' + escapeHTML(idea.experimentResult) + '</textarea></div><label class="field-label" for="experimentStatus">实验状态</label><select class="text-input" id="experimentStatus" name="experimentStatus"><option value="not_started"' + (idea.experimentStatus === 'not_started' ? ' selected' : '') + '>还没开始</option><option value="in_progress"' + (idea.experimentStatus === 'in_progress' ? ' selected' : '') + '>进行中</option><option value="completed"' + (idea.experimentStatus === 'completed' ? ' selected' : '') + '>已完成</option></select></section>' +
      '<section class="rail-section"><div class="form-row"><div><label class="field-label" for="detailStatus">所在页面</label><select class="text-input" id="detailStatus" name="status"><option value="inbox"' + (idea.status === 'inbox' ? ' selected' : '') + '>收件箱</option><option value="try"' + (idea.status === 'try' ? ' selected' : '') + '>准备尝试</option><option value="later"' + (idea.status === 'later' ? ' selected' : '') + '>以后再说</option><option value="done"' + (idea.status === 'done' ? ' selected' : '') + '>已完成</option></select></div><div><label class="field-label" for="detailTags">标签</label><input class="text-input" id="detailTags" name="tags" value="' + escapeHTML(idea.tags.join(', ')) + '" /></div></div><div class="editor-actions"><button class="button primary-button" type="submit"><i data-lucide="save"></i>保存修改</button>' + (idea.status === 'try' ? '<button class="button ghost-button" data-action="focus" data-id="' + idea.id + '" type="button"><i data-lucide="target"></i>' + (isFocused ? '取消专注' : '设为专注') + '</button>' : '') + (idea.status === 'done' ? '<button class="button ghost-button" data-action="move" data-status="try" data-id="' + idea.id + '" type="button">重新打开</button>' : '<button class="button ghost-button" data-action="done" data-id="' + idea.id + '" type="button"><i data-lucide="check"></i>标记完成</button>') + '</div></section></aside></div>' + executionWorkspaceMarkup(idea) + '</form>';
  }

  function renderNavigation() {
    const route = state.route;
    const detailIdea = route.page === 'idea' ? ideaById(route.id) : null;
    const active = detailIdea ? detailIdea.status : route.page;
    const title = detailIdea ? STATUS_LABELS[detailIdea.status] + ' / 想法详情' : {
      all: '全部想法', inbox: '收件箱', try: '准备尝试', later: '以后再说', done: '已完成', dashboard: '研发驾驶舱', weekly: '本周复盘'
    }[route.page];
    $$('.nav-item[data-view]').forEach((item) => item.classList.toggle('is-active', item.dataset.view === active));
    $$('[data-count]').forEach((count) => {
      if (count.dataset.count === 'all') count.textContent = state.ideas.length;
      else if (count.dataset.count === 'projects') count.textContent = projectIdeas().length;
      else count.textContent = statusCount(count.dataset.count);
    });
    $('#breadcrumbTitle').textContent = title || '全部想法';
    document.title = (title || '全部想法') + ' · Ideas 2.0';
  }

  function renderIcons() {
    if (window.lucide && typeof window.lucide.createIcons === 'function') window.lucide.createIcons();
  }

  const DETAIL_DRAFT_FIELDS = ['title', 'problem', 'audience', 'mvp', 'nextAction', 'finishLine', 'currentNodeId', 'status', 'tags', 'interest', 'value', 'ease', 'experimentStatus', 'experimentGoal', 'experimentResult'];

  function captureDetailDraft() {
    const form = $('#detailForm');
    if (!form) return null;
    const values = {};
    DETAIL_DRAFT_FIELDS.forEach((name) => {
      const control = form.elements.namedItem(name);
      if (control && 'value' in control) values[name] = control.value;
    });
    return { ideaId: form.dataset.id, values };
  }

  function restoreDetailDraft(draft, overrides) {
    const form = $('#detailForm');
    if (!draft || !form || form.dataset.id !== draft.ideaId) return;
    const values = { ...draft.values, ...(overrides || {}) };
    Object.entries(values).forEach(([name, value]) => {
      const control = form.elements.namedItem(name);
      if (control && 'value' in control) control.value = value;
    });
    ['interest', 'value', 'ease'].forEach((name) => {
      const output = $('#' + name + 'Output');
      if (output && values[name] !== undefined) output.value = values[name];
    });
    const score = $('#detailScore');
    if (score) {
      const preview = scoreOf({ interest: values.interest, value: values.value, ease: values.ease });
      score.innerHTML = preview + '<small>/10</small>';
    }
  }

  function renderApp(options) {
    const settings = options || {};
    const draft = settings.preserveDetailDraft === false ? null : captureDetailDraft();
    const container = $('#pageContent');
    const route = state.route;
    let markup = '';
    if (route.page === 'idea') {
      const idea = ideaById(route.id);
      if (!idea) {
        navigate('all');
        return;
      }
      markup = renderDetailPage(idea);
    } else if (route.page === 'inbox') markup = renderInboxPage();
    else if (route.page === 'try') markup = renderTryPage();
    else if (route.page === 'later') markup = renderLaterPage();
    else if (route.page === 'done') markup = renderDonePage();
    else if (route.page === 'dashboard') markup = renderDashboardPage();
    else if (route.page === 'weekly') markup = renderWeeklyPage();
    else markup = renderAllPage();
    container.innerHTML = markup;
    renderNavigation();
    renderIcons();
    restoreDetailDraft(draft, settings.draftOverrides);
  }

  let modalReturnFocus = null;
  const mobileSidebarQuery = window.matchMedia('(max-width: 1010px)');

  function focusableElements(container) {
    return $$('a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])', container)
      .filter((element) => !element.hidden && element.getClientRects().length > 0);
  }

  function trapModalFocus(event, modal) {
    if (event.key !== 'Tab') return false;
    const focusable = focusableElements(modal);
    if (!focusable.length) return false;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
      return true;
    }
    if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
      return true;
    }
    return false;
  }

  function syncMobileSidebar(open, restoreFocus) {
    const sidebar = $('#sidebar');
    const main = $('.main-area');
    const mobile = mobileSidebarQuery.matches;
    const shouldOpen = mobile && Boolean(open);
    sidebar.classList.toggle('is-open', shouldOpen);
    sidebar.inert = mobile && !shouldOpen;
    main.inert = shouldOpen;
    $('#openSidebar').setAttribute('aria-expanded', String(shouldOpen));
    if (shouldOpen) $('#closeSidebar').focus();
    else if (restoreFocus) $('#openSidebar').focus();
  }

  function openModal(modal, initialFocus) {
    modalReturnFocus = document.activeElement;
    modal.hidden = false;
    $('.app-shell').inert = true;
    window.setTimeout(() => initialFocus?.focus(), 0);
  }

  function closeModal(modal, restoreFocus) {
    modal.hidden = true;
    $('.app-shell').inert = false;
    syncMobileSidebar($('#sidebar').classList.contains('is-open'), false);
    if (restoreFocus && modalReturnFocus instanceof HTMLElement) modalReturnFocus.focus();
    modalReturnFocus = null;
  }

  function openCapture() {
    openModal($('#captureModal'), $('#captureTitleInput'));
  }

  function closeCapture() {
    closeModal($('#captureModal'), true);
    $('#captureForm').reset();
  }

  function openShortcuts() {
    openModal($('#shortcutsModal'), $('#closeShortcuts'));
  }

  function closeShortcuts() {
    closeModal($('#shortcutsModal'), true);
  }

  let projectDocsIdeaId = null;
  let projectDocsArchitectureDiagram = null;
  let projectDocsOriginalArchitectureDiagram = null;
  let projectDocsPendingDiagramUrls = [];
  let projectDocsUploadToken = 0;
  let projectDocsSaving = false;
  let projectDocsUploading = false;

  function architectureDiagramMarkup(diagram) {
    const hasDiagram = Boolean(diagram?.url);
    $('#projectDocArchitecturePreview').innerHTML = hasDiagram
      ? '<a href="' + escapeHTML(diagram.url) + '" target="_blank" rel="noopener"><img src="' + escapeHTML(diagram.url) + '" alt="' + escapeHTML(diagram.name || '系统架构图') + '" loading="lazy" decoding="async" /></a>'
      : '<div class="project-doc-diagram-empty"><i data-lucide="image"></i><span>还没有上传系统架构图</span></div>';
    $('#removeProjectDocArchitecture').hidden = !hasDiagram;
    $('#projectDocArchitectureImageStatus').textContent = hasDiagram ? diagram.name : '支持 PNG、JPG、GIF、WebP，单张不超过 12 MB';
    renderIcons();
  }

  function projectDocLinkRows(links) {
    const container = $('#projectDocLinks');
    container.innerHTML = links.length ? links.map((link, index) =>
      '<div class="project-doc-link-row" data-link-id="' + escapeHTML(link.id) + '"><input class="text-input" data-link-field="title" value="' + escapeHTML(link.title) + '" maxlength="160" aria-label="链接名称 ' + (index + 1) + '" placeholder="文档名称" /><input class="text-input" data-link-field="url" value="' + escapeHTML(link.url) + '" maxlength="2000" type="url" aria-label="链接地址 ' + (index + 1) + '" placeholder="https://" /><button class="icon-button danger-icon" data-remove-doc-link type="button" aria-label="删除链接" data-tooltip="删除链接"><i data-lucide="trash-2"></i></button></div>'
    ).join('') : '<p class="project-doc-link-empty">还没有相关链接。</p>';
    renderIcons();
  }

  function openProjectDocs(ideaId) {
    const idea = ideaById(ideaId);
    if (!idea) return;
    projectDocsIdeaId = idea.id;
    const docs = normalizeProjectDocs(idea.projectDocs);
    projectDocsArchitectureDiagram = docs.architectureDiagram;
    projectDocsOriginalArchitectureDiagram = docs.architectureDiagram;
    projectDocsPendingDiagramUrls = [];
    projectDocsUploadToken += 1;
    projectDocsUploading = false;
    $('#projectDocsName').textContent = idea.title;
    $$('[data-project-doc]').forEach((field) => { field.value = docs[field.dataset.projectDoc]; });
    architectureDiagramMarkup(projectDocsArchitectureDiagram);
    projectDocLinkRows(docs.links);
    $('#projectDocsUpdated').textContent = docs.updatedAt ? '上次更新 ' + formatRelative(docs.updatedAt) : '尚未记录项目文档';
    openModal($('#projectDocsModal'), $('#projectDocArchitecture'));
  }

  function closeProjectDocs() {
    if (projectDocsSaving) return;
    projectDocsUploadToken += 1;
    projectDocsPendingDiagramUrls.forEach((url) => deleteUploadedFile(url));
    projectDocsPendingDiagramUrls = [];
    projectDocsUploading = false;
    closeModal($('#projectDocsModal'), true);
    projectDocsIdeaId = null;
    projectDocsArchitectureDiagram = null;
    projectDocsOriginalArchitectureDiagram = null;
  }

  function readProjectDocsForm() {
    const links = $$('.project-doc-link-row', $('#projectDocLinks')).map((row) => ({
      id: row.dataset.linkId,
      title: row.querySelector('[data-link-field="title"]').value.trim(),
      url: safeProjectDocUrl(row.querySelector('[data-link-field="url"]').value)
    })).filter((link) => link.title || link.url);
    return normalizeProjectDocs({
      ...Object.fromEntries($$('[data-project-doc]').map((field) => [field.dataset.projectDoc, field.value])),
      architectureDiagram: projectDocsArchitectureDiagram,
      links,
      updatedAt: new Date().toISOString()
    });
  }

  async function saveProjectDocs(event) {
    event.preventDefault();
    if (projectDocsUploading) {
      showToast('请等待架构图上传完成');
      return;
    }
    const idea = ideaById(projectDocsIdeaId);
    if (!idea) return closeProjectDocs();
    const rows = $$('.project-doc-link-row', $('#projectDocLinks'));
    const invalidUrl = rows.find((row) => {
      const value = row.querySelector('[data-link-field="url"]').value.trim();
      return value && !safeProjectDocUrl(value);
    });
    if (invalidUrl) {
      invalidUrl.querySelector('[data-link-field="url"]').setCustomValidity('请输入有效的 HTTP 或 HTTPS 链接');
      invalidUrl.querySelector('[data-link-field="url"]').reportValidity();
      return;
    }
    const emptyTitle = rows.find((row) => row.querySelector('[data-link-field="url"]').value.trim() && !row.querySelector('[data-link-field="title"]').value.trim());
    if (emptyTitle) {
      const title = emptyTitle.querySelector('[data-link-field="title"]');
      title.setCustomValidity('请填写链接名称');
      title.reportValidity();
      return;
    }
    rows.forEach((row) => row.querySelectorAll('input').forEach((field) => field.setCustomValidity('')));
    const savedIdeaId = idea.id;
    const savedDiagram = projectDocsArchitectureDiagram;
    const originalDiagram = projectDocsOriginalArchitectureDiagram;
    const pendingDiagramUrls = projectDocsPendingDiagramUrls.slice();
    const previousProjectDocs = idea.projectDocs;
    const previousUpdatedAt = idea.updatedAt;
    idea.projectDocs = readProjectDocsForm();
    idea.updatedAt = new Date().toISOString();
    projectDocsSaving = true;
    const form = $('#projectDocsForm');
    form.setAttribute('aria-busy', 'true');
    form.querySelectorAll('input, textarea, select, button').forEach((control) => { control.disabled = true; });
    let persisted = false;
    try {
      persisted = await saveData('已保存项目文档');
    } catch (error) {
      idea.projectDocs = previousProjectDocs;
      idea.updatedAt = previousUpdatedAt;
      try { localStorage.setItem(STORAGE_KEY, JSON.stringify(dataPayload(state))); } catch (storageError) {}
      showToast('项目文档保存失败，请重试');
      return;
    } finally {
      projectDocsSaving = false;
      form.removeAttribute('aria-busy');
      form.querySelectorAll('input, textarea, select, button').forEach((control) => { control.disabled = false; });
    }
    if (!persisted) {
      idea.projectDocs = previousProjectDocs;
      idea.updatedAt = previousUpdatedAt;
      localStorage.setItem(STORAGE_KEY, JSON.stringify(dataPayload(state)));
      return;
    }
    if (persisted) {
      if (originalDiagram?.url && originalDiagram.url !== savedDiagram?.url) {
        deleteUploadedFile(originalDiagram.url);
      }
      pendingDiagramUrls
        .filter((url) => url !== savedDiagram?.url)
        .forEach((url) => deleteUploadedFile(url));
    }
    if (projectDocsIdeaId !== savedIdeaId || $('#projectDocsModal').hidden) return;
    projectDocsPendingDiagramUrls = [];
    closeModal($('#projectDocsModal'), false);
    projectDocsIdeaId = null;
    renderApp();
    $$('[data-action="project-docs"]', $('#pageContent')).find((button) => button.dataset.id === savedIdeaId)?.focus();
    showToast('项目文档已保存');
  }

  async function uploadProjectDocArchitectureDiagram(input) {
    const file = input.files?.[0];
    if (!file) return;
    if (!['image/png', 'image/jpeg', 'image/gif', 'image/webp'].includes(file.type)) {
      showToast('请选择 PNG、JPG、GIF 或 WebP 图片');
      input.value = '';
      return;
    }
    if (file.size <= 0 || file.size > 12 * 1024 * 1024) {
      showToast('单张架构图不能超过 12 MB');
      input.value = '';
      return;
    }
    const ideaId = projectDocsIdeaId;
    const uploadToken = ++projectDocsUploadToken;
    projectDocsUploading = true;
    $('#projectDocsForm').querySelector('button[type="submit"]').disabled = true;
    $('#projectDocArchitectureImageStatus').textContent = '正在上传架构图...';
    try {
      const uploaded = await uploadFileToNas(file);
      if (projectDocsIdeaId !== ideaId || projectDocsUploadToken !== uploadToken || $('#projectDocsModal').hidden) {
        deleteUploadedFile(uploaded.url);
        return;
      }
      const diagram = { id: 'architecture-diagram-' + uid(), ...uploaded };
      projectDocsArchitectureDiagram = diagram;
      projectDocsPendingDiagramUrls.push(diagram.url);
      architectureDiagramMarkup(diagram);
      showToast('系统架构图已上传');
    } catch (error) {
      if (projectDocsIdeaId !== ideaId || projectDocsUploadToken !== uploadToken || $('#projectDocsModal').hidden) return;
      architectureDiagramMarkup(projectDocsArchitectureDiagram);
      showToast('系统架构图上传失败');
    } finally {
      input.value = '';
      if (projectDocsIdeaId === ideaId && projectDocsUploadToken === uploadToken && !$('#projectDocsModal').hidden) {
        projectDocsUploading = false;
        $('#projectDocsForm').querySelector('button[type="submit"]').disabled = false;
      }
    }
  }

  function removeProjectDocArchitectureDiagram() {
    if (!projectDocsArchitectureDiagram) return;
    projectDocsArchitectureDiagram = null;
    architectureDiagramMarkup(null);
  }

  let pendingUndo = null;

  function settleUndo(shouldUndo) {
    if (!pendingUndo) return;
    const pending = pendingUndo;
    pendingUndo = null;
    window.clearTimeout(pending.timer);
    if (shouldUndo) pending.undo();
    else pending.commit?.();
    const toast = $('#toast');
    toast.classList.remove('is-visible', 'has-action');
    toast.replaceChildren();
  }

  function showToast(message) {
    settleUndo(false);
    const toast = $('#toast');
    toast.replaceChildren(document.createTextNode(message));
    toast.classList.add('is-visible');
    window.clearTimeout(showToast.timer);
    showToast.timer = window.setTimeout(() => toast.classList.remove('is-visible'), 2200);
  }

  function showUndoSnackbar(message, undo, commit) {
    settleUndo(false);
    window.clearTimeout(showToast.timer);
    const toast = $('#toast');
    const label = document.createElement('span');
    label.textContent = message;
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = '撤销';
    button.setAttribute('aria-label', '撤销' + message);
    toast.replaceChildren(label, button);
    toast.classList.add('is-visible', 'has-action');
    pendingUndo = { undo, commit };
    button.addEventListener('click', () => settleUndo(true), { once: true });
    pendingUndo.timer = window.setTimeout(() => settleUndo(false), 6000);
  }

  function createIdea(form, quick) {
    const formData = new FormData(form);
    const now = new Date().toISOString();
    const status = quick ? 'inbox' : String(formData.get('status') || 'inbox');
    const idea = {
      id: uid(),
      title: String(formData.get('title') || '').trim(),
      problem: quick ? '' : String(formData.get('problem') || '').trim(),
      audience: '',
      mvp: '',
      nextAction: '',
      finishLine: '',
      status,
      completedAt: status === 'done' ? now : null,
      tags: quick ? [] : String(formData.get('tags') || '').split(',').map((tag) => tag.trim()).filter(Boolean).slice(0, 8),
      interest: 3,
      value: 3,
      ease: 3,
      experimentStatus: 'not_started',
      experimentGoal: '',
      experimentResult: '',
      files: [],
      nodes: [],
      createdAt: now,
      updatedAt: now
    };
    state.ideas.unshift(idea);
    saveData('已保存新想法');
    if (quick) {
      form.reset();
      renderApp();
      showToast('已经放进收件箱');
    } else {
      closeCapture();
      navigate('idea/' + encodeURIComponent(idea.id));
      showToast('想法已放进工作区');
    }
  }

  function updateIdea(form) {
    const idea = ideaById(form.dataset.id);
    if (!idea) return;
    const formData = new FormData(form);
    const oldStatus = idea.status;
    const previousUpdatedAt = idea.updatedAt;
    idea.title = String(formData.get('title') || '').trim();
    idea.problem = String(formData.get('problem') || '').trim();
    idea.audience = String(formData.get('audience') || '').trim();
    idea.mvp = String(formData.get('mvp') || '').trim();
    idea.nextAction = String(formData.get('nextAction') || '').trim();
    idea.finishLine = String(formData.get('finishLine') || '').trim();
    const currentNodeId = String(formData.get('currentNodeId') || '');
    idea.currentNodeId = findProjectNode(idea, currentNodeId) ? currentNodeId : null;
    idea.status = String(formData.get('status') || 'inbox');
    idea.tags = String(formData.get('tags') || '').split(',').map((tag) => tag.trim()).filter(Boolean).slice(0, 8);
    idea.interest = Number(formData.get('interest')) || 1;
    idea.value = Number(formData.get('value')) || 1;
    idea.ease = Number(formData.get('ease')) || 1;
    idea.experimentStatus = String(formData.get('experimentStatus') || 'not_started');
    idea.experimentGoal = String(formData.get('experimentGoal') || '').trim();
    idea.experimentResult = String(formData.get('experimentResult') || '').trim();
    const attentionInput = form.querySelector('[data-ai-attention]');
    const guidance = idea.aiGuidance || { attention: [], skills: [] };
    guidance.attention = String(attentionInput?.value || '').split(/\r?\n/).map((item) => item.trim()).filter(Boolean).slice(0, 20);
    guidance.skills = (guidance.skills || []).map((skill) => {
      const row = $$('.ai-skill-row', form).find((item) => item.dataset.skillId === skill.id);
      if (!row) return skill;
      const read = (field) => row.querySelector('[data-skill-field="' + field + '"]');
      const list = (field) => String(read(field)?.value || '').split(',').map((item) => item.trim()).filter(Boolean).slice(0, 20);
      return {
        ...skill,
        name: String(read('name')?.value || '').trim() || '未命名 Skill',
        description: String(read('description')?.value || '').trim(),
        instructions: String(read('instructions')?.value || '').trim(),
        whenToUse: String(read('whenToUse')?.value || '').trim(),
        capabilities: list('capabilities'),
        toolPermissions: list('toolPermissions'),
        enabled: Boolean(read('enabled')?.checked),
        version: Number(skill.version) || 1
      };
    });
    idea.aiGuidance = guidance;
    idea.updatedAt = new Date().toISOString();
    idea.completedAt = idea.status === 'done'
      ? (oldStatus === 'done' ? idea.completedAt || previousUpdatedAt || idea.updatedAt : idea.updatedAt)
      : null;
    if (oldStatus !== 'try' && idea.status === 'try') state.focusId = idea.id;
    if (state.focusId === idea.id && idea.status !== 'try') state.focusId = state.ideas.find((item) => item.status === 'try' && item.id !== idea.id)?.id || null;
    saveData('已保存修改');
    renderApp();
    showToast('这个想法已经更新');
  }

  function addAiSkill(ideaId) {
    const idea = ideaById(ideaId);
    if (!idea) return;
    if (!idea.aiGuidance) idea.aiGuidance = { attention: [], skills: [] };
    idea.aiGuidance.skills.push({
      id: 'skill-' + uid(),
      name: '新 Skill',
      description: '',
      instructions: '',
      whenToUse: '',
      capabilities: ['development'],
      toolPermissions: ['read'],
      enabled: true,
      version: 1
    });
    renderApp();
    window.setTimeout(() => $('.ai-skill-row:last-child input[data-skill-field="name"]')?.focus(), 0);
  }

  function removeAiSkill(ideaId, skillId) {
    const idea = ideaById(ideaId);
    if (!idea?.aiGuidance) return;
    idea.aiGuidance.skills = idea.aiGuidance.skills.filter((skill) => skill.id !== skillId);
    saveData('已删除项目 Skill');
    renderApp();
  }

  function addProjectNode(ideaId, parentNodeId) {
    const idea = ideaById(ideaId);
    if (!idea) return;
    const number = nextProjectNodeNumber(idea);
    const node = createProjectNode('P-' + String(number).padStart(3, '0'), '新节点');
    if (parentNodeId) {
      const parentNode = findProjectNode(idea, parentNodeId);
      if (!parentNode) return;
      if (!Array.isArray(parentNode.children)) parentNode.children = [];
      parentNode.children.push(node);
      projectUi.expandedNodes.add(parentNode.id);
    } else {
      projectNodesOf(idea).push(node);
    }
    projectUi.expandedNodes.add(node.id);
    idea.updatedAt = new Date().toISOString();
    saveData('已添加项目节点');
    renderApp();
    window.setTimeout(() => $('[data-node-id="' + node.id + '"] .node-title-input')?.focus(), 0);
  }

  function setCurrentProjectNode(ideaId, nodeId) {
    const idea = ideaById(ideaId);
    const node = idea ? findProjectNode(idea, nodeId) : null;
    if (!idea || !node) return;
    const willClear = idea.currentNodeId === node.id;
    idea.currentNodeId = willClear ? null : node.id;
    if (willClear && (idea.nextAction || '').startsWith('执行 ' + node.code + '：')) idea.nextAction = '';
    if (!willClear) idea.nextAction = autoNodeAction(node);
    idea.updatedAt = new Date().toISOString();
    saveData(willClear ? '已取消当前执行节点' : '已设置当前执行节点');
    renderApp({ draftOverrides: { currentNodeId: idea.currentNodeId || '', nextAction: idea.nextAction } });
    showToast(willClear ? '已取消当前执行节点' : node.code + ' 已设为下一步');
  }

  function deleteProjectNode(ideaId, nodeId) {
    const idea = ideaById(ideaId);
    const node = idea ? findProjectNode(idea, nodeId) : null;
    if (!idea || !node) return;
    const snapshot = JSON.parse(JSON.stringify(idea));
    const attachmentUrls = [];
    const removed = removeProjectNode(projectNodesOf(idea), nodeId);
    if (!removed) return;
    let removedCurrentNode = false;
    const removedCodes = new Set();
    walkProjectNodes([removed], (item) => {
      if (idea.currentNodeId === item.id) removedCurrentNode = true;
      removedCodes.add(item.code);
      (item.attachments || []).forEach((attachment) => attachmentUrls.push(attachment.url));
      projectUi.expandedNodes.delete(item.id);
    });
    if (removedCurrentNode) idea.currentNodeId = null;
    renumberProjectNodes(idea, removedCodes);
    idea.updatedAt = new Date().toISOString();
    saveData('已删除项目节点');
    renderApp({ draftOverrides: { currentNodeId: idea.currentNodeId || '', nextAction: idea.nextAction } });
    showUndoSnackbar(
      '项目节点已删除',
      () => {
        const index = state.ideas.findIndex((item) => item.id === ideaId);
        if (index >= 0) state.ideas[index] = snapshot;
        saveData('已撤销项目节点删除');
        renderApp();
      },
      () => attachmentUrls.forEach(deleteUploadedFile)
    );
  }

  function parseBulkProjectNodes(idea, input) {
    let nextNumber = nextProjectNodeNumber(idea);
    const roots = [];
    const stack = [];
    input.split(/\r?\n/).forEach((line) => {
      if (!line.trim()) return;
      const leading = line.match(/^[\t ]*/)?.[0] || '';
      const tabDepth = (leading.match(/\t/g) || []).length;
      const spaceDepth = Math.floor(leading.replace(/\t/g, '').length / 2);
      const requestedDepth = tabDepth + spaceDepth;
      const depth = Math.min(requestedDepth, stack.length);
      const title = line.trim().replace(/^[-*]\s+/, '').replace(/^\d+[.)]\s+/, '').trim();
      if (!title) return;
      const node = createProjectNode('P-' + String(nextNumber).padStart(3, '0'), title);
      nextNumber += 1;
      if (depth === 0) roots.push(node);
      else stack[depth - 1].children.push(node);
      stack[depth] = node;
      stack.length = depth + 1;
    });
    idea.nodeSequence = nextNumber;
    return roots;
  }

  function importBulkProjectNodes(ideaId) {
    const idea = ideaById(ideaId);
    const input = $('#bulkNodeInput');
    if (!idea || !input || !input.value.trim()) return;
    const nodes = parseBulkProjectNodes(idea, input.value);
    if (!nodes.length) {
      showToast('没有识别到可导入的节点');
      return;
    }
    projectNodesOf(idea).push(...nodes);
    nodes.forEach((node) => projectUi.expandedNodes.add(node.id));
    projectUi.bulkIdeaId = null;
    idea.updatedAt = new Date().toISOString();
    saveData('已批量导入项目节点');
    renderApp();
    showToast('已导入 ' + nodes.reduce((count, node) => {
      let total = 0;
      walkProjectNodes([node], () => { total += 1; });
      return count + total;
    }, 0) + ' 个节点');
  }

  function updateProjectNodeField(input) {
    const idea = ideaById(input.dataset.id);
    const node = idea ? findProjectNode(idea, input.dataset.nodeId) : null;
    if (!idea || !node) return;
    const field = input.dataset.nodeField;
    if (field === 'status' && !NODE_STATUS_LABELS[input.value]) return;
    const previousStatus = node.status;
    const previousUpdatedAt = node.updatedAt;
    node[field] = field === 'title' ? input.value.trim() || '未命名节点' : input.value.trim();
    if (field === 'status') {
      node.completedAt = node.status === 'completed'
        ? (previousStatus === 'completed' ? node.completedAt || previousUpdatedAt || new Date().toISOString() : new Date().toISOString())
        : null;
    }
    if (field === 'title' && idea.currentNodeId === node.id) {
      idea.nextAction = autoNodeAction(node);
      const nextActionInput = $('#detailNextAction');
      if (nextActionInput) nextActionInput.value = idea.nextAction;
    }
    node.updatedAt = new Date().toISOString();
    idea.updatedAt = node.updatedAt;
    saveData('已保存 ' + node.code);
    if (field === 'status') renderApp();
  }

  function projectNodeSiblings(idea, parentNodeId) {
    if (!parentNodeId) return projectNodesOf(idea);
    const parentNode = findProjectNode(idea, parentNodeId);
    if (!parentNode) return null;
    if (!Array.isArray(parentNode.children)) parentNode.children = [];
    return parentNode.children;
  }

  function moveProjectNode(ideaId, nodeId, parentNodeId, destinationIndex) {
    const idea = ideaById(ideaId);
    const siblings = idea ? projectNodeSiblings(idea, parentNodeId) : null;
    if (!idea || !siblings) return;
    const sourceIndex = siblings.findIndex((node) => node.id === nodeId);
    if (sourceIndex < 0) return;
    const [node] = siblings.splice(sourceIndex, 1);
    const nextIndex = Math.max(0, Math.min(Number(destinationIndex) || 0, siblings.length));
    siblings.splice(nextIndex, 0, node);
    if (sourceIndex === nextIndex) return;
    renumberProjectNodes(idea);
    const now = new Date().toISOString();
    node.updatedAt = now;
    idea.updatedAt = now;
    saveData('已调整节点顺序');
    renderApp();
    showToast(node.code + ' 已移动到新位置');
  }

  function resetNodeDrag() {
    nodeDrag.source?.classList.remove('is-dragging-source');
    nodeDrag.placeholder?.remove();
    nodeDrag.ghost?.remove();
    document.body.classList.remove('is-node-dragging');
    Object.assign(nodeDrag, {
      pointerId: null,
      ideaId: null,
      nodeId: null,
      parentNodeId: null,
      handle: null,
      source: null,
      container: null,
      placeholder: null,
      ghost: null,
      active: false
    });
  }

  function beginNodeDrag() {
    const source = nodeDrag.handle?.closest('.project-node');
    const row = source?.querySelector(':scope > .project-node-row');
    if (!source || !row || !source.parentElement) {
      resetNodeDrag();
      return;
    }
    const rect = row.getBoundingClientRect();
    const placeholder = document.createElement('div');
    placeholder.className = 'project-node-drop-placeholder';
    placeholder.style.height = rect.height + 'px';
    const ghost = row.cloneNode(true);
    ghost.className = 'project-node-row project-node-drag-ghost';
    ghost.style.left = rect.left + 'px';
    ghost.style.top = rect.top + 'px';
    ghost.style.width = rect.width + 'px';
    ghost.querySelectorAll('input, select, button').forEach((control) => { control.disabled = true; });
    source.before(placeholder);
    source.classList.add('is-dragging-source');
    document.body.append(ghost);
    document.body.classList.add('is-node-dragging');
    Object.assign(nodeDrag, {
      source,
      container: source.parentElement,
      placeholder,
      ghost,
      offsetY: Math.max(0, Math.min(nodeDrag.startY - rect.top, rect.height)),
      active: true
    });
  }

  function startNodeDrag(event, handle) {
    if (event.button !== 0 || nodeDrag.pointerId !== null) return;
    event.preventDefault();
    Object.assign(nodeDrag, {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      ideaId: handle.dataset.id,
      nodeId: handle.dataset.nodeId,
      parentNodeId: handle.dataset.parentNodeId || null,
      handle
    });
    beginNodeDrag();
  }

  function updateNodeDrag(event) {
    if (event.pointerId !== nodeDrag.pointerId) return;
    if (!nodeDrag.active) {
      if (Math.hypot(event.clientX - nodeDrag.startX, event.clientY - nodeDrag.startY) > 7) resetNodeDrag();
      return;
    }
    event.preventDefault();
    nodeDrag.ghost.style.top = (event.clientY - nodeDrag.offsetY) + 'px';
    if (event.clientY < 72) window.scrollBy(0, -12);
    else if (event.clientY > window.innerHeight - 72) window.scrollBy(0, 12);
    const target = document.elementFromPoint(event.clientX, event.clientY)?.closest('.project-node');
    if (!target || target === nodeDrag.source || target.parentElement !== nodeDrag.container) return;
    const row = target.querySelector(':scope > .project-node-row');
    if (!row) return;
    const rect = row.getBoundingClientRect();
    if (event.clientY < rect.top + rect.height / 2) target.before(nodeDrag.placeholder);
    else target.after(nodeDrag.placeholder);
  }

  function finishNodeDrag(event, cancelled) {
    if (event && event.pointerId !== nodeDrag.pointerId) return;
    if (!nodeDrag.active || cancelled) {
      resetNodeDrag();
      return;
    }
    const ideaId = nodeDrag.ideaId;
    const nodeId = nodeDrag.nodeId;
    const parentNodeId = nodeDrag.parentNodeId;
    let destinationIndex = 0;
    Array.from(nodeDrag.container.children).some((element) => {
      if (element === nodeDrag.placeholder) return true;
      if (element.matches('.project-node') && element !== nodeDrag.source) destinationIndex += 1;
      return false;
    });
    resetNodeDrag();
    moveProjectNode(ideaId, nodeId, parentNodeId, destinationIndex);
  }

  function fileExtension(file) {
    return String(file.name || '').split('.').pop().toLowerCase();
  }

  async function uploadFileToNas(file) {
    const response = await fetch('/api/uploads?name=' + encodeURIComponent(file.name), {
      method: 'POST',
      headers: { 'Content-Type': file.type || 'application/octet-stream' },
      body: file
    });
    if (!response.ok) throw new Error('upload failed');
    return response.json();
  }

  async function uploadProjectFiles(ideaId, fileList, input) {
    const idea = ideaById(ideaId);
    const files = Array.from(fileList || []);
    if (!idea || !files.length) return;
    const accepted = files.filter((file) => PROJECT_FILE_EXTENSIONS.has(fileExtension(file)) && file.size > 0 && file.size <= MAX_PROJECT_FILE_BYTES);
    const rejected = files.length - accepted.length;
    if (!accepted.length) {
      showToast('文件格式不支持，或单个文件超过 50 MB');
      if (input) input.value = '';
      return;
    }
    const status = $('.project-upload-status');
    let uploaded = 0;
    let failed = rejected;
    for (let index = 0; index < accepted.length; index += 1) {
      if (status) status.textContent = '正在上传 ' + (index + 1) + ' / ' + accepted.length;
      try {
        const file = await uploadFileToNas(accepted[index]);
        projectFilesOf(idea).push({ id: 'file-' + uid(), ...file });
        uploaded += 1;
      } catch (error) {
        failed += 1;
      }
    }
    if (uploaded) {
      idea.updatedAt = new Date().toISOString();
      saveData('项目资料已上传');
      renderApp();
    } else if (status) {
      status.textContent = '';
    }
    if (input) input.value = '';
    showToast(uploaded + ' 个文件已上传' + (failed ? '，' + failed + ' 个失败' : ''));
  }

  function removeProjectFile(ideaId, fileId) {
    const idea = ideaById(ideaId);
    const file = idea ? projectFilesOf(idea).find((item) => item.id === fileId) : null;
    if (!idea || !file) return;
    const index = projectFilesOf(idea).findIndex((item) => item.id === fileId);
    idea.files = projectFilesOf(idea).filter((item) => item.id !== fileId);
    idea.updatedAt = new Date().toISOString();
    saveData('已删除项目资料');
    renderApp();
    showUndoSnackbar(
      '项目资料已删除',
      () => {
        idea.files.splice(index, 0, file);
        idea.updatedAt = new Date().toISOString();
        saveData('已撤销项目资料删除');
        renderApp();
      },
      () => deleteUploadedFile(file.url)
    );
  }

  async function copyAiProjectUrl(ideaId) {
    const idea = ideaById(ideaId);
    if (!idea) return;
    const url = aiProjectUrl(idea);
    let copied = false;
    try {
      await navigator.clipboard.writeText(url);
      copied = true;
    } catch (error) {
      const input = $('#aiProjectUrl');
      if (input) {
        input.focus();
        input.select();
        input.setSelectionRange(0, input.value.length);
        copied = document.execCommand('copy');
      }
    }
    showToast(copied ? 'AI 项目地址已复制' : '地址已选中，请复制');
  }

  async function uploadProjectNodeImage(input) {
    const file = input.files?.[0];
    const idea = ideaById(input.dataset.id);
    const node = idea ? findProjectNode(idea, input.dataset.nodeId) : null;
    if (!file || !idea || !node) return;
    if (!['image/png', 'image/jpeg', 'image/gif', 'image/webp'].includes(file.type)) {
      showToast('请选择 PNG、JPG、GIF 或 WebP 图片');
      input.value = '';
      return;
    }
    if (file.size > 12 * 1024 * 1024) {
      showToast('单张图片不能超过 12 MB');
      input.value = '';
      return;
    }
    const status = $('#saveStatus');
    if (status) status.textContent = '正在上传截图...';
    try {
      const attachment = await uploadFileToNas(file);
      if (!Array.isArray(node.attachments)) node.attachments = [];
      node.attachments.push({ id: 'attachment-' + uid(), ...attachment });
      node.updatedAt = new Date().toISOString();
      idea.updatedAt = node.updatedAt;
      saveData('截图已上传');
      renderApp();
      showToast('截图已添加到 ' + node.code);
    } catch (error) {
      if (status) status.textContent = state.persistence === 'nas' ? '已保存到 NAS' : '仅保存在本机';
      showToast('截图上传失败');
    } finally {
      input.value = '';
    }
  }

  function deleteUploadedFile(url) {
    if (!url || !url.startsWith('/uploads/')) return;
    fetch('/api/uploads/' + encodeURIComponent(url.split('/').pop()), { method: 'DELETE' }).catch(() => {});
  }

  function removeProjectNodeAttachment(ideaId, nodeId, attachmentId) {
    const idea = ideaById(ideaId);
    const node = idea ? findProjectNode(idea, nodeId) : null;
    if (!idea || !node || !Array.isArray(node.attachments)) return;
    const attachment = node.attachments.find((item) => item.id === attachmentId);
    if (!attachment) return;
    const index = node.attachments.findIndex((item) => item.id === attachmentId);
    node.attachments = node.attachments.filter((item) => item.id !== attachmentId);
    node.updatedAt = new Date().toISOString();
    idea.updatedAt = node.updatedAt;
    saveData('已删除节点截图');
    renderApp();
    showUndoSnackbar(
      '节点截图已删除',
      () => {
        node.attachments.splice(index, 0, attachment);
        node.updatedAt = new Date().toISOString();
        idea.updatedAt = node.updatedAt;
        saveData('已撤销节点截图删除');
        renderApp();
      },
      () => deleteUploadedFile(attachment.url)
    );
  }

  function moveIdea(id, status) {
    const idea = ideaById(id);
    if (!idea) return;
    const previousStatus = idea.status;
    const previousUpdatedAt = idea.updatedAt;
    idea.status = status;
    idea.updatedAt = new Date().toISOString();
    idea.completedAt = status === 'done'
      ? (previousStatus === 'done' ? idea.completedAt || previousUpdatedAt || idea.updatedAt : idea.updatedAt)
      : null;
    if (status === 'try' && !state.focusId) state.focusId = id;
    if (state.focusId === id && status !== 'try') state.focusId = state.ideas.find((item) => item.status === 'try' && item.id !== id)?.id || null;
    saveData('已移动到' + STATUS_LABELS[status]);
    renderApp();
    showToast('已移动到' + STATUS_LABELS[status]);
  }

  function markDone(id) {
    const idea = ideaById(id);
    if (!idea) return;
    const previousStatus = idea.status;
    const previousUpdatedAt = idea.updatedAt;
    idea.status = 'done';
    idea.experimentStatus = 'completed';
    idea.updatedAt = new Date().toISOString();
    idea.completedAt = previousStatus === 'done' ? idea.completedAt || previousUpdatedAt || idea.updatedAt : idea.updatedAt;
    if (state.focusId === id) state.focusId = state.ideas.find((item) => item.status === 'try' && item.id !== id)?.id || null;
    saveData('已标记完成');
    if (state.route.page === 'idea') navigate('done');
    else renderApp();
    showToast('已完成当前阶段');
  }

  function toggleFocus(id) {
    const idea = ideaById(id);
    if (!idea || idea.status !== 'try') return;
    state.focusId = state.focusId === id ? null : id;
    saveData(state.focusId ? '已设为当前专注' : '已取消当前专注');
    renderApp();
  }

  function deleteIdea(id) {
    const idea = ideaById(id);
    if (!idea) return;
    const ideaIndex = state.ideas.findIndex((item) => item.id === id);
    const previousFocusId = state.focusId;
    const uploadUrls = projectFilesOf(idea).map((file) => file.url);
    walkProjectNodes(projectNodesOf(idea), (node) => {
      (node.attachments || []).forEach((attachment) => uploadUrls.push(attachment.url));
    });
    state.ideas = state.ideas.filter((item) => item.id !== id);
    if (state.focusId === id) state.focusId = state.ideas.find((item) => item.status === 'try')?.id || null;
    saveData('已删除这个想法');
    if (state.route.page === 'idea') navigate(idea.status);
    else renderApp();
    showUndoSnackbar(
      '想法已删除',
      () => {
        state.ideas.splice(ideaIndex, 0, idea);
        state.focusId = previousFocusId;
        saveData('已撤销想法删除');
        navigate('idea/' + encodeURIComponent(id));
      },
      () => uploadUrls.forEach(deleteUploadedFile)
    );
  }

  function exportData() {
    const payload = JSON.stringify({ ...dataPayload(state), exportedAt: new Date().toISOString() }, null, 2);
    const blob = new Blob([payload], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'idea-desk-backup-' + new Date().toISOString().slice(0, 10) + '.json';
    link.click();
    URL.revokeObjectURL(url);
    showToast('备份文件已导出');
  }

  function importData(file) {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      try {
        const parsed = JSON.parse(reader.result);
        if (!parsed || !Array.isArray(parsed.ideas)) throw new Error('invalid');
        const normalized = normalizeState(parsed);
        state.ideas = normalized.ideas;
        state.focusId = normalized.focusId;
        state.weeklyReports = normalized.weeklyReports;
        state.review = normalized.review;
        saveData('已导入备份');
        renderApp();
        showToast('已恢复 ' + state.ideas.length + ' 个想法');
      } catch (error) {
        showToast('导入失败：文件格式不正确');
      }
    };
    reader.readAsText(file);
  }

  function bindEvents() {
    $$('.global-theme-switcher [data-theme-value]').forEach((button) => {
      button.addEventListener('click', () => applyTheme(button.dataset.themeValue));
    });
    $('#openCapture').addEventListener('click', openCapture);
    $('#closeCapture').addEventListener('click', closeCapture);
    $('#cancelCapture').addEventListener('click', closeCapture);
    $('#captureModal').addEventListener('click', (event) => {
      if (event.target === $('#captureModal')) closeCapture();
    });
    $('#captureForm').addEventListener('submit', (event) => {
      event.preventDefault();
      createIdea(event.currentTarget, false);
    });

    $('#pageContent').addEventListener('pointerdown', (event) => {
      const handle = event.target.closest('[data-node-drag]');
      if (handle) startNodeDrag(event, handle);
    });

    $('#pageContent').addEventListener('contextmenu', (event) => {
      if (event.target.closest('[data-node-drag]')) event.preventDefault();
    });

    document.addEventListener('pointermove', updateNodeDrag, { passive: false });
    document.addEventListener('pointerup', (event) => finishNodeDrag(event, false));
    document.addEventListener('pointercancel', (event) => finishNodeDrag(event, true));

    $('#pageContent').addEventListener('click', (event) => {
      const action = event.target.closest('[data-action]');
      if (!action) return;
      const id = action.dataset.id;
      const type = action.dataset.action;
      if (type === 'capture') openCapture();
      if (type === 'project-docs') openProjectDocs(id);
      if (type === 'open-idea') navigate('idea/' + encodeURIComponent(id));
      if (type === 'toggle-node') {
        if (projectUi.expandedNodes.has(action.dataset.nodeId)) projectUi.expandedNodes.delete(action.dataset.nodeId);
        else projectUi.expandedNodes.add(action.dataset.nodeId);
        renderApp();
      }
      if (type === 'open-stage') {
        projectUi.expandedNodes.add(action.dataset.nodeId);
        renderApp();
        window.setTimeout(() => {
          const target = $$('.project-node[data-node-id]').find((element) => element.dataset.nodeId === action.dataset.nodeId);
          target?.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }, 0);
      }
      if (type === 'add-root-node') addProjectNode(id, null);
      if (type === 'add-child-node') addProjectNode(id, action.dataset.nodeId);
      if (type === 'set-current-node') setCurrentProjectNode(id, action.dataset.nodeId);
      if (type === 'delete-node') deleteProjectNode(id, action.dataset.nodeId);
      if (type === 'toggle-bulk-nodes') {
        projectUi.bulkIdeaId = projectUi.bulkIdeaId === id ? null : id;
        renderApp();
        if (projectUi.bulkIdeaId) window.setTimeout(() => $('#bulkNodeInput')?.focus(), 0);
      }
      if (type === 'import-bulk-nodes') importBulkProjectNodes(id);
      if (type === 'remove-node-attachment') removeProjectNodeAttachment(id, action.dataset.nodeId, action.dataset.attachmentId);
      if (type === 'remove-project-file') removeProjectFile(id, action.dataset.fileId);
      if (type === 'copy-ai-project-url') copyAiProjectUrl(id);
      if (type === 'add-ai-skill') addAiSkill(id);
      if (type === 'remove-ai-skill') removeAiSkill(id, action.dataset.skillId);
      if (type === 'status-menu') {
        const menu = action.parentElement.querySelector('.status-menu');
        const willOpen = menu.hidden;
        $$('.status-menu').forEach((item) => { item.hidden = true; });
        $$('.quick-status').forEach((item) => { item.setAttribute('aria-expanded', 'false'); });
        menu.hidden = !willOpen;
        action.setAttribute('aria-expanded', String(willOpen));
      }
      if (type === 'move') moveIdea(id, action.dataset.status);
      if (type === 'done') markDone(id);
      if (type === 'focus') toggleFocus(id);
      if (type === 'delete') deleteIdea(id);
      if (type === 'clear-filter') {
        state.query = '';
        state.tag = 'all';
        renderApp();
      }
    });

    $('#pageContent').addEventListener('keydown', (event) => {
      const target = event.target.closest('[data-action="open-idea"]');
      const interactive = event.target.closest('button, a, input, textarea, select');
      if (interactive && interactive !== target) return;
      if (target && (event.key === 'Enter' || event.key === ' ')) {
        event.preventDefault();
        navigate('idea/' + encodeURIComponent(target.dataset.id));
      }
    });

    $('#pageContent').addEventListener('submit', (event) => {
      event.preventDefault();
      if (event.target.id === 'quickCaptureForm') createIdea(event.target, true);
      if (event.target.id === 'detailForm') updateIdea(event.target);
      if (event.target.id === 'weeklyReviewForm') {
        const formData = new FormData(event.target);
        state.review = {
          wins: String(formData.get('wins') || '').trim(),
          learnings: String(formData.get('learnings') || '').trim(),
          next: String(formData.get('next') || '').trim()
        };
        saveData('已保存本周复盘');
        showToast('本周复盘已保存');
      }
    });

    $('#pageContent').addEventListener('input', (event) => {
      if (event.target.id === 'searchInput') {
        state.query = event.target.value;
        const results = $('#allResults');
        if (results) {
          results.innerHTML = allResultsMarkup();
          renderIcons();
        }
      }
      if (['interest', 'value', 'ease'].includes(event.target.name)) {
        const output = $('#' + event.target.name + 'Output');
        if (output) output.value = event.target.value;
        const form = event.target.closest('form');
        const formData = new FormData(form);
        const preview = scoreOf({
          interest: formData.get('interest'),
          value: formData.get('value'),
          ease: formData.get('ease')
        });
        const score = $('#detailScore');
        if (score) score.innerHTML = preview + '<small>/10</small>';
      }
    });

    $('#pageContent').addEventListener('change', (event) => {
      if (event.target.id === 'detailCurrentNode') {
        const idea = ideaById(event.target.closest('form')?.dataset.id);
        const node = idea ? findProjectNode(idea, event.target.value) : null;
        const nextActionInput = $('#detailNextAction');
        if (nextActionInput) nextActionInput.value = autoNodeAction(node);
        return;
      }
      if (event.target.dataset.nodeField) {
        updateProjectNodeField(event.target);
        return;
      }
      if (event.target.matches('[data-node-upload]')) {
        uploadProjectNodeImage(event.target);
        return;
      }
      if (event.target.matches('[data-project-files]')) {
        uploadProjectFiles(event.target.dataset.id, event.target.files, event.target);
        return;
      }
      if (event.target.id === 'sortSelect') state.sort = event.target.value;
      else if (event.target.id === 'tagSelect') state.tag = event.target.value;
      else return;
      const results = $('#allResults');
      if (results) {
        results.innerHTML = allResultsMarkup();
        renderIcons();
      }
    });

    $('#pageContent').addEventListener('dragover', (event) => {
      const dropZone = event.target.closest('[data-project-drop]');
      if (!dropZone) return;
      event.preventDefault();
      dropZone.classList.add('is-dragging');
    });

    $('#pageContent').addEventListener('dragleave', (event) => {
      const dropZone = event.target.closest('[data-project-drop]');
      if (dropZone) dropZone.classList.remove('is-dragging');
    });

    $('#pageContent').addEventListener('drop', (event) => {
      const dropZone = event.target.closest('[data-project-drop]');
      if (!dropZone) return;
      event.preventDefault();
      dropZone.classList.remove('is-dragging');
      uploadProjectFiles(dropZone.dataset.id, event.dataTransfer?.files);
    });

    $('#openSidebar').addEventListener('click', () => syncMobileSidebar(true, false));
    $('#closeSidebar').addEventListener('click', () => syncMobileSidebar(false, true));
    $('#sidebar').addEventListener('click', (event) => {
      if (event.target.closest('a.nav-item')) syncMobileSidebar(false, false);
    });
    $('#helpButton').addEventListener('click', openShortcuts);
    $('#closeShortcuts').addEventListener('click', closeShortcuts);
    $('#shortcutsModal').addEventListener('click', (event) => {
      if (event.target === $('#shortcutsModal')) closeShortcuts();
    });
    $('#closeProjectDocs').addEventListener('click', closeProjectDocs);
    $('#cancelProjectDocs').addEventListener('click', closeProjectDocs);
    $('#projectDocArchitectureImage').addEventListener('change', (event) => uploadProjectDocArchitectureDiagram(event.target));
    $('#removeProjectDocArchitecture').addEventListener('click', removeProjectDocArchitectureDiagram);
    $('#projectDocsModal').addEventListener('click', (event) => {
      if (event.target === $('#projectDocsModal')) closeProjectDocs();
      const remove = event.target.closest('[data-remove-doc-link]');
      if (remove) {
        remove.closest('.project-doc-link-row').remove();
        if (!$('#projectDocLinks').querySelector('.project-doc-link-row')) {
          $('#projectDocLinks').innerHTML = '<p class="project-doc-link-empty">还没有相关链接。</p>';
        }
      }
    });
    $('#addProjectDocLink').addEventListener('click', () => {
      const rows = $$('.project-doc-link-row', $('#projectDocLinks'));
      if (rows.length >= 30) {
        showToast('最多添加 30 个项目文档链接');
        return;
      }
      const links = rows.map((row) => ({
        id: row.dataset.linkId,
        title: row.querySelector('[data-link-field="title"]').value,
        url: row.querySelector('[data-link-field="url"]').value
      }));
      links.push({ id: 'doc-link-' + uid(), title: '', url: '' });
      projectDocLinkRows(links);
      $('#projectDocLinks .project-doc-link-row:last-child [data-link-field="title"]')?.focus();
    });
    $('#projectDocLinks').addEventListener('input', (event) => {
      if (event.target.matches('input')) event.target.setCustomValidity('');
    });
    $('#projectDocsForm').addEventListener('submit', saveProjectDocs);
    $('#exportData').addEventListener('click', exportData);
    $('#importDataButton').addEventListener('click', () => $('#importData').click());
    $('#importData').addEventListener('change', (event) => importData(event.target.files[0]));

    window.addEventListener('hashchange', () => {
      state.route = parseRoute();
      window.scrollTo(0, 0);
      renderApp();
    });

    document.addEventListener('keydown', (event) => {
      const activeModal = !$('#projectDocsModal').hidden ? $('#projectDocsModal') : !$('#captureModal').hidden ? $('#captureModal') : !$('#shortcutsModal').hidden ? $('#shortcutsModal') : null;
      if (activeModal && event.key === 'Tab') {
        trapModalFocus(event, activeModal);
        return;
      }
      if (activeModal && event.key === 'Escape') {
        event.preventDefault();
        if (activeModal === $('#projectDocsModal')) closeProjectDocs();
        else if (activeModal === $('#captureModal')) closeCapture();
        else closeShortcuts();
        return;
      }
      if (activeModal) return;
      const typing = ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName);
      if (pendingUndo && (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'z') {
        event.preventDefault();
        settleUndo(true);
        return;
      }
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 's') {
        const form = $('#detailForm');
        if (form) {
          event.preventDefault();
          updateIdea(form);
        }
      }
      if (event.key === 'Escape') {
        if (nodeDrag.pointerId !== null) finishNodeDrag(null, true);
        if ($('#sidebar').classList.contains('is-open')) {
          syncMobileSidebar(false, true);
          return;
        }
        if (state.route.page === 'idea' && !typing) {
          const idea = ideaById(state.route.id);
          if (idea) navigate(idea.status);
        }
      }
      if (!typing && event.key.toLowerCase() === 'n') {
        event.preventDefault();
        openCapture();
      }
      if (!typing && event.key === '/') {
        event.preventDefault();
        if (state.route.page !== 'all') {
          navigate('all');
          window.setTimeout(() => $('#searchInput')?.focus(), 80);
        } else {
          $('#searchInput')?.focus();
        }
      }
    });

    mobileSidebarQuery.addEventListener('change', () => syncMobileSidebar(false, false));
    syncMobileSidebar(false, false);
  }

  async function initializeData() {
    const [stored, weeklyAutomation] = await Promise.all([loadData(), loadWeeklyAutomation()]);
    state.ideas = stored.ideas;
    state.focusId = stored.focusId;
    state.weeklyReports = stored.weeklyReports;
    state.weeklyAutomation = weeklyAutomation;
    state.review = stored.review;
    state.revision = stored.revision;
    state.persistence = stored.persistence;
    renderApp();
    const status = $('#saveStatus');
    if (status) status.textContent = state.persistence === 'nas' ? '已保存到 NAS' : '仅保存在本机';
    if (stored.migrated) showToast('本机数据已同步到 NAS');
    else if (stored.renumbered) showToast('项目节点编号已自动整理');
    else if (stored.upgradePending) showToast('数据已兼容 Ideas 2.0，将在下次保存时升级');
  }

  bindEvents();
  window.addEventListener('load', renderIcons, { once: true });
  const savedTheme = localStorage.getItem('ideas-theme');
  applyTheme(['light', 'dark', 'system'].includes(savedTheme) ? savedTheme : 'system');
  state.route = parseRoute();
  if (!location.hash) location.hash = '#/all';
  $('#pageContent').innerHTML = '<div class="page-loading"><i data-lucide="database"></i><span>正在读取 NAS 数据...</span></div>';
  renderIcons();
  initializeData();
})();
