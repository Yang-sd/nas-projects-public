<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { Background, BackgroundVariant } from "@vue-flow/background";
import { Controls } from "@vue-flow/controls";
import { MiniMap } from "@vue-flow/minimap";
import { MarkerType, VueFlow } from "@vue-flow/core";
import type { Edge, Node, NodeMouseEvent, VueFlowStore } from "@vue-flow/core";
import StoryMemoryNode from "./StoryMemoryNode.vue";
import StoryMemoryFactNode from "./StoryMemoryFactNode.vue";
import { api } from "./api";
import type {
  AICandidateEnvelope,
  AIJob,
  Chapter,
  Note,
  MemoryGraph,
  MemoryNode,
  OutlineNode,
  OutlineNodeStatus,
  OutlineNodeType,
  OutlineProgress,
  Project,
  Provider,
  ResearchSource,
  Revision,
  TTSJob,
} from "./types";

type Step = "idea" | "enrich" | "outline" | "memory" | "chapters";
type Selection = { start: number; end: number; quote: string };
type NoteGroup = {
  key: string;
  start: number;
  end: number;
  quote: string;
  notes: Note[];
};
type OutlineChapter = {
  number?: string | number;
  title?: string;
  summary?: string;
  goal?: string;
  conflict?: string;
  endingHook?: string;
};
type OutlineVolume = {
  volume?: string | number;
  title?: string;
  summary?: string;
  chapters?: OutlineChapter[];
};
type OutlinePayload = {
  outline: OutlineVolume[];
  storyBible: Record<string, unknown>;
};
const localStorage = globalThis.localStorage;

const projects = ref<Project[]>([]);
const project = ref<Project | null>(null);
const sidebarCollapsed = ref(
  localStorage.getItem("ai-novel-studio.sidebar-collapsed") === "true",
);
const focusMode = ref(
  localStorage.getItem("ai-novel-studio.focus-mode") === "true",
);
const theme = ref<"light" | "dark">(
  localStorage.getItem("ai-novel-studio.theme") === "dark" ? "dark" : "light",
);
const projectSearch = ref("");
const providers = ref<Provider[]>([]);
const selectedProvider = ref(
  localStorage.getItem("ai-novel-studio.provider") || "claude",
);
const selectedModel = ref(localStorage.getItem("ai-novel-studio.model") || "");
const selectedEffort = ref(
  localStorage.getItem("ai-novel-studio.effort") || "",
);
const ttsVoices = ref<{ id: string; label: string; description?: string }[]>(
  [],
);
const ttsVoice = ref(localStorage.getItem("ai-novel-studio.tts-voice") || "");
const ttsJob = ref<TTSJob | null>(null);
const ttsAudio = ref<HTMLAudioElement | null>(null);
const selectedChapterId = ref<string | null>(null);
// Restore only the workspace location in this tab. Draft text stays in memory.
const savedStep = sessionStorage.getItem("novel.step") as Step;
const selectedStep = ref<Step>(focusMode.value ? "chapters" :
  ["idea", "enrich", "outline", "memory", "chapters"].includes(savedStep) ? savedStep : "idea");
watch(selectedStep, step => {
  sessionStorage.setItem("novel.step", step);
  if (step !== "chapters") {
    if (focusMode.value) toggleFocusMode();
    selectedRange.value = null;
    closePopover();
    historyOpen.value = false;
  }
  if (step === "chapters") void restoreEditorPosition();
});
const mobileMenu = ref(false);
const chapterLoading = ref(false);
const chapterDetail = ref<Chapter | null>(null);
const editorDraft = ref("");
const briefDraft = ref("");
const editorEl = ref<HTMLTextAreaElement | null>(null);
const annotationEl = ref<HTMLElement | null>(null);
const annotationContentEl = ref<HTMLElement | null>(null);
const editorScrollTop = ref(0);
const selectedRange = ref<Selection | null>(null);
const composerOpen = ref(false);
const composerText = ref("");
const notePopoverKey = ref<string | null>(null);
const noteEditId = ref<string | null>(null);
const noteEditText = ref("");
const noteRewriteJob = ref<AIJob | null>(null);
const noteRewriteCandidate = ref<Record<string, unknown> | null>(null);
const noteRewriteRunId = ref("");
const rewriteGroup = ref<string | null>(null);
const noteRewriteBusy = ref(false);
const notePopoverLeft = ref(12);
const notePopoverTop = ref(12);
const selectionToolbarEl = ref<HTMLElement | null>(null);
const selectionToolbarLeft = ref(12);
const selectionToolbarTop = ref(12);
// The legacy page keeps the notes rail collapsed until the author asks for it.
const notesOpen = ref(false);
const historyOpen = ref(false);
const revisions = ref<Revision[]>([]);
const viewedRevision = ref<number | null>(null);
const aiJob = ref<AIJob | null>(null);
const candidate = ref<AICandidateEnvelope | null>(null);
const qualityReport = ref<Record<string, unknown> | null>(null);
const qualityIssues = computed(() => Array.isArray(qualityReport.value?.issues) ? qualityReport.value.issues : []);
const reviewReports = ref<Record<string, unknown>[]>([]);
const logicReports = ref<Record<string, unknown>[]>([]);
const recentRuns = ref<Record<string, unknown>[]>([]);
const memoryGraph = ref<MemoryGraph>({
  nodes: [],
  edges: [],
  changes: [],
  counts: {},
  protagonistId: null,
});
const researchSources = ref<ResearchSource[]>([]);
const researchQuery = ref("");
const researchTitle = ref("");
const researchUrl = ref("");
const researchPublisher = ref("");
const researchExcerpt = ref("");
const researchFacts = ref("");
const researchConfidence = ref<"low" | "medium" | "high">("medium");
const pendingStatePatch = ref<Record<string, unknown> | null>(null);
const statePatchReviewOpen = ref(false);
const selectedMemoryNodeId = ref<string | null>(null);
const hoveredMemoryNodeId = ref<string | null>(null);
const memoryGraphCanvasRef = ref<HTMLElement | null>(null);
const memoryFlowInstance = ref<VueFlowStore | null>(null);
let memoryResizeObserver: ResizeObserver | null = null;
const confirmDeleteNote = ref<Note | null>(null);
const aiInstruction = ref("");
const newProjectOpen = ref(false);
const modelSettingsOpen = ref(false);
const newProjectTitle = ref("");
const newProjectPremise = ref("");
const newProjectGenre = ref("");
const newProjectTone = ref("");
const newProjectSubtypes = ref<string[]>([]);
const newProjectCreativeType = ref("webnovel");
const newProjectPacing = ref("normal");
const newProjectViewpoint = ref("第三人称限知");
const newProjectTargetWords = ref(100000);
const newProjectChapterTargetWords = ref(3000);
const newProjectAiMode = ref("guided");
const newProjectPovRule = ref("no-switch");
const newProjectLanguageStyle = ref("现代中文");
const newProjectCustomRequirements = ref("");
const newProjectSubtypesOptions = [
  "民俗恐怖", "心理悬疑", "规则怪谈", "成长冒险", "情感关系", "历史考据",
];
const newProjectChapterEstimate = computed(() =>
  Math.max(1, Math.ceil(newProjectTargetWords.value / Math.max(1, newProjectChapterTargetWords.value))),
);
const loading = ref(true);
const saving = ref(false);
const busy = ref(false);
const error = ref("");
let aiPollTimer: number | undefined;
let ttsPollTimer: number | undefined;
const AI_JOB_MAX_WAIT_MS = 20 * 60 * 1000;

const currentChapter = chapterDetail;
const visibleText = computed({
  get: () => viewedRevision.value === null ? editorDraft.value :
    revisions.value.find(item => item.number === viewedRevision.value)?.content ?? "",
  set: (text: string) => {
    if (viewedRevision.value === null) editorDraft.value = text;
  },
});
const dirtyBrief = computed(() => !!project.value && briefDraft.value !== String(project.value.creativeBrief?.idea || project.value.premise || ""));
const hasProjectDraft = computed(() => dirtyBrief.value || !!outlineNewTitle.value.trim() || !!outlineEditingId.value ||
  [researchQuery, researchTitle, researchUrl, researchPublisher, researchExcerpt, researchFacts].some(field => !!field.value.trim()));
function canLeaveProject() {
  return requireSavedChapter() && (!hasProjectDraft.value || window.confirm("有未保存的灵感、大纲或研究资料。确定放弃这些修改并切换项目吗？"));
}
const dirtyChapter = computed(() => !!chapterDetail.value && editorDraft.value !== (chapterDetail.value.content || ""));
function requireSavedChapter() {
  if (!dirtyChapter.value) return true;
  error.value = "正文有未保存的改动，请先保存人工修改。";
  return false;
}
function warnUnsaved(event: BeforeUnloadEvent) {
  if (dirtyChapter.value || hasProjectDraft.value) {
    event.preventDefault();
    event.returnValue = "";
  }
}
const notes = computed(() => currentChapter.value?.notes || []);
const activeProvider = computed(
  () =>
    providers.value.find((item) => item.id === selectedProvider.value) || null,
);
function chapterWordCount(chapter: Chapter): number {
  if (
    chapter.id === selectedChapterId.value &&
    chapterDetail.value?.id === chapter.id
  ) {
    return wordCount(editorDraft.value);
  }
  const summaryWordCount = Number(chapter.wordCount);
  return Number.isFinite(summaryWordCount)
    ? Math.max(0, summaryWordCount)
    : wordCount(chapter.content);
}
const projectWordCount = computed(
  () =>
    project.value?.chapters.reduce(
      (total, chapter) => total + chapterWordCount(chapter),
      0,
    ) || 0,
);
const projectProgress = computed(() => {
  const target = Number(project.value?.targetWords || 100000);
  return Math.min(
    100,
    Math.max(0, Math.round((projectWordCount.value / Math.max(1, target)) * 100)),
  );
});
const activeCandidateTitle = computed(() =>
  String(
    candidate.value?.candidate?.title ||
      candidate.value?.candidate?.titleSuggestion ||
      "AI 候选稿",
  ),
);
const candidateIssues = computed(() => {
  const issues = candidate.value?.candidate?.issues;
  return Array.isArray(issues)
    ? issues.filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === "object")
    : [];
});
const totalWords = computed(
  () => projectWordCount.value,
);
const progressPercent = computed(() =>
  Math.min(
    100,
    Math.round(
      (totalWords.value /
        Math.max(1, Number(project.value?.targetWords) || 100000)) *
        100,
    ),
  ),
);
const storyStateCounts = computed(() => {
  const state = project.value?.storyState || {};
  return [
    {
      key: "characters",
      label: "人物",
      count: Array.isArray(state.characters) ? state.characters.length : 0,
    },
    {
      key: "locations",
      label: "地点",
      count: Array.isArray(state.locations) ? state.locations.length : 0,
    },
    {
      key: "items",
      label: "物品",
      count: Array.isArray(state.items) ? state.items.length : 0,
    },
    {
      key: "events",
      label: "事件",
      count: Array.isArray(state.events) ? state.events.length : 0,
    },
    {
      key: "foreshadowing",
      label: "伏笔",
      count: Array.isArray(state.foreshadowing)
        ? state.foreshadowing.length
        : 0,
    },
  ];
});
const selectedStateKey = ref("");
const selectedStateCategory = computed(() => storyStateCounts.value.find(item => item.key === selectedStateKey.value));
const stateEntries = computed(() => {
  const data = project.value?.storyState?.[selectedStateKey.value];
  if (!Array.isArray(data)) return [];
  return data.map(item => typeof item === "object" && item !== null
    ? [item.name || item.title || item.label || item.id, item.description || item.summary || item.status].filter(Boolean).join(" · ") || JSON.stringify(item)
    : String(item));
});
function viewState(key: string) {
  selectedStateKey.value = key;
  selectedStep.value = "memory";
  nextTick(() => document.querySelector('.state-category')?.scrollIntoView({block:'nearest'}));
}
const storyStateSourceCounts = computed(() => {
  const bible = project.value?.storyBible || {};
  return [
    { label: "人物", count: Array.isArray(bible.characters) ? bible.characters.length : 0 },
    { label: "事件", count: Array.isArray(bible.timelineEvents) ? bible.timelineEvents.length : 0 },
    { label: "伏笔", count: Array.isArray(bible.foreshadowing) ? bible.foreshadowing.length : 0 },
    { label: "规则", count: Array.isArray(bible.worldRules) ? bible.worldRules.length : 0 },
  ].filter((item) => item.count > 0);
});
const storyStateCommitted = computed(() =>
  storyStateCounts.value.some((item) => item.count > 0),
);
const memoryGraphNodes = computed(() => {
  const nodes = memoryGraph.value.nodes || [];
  const protagonistId = memoryGraph.value.protagonistId;
  const center = nodes.find((node) => node.id === protagonistId) || nodes[0];
  const visibleNodes = nodes.filter((node) => node.id !== center?.id).slice(0, 24);
  const graphNodes = center ? [center, ...visibleNodes] : visibleNodes;
  const positions = new Map<string, { x: number; y: number }>();
  const scatteredAnchors = [
    [16, 22], [82, 18], [19, 78], [82, 76], [33, 12], [67, 12],
    [10, 50], [90, 49], [34, 89], [66, 89], [34, 34], [68, 34],
    [34, 67], [68, 67], [8, 30], [92, 30], [8, 70], [92, 70],
    [28, 50], [72, 50], [50, 16], [50, 84], [26, 20], [74, 80],
  ] as const;
  graphNodes.forEach((node, index) => {
    if (node.id === center?.id) {
      positions.set(node.id, { x: 50, y: 50 });
      return;
    }
    const gridIndex = center ? index - 1 : index;
    const anchor = scatteredAnchors[gridIndex] || [12 + (gridIndex % 6) * 15, 16 + (Math.floor(gridIndex / 6) % 5) * 17];
    positions.set(node.id, {
      x: anchor[0],
      y: anchor[1],
    });
  });

  return graphNodes.map((node) => ({ ...node, ...(positions.get(node.id) || { x: 50, y: 50 }) }));
});
const memoryNodeById = computed(() =>
  new Map(memoryGraphNodes.value.map((node) => [node.id, node])),
);
const memoryCaseNumber = computed(() => `CASE-${String(project.value?.id || "NOVEL").replace(/[^a-z0-9]/gi, "").slice(-6).toUpperCase() || "NOVEL"}`);
const memoryCaseTitle = computed(() => String(project.value?.title || "未命名案件"));
const memoryCaseSubtitle = computed(() => String(project.value?.premise || "人物关系、事件和线索的持续追踪板").slice(0, 96));
const memoryEventCount = computed(() => memoryGraph.value.counts.events || memoryGraph.value.edges.length || 0);
const activeMemoryNode = computed(() =>
  memoryGraphNodes.value.find((node) => node.id === selectedMemoryNodeId.value) ||
  memoryGraphNodes.value.find((node) => node.isProtagonist) ||
  memoryGraphNodes.value[0] ||
  null,
);
const hoveredMemoryNode = computed(() =>
  memoryGraphNodes.value.find((node) => node.id === hoveredMemoryNodeId.value) || null,
);
const memoryEdgesForNode = (nodeId: string) =>
  memoryGraph.value.edges.filter((edge) => edge.source === nodeId || edge.target === nodeId);
const memoryNodeInitial = (label: string) => String(label || "?").trim().slice(0, 1);
const memoryFlowNodeTypes = { character: StoryMemoryNode, fact: StoryMemoryFactNode };
const memoryFactNodes = computed(() => {
  const factOffsets = [[-118, -82], [118, -82], [-118, 82], [118, 82]] as const;
  return memoryGraphNodes.value.flatMap((node) => {
    const values = [
      node.age ? `年龄 · ${node.age}` : "",
      ...(node.skills || []).slice(0, 1).map((item) => `技能 · ${String(item)}`),
      ...(node.knowledge || []).slice(0, 1).map((item) => `知识 · ${String(item)}`),
      node.personality ? `侧写 · ${String(node.personality).slice(0, 16)}` : "",
    ].filter(Boolean).slice(0, 3);
    return values.map((label, index) => {
      const offset = factOffsets[index] || [118, 0];
      return {
        id: `fact-${node.id}-${index}`,
        parentId: node.id,
        label,
        category: label.split(" · ")[0],
        position: { x: node.x * 8 + offset[0], y: node.y * 5.2 + offset[1] },
      };
    });
  });
});
const memoryFlowNodes = computed<Node[]>(() => [
  ...memoryGraphNodes.value.map((node) => ({
    id: node.id,
    type: "character",
    position: { x: node.x * 8, y: node.y * 5.2 },
    width: node.isProtagonist ? 154 : 136,
    height: node.isProtagonist ? 62 : 54,
    data: {
      ...node,
      dead: ["dead", "deceased"].includes(String(node.status || "")),
      roleLabel: node.isProtagonist ? "主角" : ["dead", "deceased"].includes(String(node.status || "")) ? "已故" : String(node.status || "人物"),
      highlighted: hoveredMemoryNodeId.value === node.id,
      relationSummary: memoryEdgesForNode(node.id).map((edge) => `${edge.label || "关联"} · ${edge.chapterId || "未关联章节"}`),
      eventSummary: memoryEdgesForNode(node.id).map((edge) => edge.status || "关系状态已记录").filter(Boolean),
    },
  })),
  ...memoryFactNodes.value.map((node) => ({
    id: node.id,
    type: "fact",
    position: node.position,
    width: 116,
    height: 38,
    data: { label: node.label, category: node.category },
  })),
]);
const memoryFlowEdges = computed<Edge[]>(() => {
  const relationshipEdges: Edge[] = memoryGraph.value.edges
    .filter((edge) => memoryNodeById.value.has(edge.source) && memoryNodeById.value.has(edge.target))
    .map((edge): Edge => ({
    id: edge.id,
    source: edge.source,
    target: edge.target,
    type: "bezier",
    label: edge.label,
    animated: hoveredMemoryNodeId.value === edge.source || hoveredMemoryNodeId.value === edge.target,
    markerEnd: { type: MarkerType.ArrowClosed, color: "#3e4247", width: 16, height: 16 },
    labelShowBg: true,
    labelBgPadding: [6, 3] as [number, number],
    labelBgBorderRadius: 4,
    labelStyle: { fill: "#555a61", fontSize: "10px", fontWeight: "650" },
    labelBgStyle: { fill: "#ffffff", fillOpacity: 0.96, stroke: "#e1e4e8" },
    style: { stroke: hoveredMemoryNodeId.value === edge.source || hoveredMemoryNodeId.value === edge.target ? "#5362f5" : "#3e4247", strokeWidth: hoveredMemoryNodeId.value === edge.source || hoveredMemoryNodeId.value === edge.target ? 2.5 : 1.4 },
  }));
  const factEdges: Edge[] = memoryFactNodes.value.map((node): Edge => ({
    id: `fact-edge-${node.id}`,
    source: node.parentId,
    target: node.id,
    type: "smoothstep",
    markerEnd: { type: MarkerType.ArrowClosed, color: "#9aa0a8", width: 12, height: 12 },
    style: { stroke: "#aeb3ba", strokeWidth: 1.1 },
  }));
  return [...relationshipEdges, ...factEdges];
});
function onMemoryNodeClick({ node }: NodeMouseEvent) {
  selectedMemoryNodeId.value = memoryFactNodes.value.find(fact => fact.id === node.id)?.parentId || node.id;
}
function onMemoryNodeMouseEnter({ node }: NodeMouseEvent) {
  hoveredMemoryNodeId.value = node.id;
}
function onMemoryNodeMouseLeave() {
  hoveredMemoryNodeId.value = null;
}
function onMemoryFlowInit(instance: VueFlowStore) {
  memoryFlowInstance.value = instance;
  window.requestAnimationFrame(() => {
    void instance.fitView({ padding: "18%" });
    if (memoryGraphCanvasRef.value && typeof ResizeObserver !== "undefined") {
      memoryResizeObserver?.disconnect();
      memoryResizeObserver = new ResizeObserver(() => {
        window.requestAnimationFrame(() => void instance.fitView({ padding: "18%" }));
      });
      memoryResizeObserver.observe(memoryGraphCanvasRef.value);
    }
  });
}
const pendingStatePatchEntries = computed(() =>
  Object.entries(pendingStatePatch.value || {}).filter(([, value]) =>
    Array.isArray(value) ? value.length > 0 : Boolean(value),
  ),
);
const creativeBrief = computed(() => project.value?.creativeBrief || {});
const currentCreativeSignal = computed(() => {
  const profile = project.value?.profile || {};
  return {
    genre: String(profile.genre || "未限定题材"),
    tone: String(profile.tone || "先不急着决定气质，让故事自己长出来。"),
  };
});
const briefTitleSuggestion = computed(() =>
  String(creativeBrief.value.titleSuggestion || "等待第一份提案"),
);
const briefThemes = computed(() =>
  Array.isArray(creativeBrief.value.themes)
    ? creativeBrief.value.themes.map((item) => String(item))
    : [],
);
const savedOutline = computed<OutlinePayload>(() => {
  const value = project.value?.outline;
  if (Array.isArray(value)) return { outline: value as OutlineVolume[], storyBible: {} };
  if (!value || typeof value !== "object") return { outline: [], storyBible: {} };
  const payload = value as Record<string, unknown>;
  return {
    outline: Array.isArray(payload.outline) ? payload.outline as OutlineVolume[] : [],
    storyBible: payload.storyBible && typeof payload.storyBible === "object"
      ? payload.storyBible as Record<string, unknown>
      : {},
  };
});
const outlineNodes = ref<OutlineNode[]>([]);
const outlineTemplates = ref<{id: string, name: string, beats: string[]}[]>([]);
const outlineVolumes = ref(3);
const chaptersPerVolume = ref(12);
const outlineProgress = ref<OutlineProgress>({ total: 0, done: 0, percent: 0 });
const outlineLoading = ref(false);
const outlineSaving = ref(false);
const outlineNewType = ref<OutlineNodeType>("book");
const outlineNewParentId = ref<string | null>(null);
const outlineNewTitle = ref("");
const outlineEditingId = ref<string | null>(null);
const outlineEditingDraft = ref<Partial<OutlineNode>>({});
const outlineStatusOptions: { value: OutlineNodeStatus; label: string }[] = [
  { value: "planned", label: "计划" },
  { value: "in_progress", label: "进行中" },
  { value: "done", label: "完成" },
  { value: "locked", label: "锁定" },
];
const outlineNodeTypeLabels: Record<OutlineNodeType, string> = {
  book: "全书",
  volume: "分卷",
  chapter: "章节",
  scene: "场景",
};
const outlineRequiredParentType: Record<OutlineNodeType, OutlineNodeType | null> = {
  book: null,
  volume: "book",
  chapter: "volume",
  scene: "chapter",
};
const outlineRows = computed(() => {
  const byParent = new Map<string | null, OutlineNode[]>();
  outlineNodes.value.forEach((node) => {
    const key = node.parentId || null;
    const siblings = byParent.get(key) || [];
    siblings.push(node);
    byParent.set(key, siblings);
  });
  byParent.forEach((siblings) => siblings.sort((a, b) => a.order - b.order));
  const rows: { node: OutlineNode; depth: number }[] = [];
  const visit = (parentId: string | null, depth: number) => {
    (byParent.get(parentId) || []).forEach((node) => {
      rows.push({ node, depth });
      visit(node.id, depth + 1);
    });
  };
  visit(null, 0);
  // Keep malformed/orphaned records visible instead of silently hiding them.
  const visible = new Set(rows.map((row) => row.node.id));
  outlineNodes.value
    .filter((node) => !visible.has(node.id))
    .sort((a, b) => a.order - b.order)
    .forEach((node) => rows.push({ node, depth: 0 }));
  return rows;
});
const outlineNodeMap = computed(() => new Map(outlineNodes.value.map((node) => [node.id, node])));
const outlineParentOptions = computed(() => {
  const required = outlineRequiredParentType[outlineNewType.value];
  return required
    ? outlineRows.value.filter(({ node }) => node.type === required)
    : [];
});
watch(outlineNewType, () => {
  outlineNewParentId.value = null;
});
const savedStoryBible = computed(() => {
  const fromProject = project.value?.storyBible;
  return fromProject && Object.keys(fromProject).length
    ? fromProject
    : savedOutline.value.storyBible;
});
const outlineChapterCount = computed(() =>
  savedOutline.value.outline.reduce(
    (total, volume) => total + (Array.isArray(volume.chapters) ? volume.chapters.length : 0),
    0,
  ),
);
const outlineCharacterCount = computed(() => {
  const characters = savedStoryBible.value.characters;
  return Array.isArray(characters) ? characters.length : 0;
});
const filteredProjects = computed(() => {
  const query = projectSearch.value.trim().toLowerCase();
  return query
    ? projects.value.filter((item) => item.title.toLowerCase().includes(query))
    : projects.value;
});
const exportUrl = computed(() =>
  project.value
    ? `/v1/projects/${encodeURIComponent(project.value.id)}/backup`
    : "#",
);
const markdownExportUrl = computed(() =>
  project.value
    ? `/v1/projects/${encodeURIComponent(project.value.id)}/export/markdown`
    : "#",
);
const textExportUrl = computed(() =>
  project.value
    ? `/v1/projects/${encodeURIComponent(project.value.id)}/export/txt`
    : "#",
);

function wordCount(value: unknown): number {
  return String(value || "").length;
}
function reviewScoreFor(chapterId: string): number | null {
  const report = reviewReports.value
    .filter((item) => String(item.chapterId || "") === chapterId)
    .slice(-1)[0];
  const score = Number(report?.score || 0);
  return score > 0 ? score : null;
}
function runTaskLabel(task: unknown): string {
  return ({
    enrich: "丰富小说",
    outline: "大纲与世界观",
    chapter: "章节生成",
    review: "AI 审阅",
    logic_check: "逻辑/感官校验",
    note_rewrite: "批注修改",
  } as Record<string, string>)[String(task || "")] || String(task || "AI 运行");
}
function formatRunDate(value: unknown): string {
  if (!value) return "";
  const date = new Date(String(value));
  if (Number.isNaN(date.getTime())) return String(value);
  return `${date.getMonth() + 1}/${date.getDate()} · ${date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
}
function revisionSourceLabel(source: unknown): string {
  return ({
    human: "人工修改",
    ai: "AI 生成",
    "ai-note-rewrite": "AI 批注修改",
    "legacy-import": "历史导入",
  } as Record<string, string>)[String(source || "")] || String(source || "未知来源");
}
function formatRevisionDate(value: unknown): string {
  if (!value) return "未知时间";
  const date = new Date(String(value));
  if (Number.isNaN(date.getTime())) return String(value);
  return `${date.getMonth() + 1}/${date.getDate()}`;
}
function projectMeta(item: Project): string {
  // The list endpoint intentionally returns a compact project summary. Once
  // the active project is loaded, use its profile to keep the legacy sidebar
  // metadata (for example, the genre) visible without changing stored data.
  const profile =
    item.id === project.value?.id
      ? project.value?.profile || item.profile || {}
      : item.profile || {};
  const genre = String(
    (item as Project & { genre?: unknown }).genre ||
      profile.genre ||
      profile.subtype ||
      "",
  ).trim();
  const chapterCount = item.id === project.value?.id ? project.value.chapters.length : item.chapterCount || item.chapters?.length || 0;
  const updated = item.updatedAt ? new Date(item.updatedAt) : null;
  const date = updated && !Number.isNaN(updated.getTime())
    ? `${updated.getMonth() + 1}/${updated.getDate()}`
    : "";
  return [genre, `${chapterCount} 章`, date ? `${date} 更新` : ""].filter(Boolean).join(" · ");
}
function noteGroups(content: string, chapterNotes: Note[]): NoteGroup[] {
  const groups = new Map<string, NoteGroup>();
  if (!chapterNotes.length) return [];
  // The API uses Python character offsets. Browser selections use UTF-16 offsets.
  const offsets = [0];
  for (const char of content) offsets.push(offsets[offsets.length - 1] + char.length);
  chapterNotes.forEach((note) => {
    let start = offsets[note.start];
    let end = offsets[note.end];
    if (start === undefined || end === undefined || content.slice(start, end) !== note.quote) {
      // Older browser versions persisted selectionStart/End directly.
      const legacy = content.slice(note.start, note.end);
      if (!note.quote || legacy.trim() !== note.quote) return;
      start = note.start + legacy.indexOf(note.quote);
      end = start + note.quote.length;
    }
    if (end <= start) return;
    const key = `${start}:${end}`;
    const group = groups.get(key) || {
      key,
      start,
      end,
      quote: note.quote || content.slice(start, end),
      notes: [],
    };
    group.notes.push(note);
    groups.set(key, group);
  });
  return [...groups.values()].sort(
    (a, b) => a.start - b.start || a.end - b.end,
  );
}
// Only the native textarea paints text. The hidden copy is used for geometry
// so that adding a note cannot shift the caret or change where a line wraps.
const visibleGroups = computed(() => viewedRevision.value === null && !dirtyChapter.value
  ? noteGroups(visibleText.value, notes.value) : []);
const activeGroup = computed(() => visibleGroups.value.find(group => group.key === notePopoverKey.value));
type NoteMarker = { left: number; top: number; groups: NoteGroup[]; count: number };
const noteMarkers = ref<NoteMarker[]>([]);
const activeMarker = computed(() => noteMarkers.value.find(marker => marker.groups.some(group => group.key === notePopoverKey.value)));
const underlines = ref<{ left: number; top: number; width: number; key: string }[]>([]);
function textRects(start: number, end: number) {
  const text = annotationContentEl.value?.firstChild;
  if (!(text instanceof Text) || start >= end || end > text.length) return [];
  const range = document.createRange();
  range.setStart(text, start);
  range.setEnd(text, end);
  return Array.from(range.getClientRects()).filter(rect => rect.width > 0);
}
function layoutAnnotations() {
  const editor = editorEl.value;
  const layer = annotationEl.value;
  const content = annotationContentEl.value;
  if (!editor || !layer || !content) return;
  // Exclude the native scrollbar on desktops with non-overlay scrollbars.
  layer.style.width = `${editor.clientWidth}px`;
  const bounds = content.getBoundingClientRect();
  const lines: typeof underlines.value = [];
  const style = getComputedStyle(content);
  const halfLine = parseFloat(style.lineHeight) / 2;
  const halfFont = parseFloat(style.fontSize) / 2;
  const anchors: NoteMarker[] = [];
  const centerY = (rect: DOMRect) => rect.top + rect.height / 2 - bounds.top;
  for (const group of visibleGroups.value) {
    const rects = textRects(group.start, group.end);
    for (const rect of rects) {
      lines.push({ left: rect.left - bounds.left, top: centerY(rect) + halfFont + 1, width: rect.width, key: group.key });
    }
    const last = rects[rects.length - 1];
    if (!last) continue;
    // Use the gap above the final line, leaving room for the previous underline.
    const top = Math.round(centerY(last) - halfLine + 3);
    const left = Math.min(bounds.width - 11, last.right - bounds.left + 2);
    anchors.push({ left, top, groups: [group], count: group.notes.length });
  }
  // Share a button only where the 20px click targets would overlap.
  const markers: NoteMarker[] = [];
  for (const anchor of anchors.sort((a, b) => a.top - b.top || a.left - b.left)) {
    const previous = markers[markers.length - 1];
    if (previous && previous.top === anchor.top && anchor.left - previous.left < 20) {
      previous.groups.push(...anchor.groups);
      previous.count += anchor.count;
    } else {
      markers.push(anchor);
    }
  }
  underlines.value = lines;
  noteMarkers.value = markers;
  syncAnnotationScroll();
  if (selectedRange.value) positionSelectionToolbar(editor);
}
watch(editorEl, (editor, _, cleanup) => {
  if (!editor) return;
  const observer = new ResizeObserver(layoutAnnotations);
  observer.observe(editor);
  cleanup(() => observer.disconnect());
}, { flush: 'post' });
watch([visibleGroups, annotationContentEl], layoutAnnotations, { flush: 'post' });
function persistSettings() {
  localStorage.setItem("ai-novel-studio.provider", selectedProvider.value);
  localStorage.setItem("ai-novel-studio.model", selectedModel.value);
  localStorage.setItem("ai-novel-studio.effort", selectedEffort.value);
}
function toggleSidebar() {
  sidebarCollapsed.value = !sidebarCollapsed.value;
  localStorage.setItem(
    "ai-novel-studio.sidebar-collapsed",
    String(sidebarCollapsed.value),
  );
}
function toggleFocusMode() {
  focusMode.value = !focusMode.value;
  mobileMenu.value = false;
  if (focusMode.value) selectedStep.value = "chapters";
  localStorage.setItem("ai-novel-studio.focus-mode", String(focusMode.value));
}
function applyTheme(next: "light" | "dark") {
  theme.value = next;
  document.documentElement.setAttribute("data-theme", next);
  localStorage.setItem("ai-novel-studio.theme", next);
}
function toggleTheme() {
  applyTheme(theme.value === "dark" ? "light" : "dark");
}

let workspaceRequest = 0;
let chapterRequest = 0;
async function loadWorkspace(id?: string) {
  const request = ++workspaceRequest;
  loading.value = true;
  error.value = "";
  try {
    const list = await api.listProjects();
    if (request !== workspaceRequest) return;
    projects.value = list.items || [];
    const lastProject = sessionStorage.getItem("novel.project");
    const targetId = id || project.value?.id || projects.value.find(item => item.id === lastProject)?.id || projects.value[0]?.id;
    if (!targetId) {
      project.value = null;
      return;
    }
    const response = await api.getProject(targetId);
    if (request !== workspaceRequest) return;
    if (project.value?.id !== targetId) {
      candidate.value = null;
      aiJob.value = null;
      recentRuns.value = [];
      cancelOutlineEdit();
      outlineNodes.value = [];
      outlineNewTitle.value = "";
      outlineNewParentId.value = null;
      outlineTemplates.value = [];
      aiInstruction.value = "";
      researchSources.value = [];
      resetResearchDraft();
      memoryGraph.value = { nodes: [], edges: [], changes: [], counts: {}, protagonistId: null };
      hoveredMemoryNodeId.value = null;
      selectedMemoryNodeId.value = "";
      selectedStateKey.value = "";
      selectedChapterId.value = null;
    }
    project.value = response.project;
    sessionStorage.setItem("novel.project", targetId);
    void loadOutline();
    void loadMemoryGraph();
    void loadResearchSources();
    briefDraft.value = String(
      response.project.creativeBrief?.idea || response.project.premise || "",
    );
    const retained = selectedChapterId.value || sessionStorage.getItem(`novel.chapter.${targetId}`);
    await loadChapter(project.value.chapters.find(item => item.id === retained)?.id || project.value.chapters[0]?.id || null);
    if (request !== workspaceRequest) return;
    if (!currentChapter.value) void loadInspectorData();
    const jobId = localStorage.getItem(jobKey(targetId));
    if (jobId) void resumeAI(targetId, jobId);
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "无法读取创作空间";
  } finally {
    if (request === workspaceRequest) loading.value = false;
  }
}
function applyOutlineResponse(response: { nodes?: OutlineNode[]; progress?: OutlineProgress; version?: number }) {
  outlineNodes.value = Array.isArray(response.nodes) ? response.nodes : [];
  outlineProgress.value = response.progress || {
    total: outlineNodes.value.length,
    done: outlineNodes.value.filter((node) => node.status === "done" || node.status === "locked").length,
    percent: 0,
  };
  if (!response.progress && outlineProgress.value.total) {
    outlineProgress.value.percent = Math.round((outlineProgress.value.done / outlineProgress.value.total) * 10000) / 100;
  }
  const version = Number(response.version);
  if (outlineSaving.value && project.value && Number.isInteger(version) && version >= project.value.version) {
    project.value.version = version;
  }
}
let outlineRequest = 0;
async function loadOutline() {
  if (!project.value) return;
  const request = ++outlineRequest;
  outlineLoading.value = true;
  try {
    const id = project.value.id;
    const response = await api.getOutline(id);
    if (request !== outlineRequest || project.value?.id !== id) return;
    applyOutlineResponse(response);
    if (!response.nodes.length) {
      const templates = await api.outlineTemplates(id);
      if (request === outlineRequest && project.value?.id === id) outlineTemplates.value = templates.items;
    }
  } catch (cause) {
    if (request !== outlineRequest) return;
    outlineNodes.value = [];
    outlineProgress.value = { total: 0, done: 0, percent: 0 };
    error.value = cause instanceof Error ? cause.message : "大纲读取失败";
  } finally {
    if (request === outlineRequest) outlineLoading.value = false;
  }
}
async function changeOutline(change: {node: OutlineNode, order: number} | {templateId: string}) {
  if (!project.value || outlineSaving.value || outlineLoading.value || busy.value || saving.value) return;
  outlineSaving.value = true;
  try {
    const response = "templateId" in change
      ? await api.applyTemplate(project.value, change.templateId)
      : await api.moveOutlineNode(project.value, change.node.id, change.order);
    applyOutlineResponse(response);
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "大纲保存失败";
  } finally { outlineSaving.value = false; }
}
function beginOutlineEdit(node: OutlineNode) {
  outlineEditingId.value = node.id;
  outlineEditingDraft.value = { ...node };
}
function cancelOutlineEdit() {
  outlineEditingId.value = null;
  outlineEditingDraft.value = {};
}
async function saveOutlineNode() {
  if (!project.value || !outlineEditingId.value || !String(outlineEditingDraft.value.title || "").trim() || outlineSaving.value) return;
  outlineSaving.value = true;
  error.value = "";
  try {
    const draft = outlineEditingDraft.value;
    const response = await api.updateOutlineNode(project.value, outlineEditingId.value, {
      title: String(draft.title || "").trim(),
      goal: String(draft.goal || ""),
      conflict: String(draft.conflict || ""),
      turningPoint: String(draft.turningPoint || ""),
      result: String(draft.result || ""),
      informationDelta: String(draft.informationDelta || ""),
      emotion: String(draft.emotion || ""),
      pov: String(draft.pov || ""),
      location: String(draft.location || ""),
      time: String(draft.time || ""),
      endingHook: String(draft.endingHook || ""),
      characters: Array.isArray(draft.characters) ? draft.characters : [],
    });
    applyOutlineResponse(response);
    cancelOutlineEdit();
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "大纲节点保存失败";
  } finally {
    outlineSaving.value = false;
  }
}
async function addOutlineNode() {
  if (!project.value || !outlineNewTitle.value.trim() || outlineSaving.value || outlineLoading.value || busy.value || saving.value) return;
  const required = outlineRequiredParentType[outlineNewType.value];
  if (required && !outlineNewParentId.value) {
    error.value = `新增${outlineNodeTypeLabels[outlineNewType.value]}需要选择上级节点`;
    return;
  }
  outlineSaving.value = true;
  error.value = "";
  try {
    const response = await api.addOutlineNode(project.value, {
      type: outlineNewType.value,
      title: outlineNewTitle.value.trim(),
      parentId: outlineNewParentId.value,
    });
    applyOutlineResponse(response);
    outlineNewTitle.value = "";
    if (outlineNewType.value !== "book") outlineNewParentId.value = null;
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "大纲节点新增失败";
  } finally {
    outlineSaving.value = false;
  }
}
async function deleteOutlineNode(node: OutlineNode) {
  if (!project.value || outlineSaving.value || node.status === "locked") return;
  if (!window.confirm(`确定删除“${node.title}”及其下级节点吗？`)) return;
  outlineSaving.value = true;
  error.value = "";
  try {
    const response = await api.deleteOutlineNode(project.value, node.id);
    applyOutlineResponse(response);
    if (outlineEditingId.value === node.id) cancelOutlineEdit();
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "大纲节点删除失败";
  } finally {
    outlineSaving.value = false;
  }
}
async function updateOutlineStatus(node: OutlineNode, status: OutlineNodeStatus) {
  if (!project.value || outlineSaving.value || node.status === status) return;
  outlineSaving.value = true;
  error.value = "";
  try {
    applyOutlineResponse(await api.setOutlineStatus(project.value, node.id, status));
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "大纲节点状态更新失败";
  } finally {
    outlineSaving.value = false;
  }
}
async function loadMemoryGraph() {
  if (!project.value) return;
  try {
    const id = project.value.id;
    const response = await api.getMemoryGraph(id);
    if (id !== project.value?.id) return;
    const memory = response.memory;
    const storyBible = savedStoryBible.value;
    const bibleCharacters = Array.isArray(storyBible.characters) ? storyBible.characters : [];
    if (!memory.nodes.length && bibleCharacters.length) {
      const characterNodes = bibleCharacters
        .filter((character): character is Record<string, unknown> => Boolean(character && typeof character === "object"))
        .map((character, index) => ({
          id: String(character.id || `character-${index + 1}`),
          type: "character",
          label: String(character.name || "未命名人物"),
          status: "框架角色",
          isProtagonist: index === 0 || String(character.role || character.position || "").includes("主视角"),
          age: character.age as string | number | undefined,
          personality: String(character.personality || character.role || character.growthArc || ""),
          skills: Array.isArray(character.skills) ? character.skills : [],
          knowledge: Array.isArray(character.knowledge) ? character.knowledge : [],
        }));
      const characterIdByName = new Map(characterNodes.map((node) => [node.label, node.id]));
      const bibleRelationships = Array.isArray(storyBible.relationships) ? storyBible.relationships : [];
      const relationshipEdges = bibleRelationships
        .filter((relationship): relationship is Record<string, unknown> => Boolean(relationship && typeof relationship === "object"))
        .map((relationship, index) => {
          const sourceName = String(relationship.fromCharacter || "");
          const targetName = String(relationship.toCharacter || "");
          const history = Array.isArray(relationship.stateHistory) ? relationship.stateHistory : [];
          const latest = history.length && typeof history[history.length - 1] === "object" ? history[history.length - 1] as Record<string, unknown> : null;
          return {
            id: String(relationship.id || `relationship-${index + 1}`),
            source: characterIdByName.get(sourceName) || sourceName,
            target: characterIdByName.get(targetName) || targetName,
            label: String(relationship.type || "关联"),
            status: latest ? String(latest.state || "") : "",
            chapterId: latest?.chapter ? `第${String(latest.chapter)}章` : "大纲设定",
          };
        })
        .filter((edge) => characterNodes.some((node) => node.id === edge.source) && characterNodes.some((node) => node.id === edge.target));
      const protagonist = characterNodes.find((node) => node.isProtagonist) || characterNodes[0];
      memoryGraph.value = {
        ...memory,
        nodes: characterNodes,
        edges: relationshipEdges,
        protagonistId: protagonist?.id || null,
        counts: { ...memory.counts, characters: characterNodes.length, relationships: relationshipEdges.length },
      };
    } else {
      memoryGraph.value = memory;
    }
    if (!selectedMemoryNodeId.value && memoryGraph.value.protagonistId)
      selectedMemoryNodeId.value = memoryGraph.value.protagonistId;
  } catch {
    /* memory view is additive and remains usable with an empty graph */
  }
}
async function loadResearchSources() {
  if (!project.value) return;
  try {
    const id = project.value.id;
    const response = await api.listResearchSources(id);
    if (id === project.value?.id) researchSources.value = response.items || [];
  } catch {
    /* Keep the current project’s last successful list. */
  }
}
function resetResearchDraft() {
  researchQuery.value = "";
  researchTitle.value = "";
  researchUrl.value = "";
  researchPublisher.value = "";
  researchExcerpt.value = "";
  researchFacts.value = "";
  researchConfidence.value = "medium";
}
async function saveResearchSource() {
  if (!project.value || busy.value || saving.value || !researchTitle.value.trim() && !researchUrl.value.trim()) return;
  saving.value = true;
  try {
    const response = await api.createResearchSource(project.value, {
      query: researchQuery.value.trim(),
      title: researchTitle.value.trim(),
      url: researchUrl.value.trim(),
      publisher: researchPublisher.value.trim(),
      excerpt: researchExcerpt.value.trim(),
      facts: researchFacts.value.split("\n").map((item) => item.trim()).filter(Boolean),
      confidence: researchConfidence.value,
      status: "candidate",
      usedBy: [],
    });
    project.value = response.project;
    resetResearchDraft();
    await loadResearchSources();
    await loadMemoryGraph();
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "研究来源保存失败";
  } finally {
    saving.value = false;
  }
}
async function setResearchSourceStatus(source: ResearchSource, status: "confirmed" | "rejected") {
  if (!project.value || busy.value || saving.value) return;
  saving.value = true;
  try {
    const response = await api.updateResearchSource(project.value, { ...source, status });
    project.value = response.project;
    await loadResearchSources();
    await loadMemoryGraph();
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "研究来源状态更新失败";
  } finally {
    saving.value = false;
  }
}
async function saveCreativeBrief() {
  if (!project.value || busy.value || saving.value || !briefDraft.value.trim()) return;
  saving.value = true;
  error.value = "";
  try {
    const response = await api.saveBrief(project.value, {
      ...(project.value.creativeBrief || {}),
      idea: briefDraft.value.trim(),
    });
    project.value = response.project;
    briefDraft.value = String(
      response.project.creativeBrief?.idea || response.project.premise || briefDraft.value,
    );
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "灵感保存失败";
  } finally {
    saving.value = false;
  }
}
function resetChapter(id: string | null) {
  ++chapterRequest;
  chapterLoading.value = false;
  editorScrollTop.value = 0;
  historyOpen.value = false;
  viewedRevision.value = null;
  revisions.value = [];
  selectedRange.value = null;
  qualityReport.value = null;
  composerOpen.value = false;
  confirmDeleteNote.value = null;
  closePopover();
  noteRewriteJob.value = null;
  noteRewriteRunId.value = "";
  rewriteGroup.value = null;
  ttsStarting.value = false;
  stopAudio();
  chapterDetail.value = null;
  editorDraft.value = "";
  pendingStatePatch.value = null;
  statePatchReviewOpen.value = false;
  noteRewriteCandidate.value = null;
  ttsJob.value = null;
  reviewReports.value = [];
  logicReports.value = [];
  selectedChapterId.value = id;
}
function showChapter(chapter: Chapter) {
  if (project.value) sessionStorage.setItem(`novel.chapter.${project.value.id}`, chapter.id);
  chapterDetail.value = chapter;
  editorDraft.value = chapter.content || "";
  restorePendingStatePatch(chapter);
  void loadTTSHistory();
  void loadInspectorData();
}
async function jumpChapter(event: Event) {
  const select = event.target as HTMLSelectElement;
  const id = select.value;
  select.value = selectedChapterId.value || "";
  await loadChapter(id);
}
async function loadChapter(id: string | null) {
  if (!project.value || saving.value || noteRewriteBusy.value || !requireSavedChapter()) return false;
  resetChapter(id);
  if (!id) return true;
  const request = chapterRequest;
  chapterLoading.value = true;
  error.value = "";
  try {
    const response = await api.getChapter(project.value.id, id);
    if (request !== chapterRequest) return false;
    showChapter(response.chapter);
    return true;
  } catch (cause) {
    if (request === chapterRequest) error.value = cause instanceof Error ? cause.message : "无法读取章节";
    return false;
  } finally {
    if (request === chapterRequest) chapterLoading.value = false;
  }
}
function restorePendingStatePatch(chapter: Chapter | null) {
  if (!project.value || !chapter || chapter.status === "locked") {
    pendingStatePatch.value = null;
    return;
  }
  const committedChapterId = String(project.value.storyState?.lastCommittedChapterId || "");
  if (committedChapterId === chapter.id) {
    pendingStatePatch.value = null;
    return;
  }
  const run = [...(project.value.aiRuns || [])].reverse().find((item) =>
    item.task === "chapter" &&
    item.status === "accepted" &&
    String(item.chapterId || "") === chapter.id &&
    item.statePatchCandidate &&
    typeof item.statePatchCandidate === "object",
  );
  const patch = run?.statePatchCandidate as Record<string, unknown> | undefined;
  pendingStatePatch.value = patch && Object.keys(patch).length ? patch : null;
}
async function loadInspectorData() {
  if (!project.value) return;
  try {
    const request = chapterRequest;
    const [runs, reviews, logic] = await Promise.all([
      api.listAIRuns(project.value.id),
      api.listAIReviews(project.value.id, currentChapter.value?.id),
      api.listLogicChecks(project.value.id, currentChapter.value?.id),
    ]);
    if (request !== chapterRequest) return;
    recentRuns.value = (runs.items || []).slice().reverse().slice(0, 5);
    reviewReports.value = reviews.items || [];
    logicReports.value = logic.items || [];
  } catch {
    /* inspector history is optional */
  }
}
async function chooseProject(id: string) {
  mobileMenu.value = false;
  if (id === project.value?.id || busy.value || saving.value || noteRewriteBusy.value || outlineSaving.value || !canLeaveProject()) return;
  await loadWorkspace(id);
}
function captureEditorPosition() {
  editorScrollTop.value = editorEl.value?.scrollTop || 0;
}
async function restoreEditorPosition() {
  await nextTick();
  if (editorEl.value) editorEl.value.scrollTop = editorScrollTop.value;
  syncAnnotationScroll();
}
function syncAnnotationScroll() {
  if (!annotationEl.value || !editorEl.value) return;
  annotationEl.value.scrollTop = editorEl.value.scrollTop;
  annotationEl.value.scrollLeft = editorEl.value.scrollLeft;
}
function positionSelectionToolbar(target: HTMLTextAreaElement) {
  const selection = selectedRange.value;
  if (!selection) return;
  const rects = textRects(selection.start, selection.end);
  const bounds = target.getBoundingClientRect();
  const rect = rects.find(r => r.bottom > bounds.top && r.top < bounds.bottom);
  const toolbar = selectionToolbarEl.value;
  if (!toolbar) return;
  toolbar.hidden = !rect;
  if (!rect) return;
  const width = toolbar.offsetWidth;
  const height = toolbar.offsetHeight;
  const above = rect.top - bounds.top - height - 8;
  const below = rect.bottom - bounds.top + 8;
  selectionToolbarLeft.value = Math.max(6, Math.min(target.clientWidth - width - 6, rect.left - bounds.left - width / 2));
  selectionToolbarTop.value = Math.max(6, Math.min(target.clientHeight - height - 6, above >= 6 ? above : below));
}
function updateSelection(event: Event) {
  const target = event.target as HTMLTextAreaElement;
  if (composerOpen.value || target !== document.activeElement) return;
  const { selectionStart: start, selectionEnd: end } = target;
  if (end <= start || target.readOnly) {
    selectedRange.value = null;
    return;
  }
  selectedRange.value = { start, end, quote: target.value.slice(start, end) };
  nextTick(() => positionSelectionToolbar(target));
}
function dismissSelection(restoreFocus = true) {
  composerOpen.value = false;
  selectedRange.value = null;
  const target = editorEl.value;
  if (!target) return;
  const caret = target.selectionDirection === 'backward' ? target.selectionStart : target.selectionEnd;
  const top = target.scrollTop;
  target.setSelectionRange(caret, caret);
  nextTick(() => {
    if (editorEl.value !== target || composerOpen.value) return;
    if (restoreFocus) target.focus({ preventScroll: true });
    target.scrollTop = top;
    syncAnnotationScroll();
  });
}
function openComposer() {
  if (!requireSavedChapter() || saving.value || busy.value) return;
  if (
    !selectedRange.value ||
    !currentChapter.value ||
    currentChapter.value.status === "locked"
  )
    return;
  error.value = "";
  composerText.value = "";
  closeQualityMenu();
  closePopover();
  composerOpen.value = true;
  nextTick(() => document.getElementById('note-composer-input')?.focus());
}
async function saveNote() {
  if (
    !project.value ||
    !currentChapter.value ||
    currentChapter.value.status === "locked" ||
    !selectedRange.value ||
    !composerText.value.trim()
  )
    return;
  captureEditorPosition();
  error.value = "";
  const range = selectedRange.value;
  const quote = range.quote.trim();
  if (!quote || [...quote].length > 500 || notes.value.length >= 200) {
    error.value = "请选择 1 至 500 字的正文，每章最多保存 200 条批注。";
    return;
  }
  const start = [...editorDraft.value.slice(0, range.start + range.quote.indexOf(quote))].length;
  const next: Note[] = [
    ...notes.value,
    {
      id: `note-${Date.now()}`,
      start,
      end: start + [...quote].length,
      quote,
      text: composerText.value.trim(),
    },
  ];
  saving.value = true;
  try {
    const response = await api.saveNotes(
      project.value,
      currentChapter.value,
      next,
    );
    chapterDetail.value = response.chapter;
    project.value.version += 1;
    dismissSelection();
  } catch (cause) {
    document.getElementById("note-composer-input")?.focus();
    error.value = cause instanceof Error ? cause.message : "批注保存失败";
  } finally {
    saving.value = false;
    await restoreEditorPosition();
  }
}
function closePopover() {
  notePopoverKey.value = null;
  noteEditId.value = null;
}
function togglePopover(event: MouseEvent, anchor: NoteMarker) {
  const marker = event.currentTarget as HTMLElement;
  if (activeMarker.value === anchor) {
    closePopover();
    return;
  }
  const column = marker.closest(".editor-text-column") as HTMLElement | null;
  const columnRect = column?.getBoundingClientRect();
  const markerRect = marker.getBoundingClientRect();
  const width = Math.min(
    360,
    Math.max(240, (columnRect?.width || window.innerWidth) - 24),
  );
  const right = markerRect.right - (columnRect?.left || 0) + 10;
  const left = markerRect.left - (columnRect?.left || 0) - width - 10;
  const maxLeft = (columnRect?.width || width) - width - 12;
  notePopoverLeft.value = right <= maxLeft ? right : left >= 12 ? left : Math.max(12, maxLeft);
  notePopoverTop.value = Math.max(
    12,
    Math.min(markerRect.top - (columnRect?.top || 0) - 10, (columnRect?.height || 360) - 340),
  );
  notePopoverKey.value = anchor.groups[0].key;
  noteEditId.value = null;
}
const modalOpen = computed(() => !!(composerOpen.value || modelSettingsOpen.value || newProjectOpen.value || confirmDeleteNote.value || (statePatchReviewOpen.value && pendingStatePatch.value)));
const qualityMenu = ref<HTMLDetailsElement | null>(null);
function closeQualityMenu() {
  if (qualityMenu.value?.open) qualityMenu.value.open = false;
}
function dismissOutside(event: Event) {
  const target = event.target;
  if (!(target instanceof Element)) return;
  if (event.type === 'pointerdown' && selectedRange.value && !composerOpen.value &&
      !target.closest('#chapter-content, .selection-note-toolbar')) dismissSelection(false);
  if (!target.closest('.revision-history')) historyOpen.value = false;
  if (!qualityMenu.value?.contains(target)) closeQualityMenu();
  if (!target.closest('.editor-note-popover, .editor-note-marker-inline, .modal-backdrop')) closePopover();
}
function onEscape(event: KeyboardEvent) {
  if (event.key !== 'Escape' || event.isComposing) return;
  if (confirmDeleteNote.value) confirmDeleteNote.value = null;
  else if (composerOpen.value) { if (!saving.value) dismissSelection(); }
  else if (modelSettingsOpen.value) modelSettingsOpen.value = false;
  else if (newProjectOpen.value) newProjectOpen.value = false;
  else if (statePatchReviewOpen.value) statePatchReviewOpen.value = false;
  else if (qualityMenu.value?.open) {
    closeQualityMenu();
    qualityMenu.value.querySelector('summary')?.focus();
  } else if (historyOpen.value) historyOpen.value = false;
  else if (notePopoverKey.value) closePopover();
  else if (selectedRange.value) dismissSelection();
}
function beginEdit(note: Note) {
  if (currentChapter.value?.status === "locked" || saving.value || busy.value || noteRewriteBusy.value) return;
  noteEditId.value = note.id;
  noteEditText.value = note.text;
}

function syncProjectVersionFromRun(run: { projectVersion?: number } | null | undefined) {
  if (!project.value) return;
  const generatedVersion = Number(run?.projectVersion);
  if (Number.isInteger(generatedVersion) && generatedVersion >= project.value.version) {
    project.value.version = generatedVersion;
  }
}

async function requestNoteRewrite() {
  if (!requireSavedChapter()) return;
  if (
    !project.value ||
    !currentChapter.value ||
    currentChapter.value.status === "locked" ||
    !activeGroup.value || saving.value || busy.value ||
    noteRewriteBusy.value
  ) return;
  rewriteGroup.value = activeGroup.value.key;
  noteRewriteBusy.value = true;
  noteRewriteJob.value = null;
  noteRewriteCandidate.value = null;
  noteRewriteRunId.value = "";
  error.value = "";
  try {
    const response = await api.startNoteRewrite(project.value, {
      provider: selectedProvider.value,
      model: selectedModel.value,
      effort: selectedEffort.value,
      chapterId: currentChapter.value.id,
      instruction: "请根据这一段的全部批注做最小必要修改。",
      options: {
        start: [...editorDraft.value.slice(0, activeGroup.value.start)].length,
        end: [...editorDraft.value.slice(0, activeGroup.value.end)].length,
      },
    });
    if ("job" in response && response.job?.id) {
      noteRewriteJob.value = response.job;
      await waitForNoteRewriteJob(response.job.id);
    } else {
      const envelope = response as AICandidateEnvelope;
      noteRewriteCandidate.value = envelope.candidate;
      noteRewriteRunId.value = envelope.run.id;
      syncProjectVersionFromRun(envelope.run);
    }
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "AI 批注修改失败";
  } finally {
    noteRewriteBusy.value = false;
  }
}
async function waitForNoteRewriteJob(jobId: string, startedAt = Date.now()): Promise<void> {
  if (Date.now() - startedAt >= AI_JOB_MAX_WAIT_MS) throw new Error("批注修改等待超时，请稍后查看生成记录。");
  if (!project.value) return;
  const response = await api.getAIJob(project.value.id, jobId);
  noteRewriteJob.value = response.job;
  if (response.job.status === "completed") {
    const result = (response.job as AIJob & { result?: AICandidateEnvelope }).result;
    noteRewriteCandidate.value = result?.candidate || null;
    noteRewriteRunId.value = result?.run?.id || "";
    syncProjectVersionFromRun(result?.run);
    return;
  }
  if (response.job.status === "failed") {
    await syncFailedRuns();
    throw new Error(response.job.message || "AI 批注修改失败");
  }
  await new Promise<void>((resolve) => window.setTimeout(resolve, 1000));
  return waitForNoteRewriteJob(jobId, startedAt);
}
async function acceptNoteRewrite() {
  if (!requireSavedChapter()) return;
  if (
    !project.value ||
    !currentChapter.value ||
    currentChapter.value.status === "locked" ||
    !noteRewriteCandidate.value || rewriteGroup.value !== activeGroup.value?.key || saving.value || busy.value || noteRewriteBusy.value
  ) return;
  noteRewriteBusy.value = true;
  captureEditorPosition();
  try {
    const envelope = {
      task: "note_rewrite",
      run: { id: noteRewriteRunId.value },
      candidate: noteRewriteCandidate.value,
    } as AICandidateEnvelope;
    const response = await api.acceptAI(project.value, envelope);
    project.value = response.project;
    if (response.chapter) {
      const scrollTop = editorScrollTop.value;
      resetChapter(response.chapter.id);
      showChapter(response.chapter);
      editorScrollTop.value = scrollTop;
    }
    noteRewriteCandidate.value = null;
    noteRewriteJob.value = null;
    closePopover();
    await restoreEditorPosition();
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "替换正文失败";
  } finally {
    noteRewriteBusy.value = false;
  }
}
async function saveNoteEdit(note: Note) {
  if (
    !project.value ||
    !currentChapter.value ||
    currentChapter.value.status === "locked" ||
    !noteEditText.value.trim()
  )
    return;
  captureEditorPosition();
  const next = notes.value.map((item) =>
    item.id === note.id ? { ...item, text: noteEditText.value.trim() } : item,
  );
  saving.value = true;
  try {
    const response = await api.saveNotes(
      project.value,
      currentChapter.value,
      next,
    );
    chapterDetail.value = response.chapter;
    project.value.version += 1;
    noteEditId.value = null;
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "批注修改失败";
  } finally {
    saving.value = false;
    await restoreEditorPosition();
  }
}
function requestRemoveNote(note: Note) {
  if (!saving.value && currentChapter.value?.status !== "locked")
    confirmDeleteNote.value = note;
}
function removeNote(note: Note) {
  requestRemoveNote(note);
}
async function confirmRemoveNote() {
  const note = confirmDeleteNote.value;
  if (
    !note ||
    !project.value ||
    !currentChapter.value ||
    currentChapter.value.status === "locked"
  ) return;
  confirmDeleteNote.value = null;
  captureEditorPosition();
  saving.value = true;
  try {
    const response = await api.saveNotes(
      project.value,
      currentChapter.value,
      notes.value.filter((item) => item.id !== note.id),
    );
    chapterDetail.value = response.chapter;
    project.value.version += 1;
    closePopover();
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "批注删除失败";
  } finally {
    saving.value = false;
    await restoreEditorPosition();
  }
}
async function runQualityCheck() {
  if (!requireSavedChapter()) return;
  if (!project.value || !currentChapter.value || saving.value || busy.value || noteRewriteBusy.value) return;
  busy.value = true;
  error.value = "";
  try {
    const response = await api.qualityCheck(
      project.value.id,
      currentChapter.value.id,
    );
    project.value.version += 1;
    qualityReport.value = response.report;
    await loadInspectorData();
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "一致性检查失败";
  } finally {
    busy.value = false;
  }
}
async function runReview() {
  await submitAI("review");
  await loadInspectorData();
}
async function runLogicCheck() {
  await submitAI("logic_check");
  await loadInspectorData();
}
async function saveChapter() {
  if (saving.value || busy.value || noteRewriteBusy.value || viewedRevision.value !== null || !dirtyChapter.value) return;
  error.value = "";
  if (
    !project.value ||
    !currentChapter.value ||
    currentChapter.value.status === "locked" ||
    !editorDraft.value.trim()
  )
    return;
  captureEditorPosition();
  saving.value = true;
  try {
    const response = await api.saveRevision(
      project.value,
      currentChapter.value,
      editorDraft.value,
    );
    chapterDetail.value = response.chapter;
    const item = project.value.chapters.find(chapter => chapter.id === response.chapter.id);
    if (item) Object.assign(item, {wordCount: response.chapter.wordCount, currentRevision: response.chapter.currentRevision, revisionCount: response.chapter.revisionCount});
    revisions.value = [];
    noteRewriteCandidate.value = null;
    historyOpen.value = false;
    qualityReport.value = null;
    selectedRange.value = null;
    closePopover();
    project.value.version += 1;
    ++chapterRequest;
    ttsStarting.value = false;
    stopAudio();
    ttsJob.value = null;
    viewedRevision.value = null;
    await restoreEditorPosition();
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "正文保存失败";
  } finally {
    saving.value = false;
  }
}
async function toggleLock() {
  if (!requireSavedChapter()) return;
  if (!project.value || !currentChapter.value || saving.value) return;
  if (currentChapter.value.status !== "locked" && pendingStatePatch.value) {
    statePatchReviewOpen.value = true;
    return;
  }
  await commitLock(null);
}
async function commitLock(statePatch: Record<string, unknown> | null) {
  if (!project.value || !currentChapter.value || saving.value) return;
  saving.value = true;
  try {
    const response = await api.lockChapter(project.value, currentChapter.value, statePatch);
    if (response.chapter.snapshot?.stateAfter) project.value.storyState = response.chapter.snapshot.stateAfter;
    chapterDetail.value = response.chapter;
    const item = project.value.chapters.find(
      (chapter) => chapter.id === response.chapter.id,
    );
    if (item) item.status = response.chapter.status;
    project.value.version += 1;
    pendingStatePatch.value = null;
    statePatchReviewOpen.value = false;
    await loadMemoryGraph();
    if (response.chapter.status === "locked") {
      closePopover();
      composerOpen.value = false;
      selectedRange.value = null;
      noteRewriteCandidate.value = null;
      noteRewriteJob.value = null;
    }
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "锁稿操作失败";
  } finally {
    saving.value = false;
  }
}
async function confirmStatePatchAndLock() {
  await commitLock(pendingStatePatch.value);
}
async function loadRevisions() {
  if (!project.value || !currentChapter.value || saving.value || busy.value || noteRewriteBusy.value) return;
  historyOpen.value = !historyOpen.value;
  if (!historyOpen.value || revisions.value.length) return;
  const request = chapterRequest;
  try {
    const response = await api.listRevisions(project.value.id, currentChapter.value.id);
    if (request === chapterRequest) revisions.value = response.items || [];
  } catch (cause) {
    if (request !== chapterRequest) return;
    historyOpen.value = false;
    error.value = cause instanceof Error ? cause.message : "读取历史版本失败";
  }
}
function viewRevision(revision: Revision) {
  if (viewedRevision.value === null) captureEditorPosition();
  stopAudio();
  viewedRevision.value = revision.number;
  historyOpen.value = false;
  selectedRange.value = null;
  closePopover();
  void nextTick(() => {
    if (editorEl.value) editorEl.value.scrollTop = 0;
    syncAnnotationScroll();
  });
}
function returnCurrentRevision() {
  viewedRevision.value = null;
  historyOpen.value = false;
  void restoreEditorPosition();
}
function discardDraft() {
  if (!window.confirm("确定放弃未保存的正文修改，恢复到上一次保存的版本吗？")) return;
  editorDraft.value = currentChapter.value?.content || "";
  selectedRange.value = null;
  error.value = "";
}
async function loadProviders() {
  try {
    const response = await api.getProviders();
    providers.value = response.items || [];
    const active =
      providers.value.find((item) => item.id === selectedProvider.value) ||
      providers.value[0];
    if (active) {
      selectedProvider.value = active.id;
      selectedModel.value = active.models?.includes(selectedModel.value)
        ? selectedModel.value
        : active.defaultModel || active.models?.[0] || "";
      selectedEffort.value = active.efforts?.includes(selectedEffort.value)
        ? selectedEffort.value
        : active.defaultEffort || active.efforts?.[0] || "";
      persistSettings();
    }
  } catch {
    /* optional */
  }
}
function selectProvider(id: string) {
  selectedProvider.value = id;
  const provider = providers.value.find((item) => item.id === id);
  selectedModel.value = provider?.defaultModel || provider?.models?.[0] || "";
  selectedEffort.value =
    provider?.defaultEffort || provider?.efforts?.[0] || "";
  persistSettings();
}

function friendlyAIError(cause: unknown): string {
  const message = cause instanceof Error ? cause.message : String(cause || "");
  const normalized = message.toLowerCase();
  if (!message || normalized.includes("failed to fetch") || normalized.includes("networkerror")) {
    return "AI 服务暂时不可用，请检查中转服务连接后重试。";
  }
  if (normalized.includes("timeout") || normalized.includes("timed out")) {
    return "AI 生成超时，请稍后查看任务状态或重新生成。";
  }
  if (normalized.includes("ai_insufficient_balance") || normalized.includes("insufficient account balance")) {
    return "当前 AI 渠道余额不足，请补充余额或切换其他渠道。";
  }
  if (normalized.includes("ai_output_json_required") || normalized.includes("json_required")) {
    return "模型返回格式不符合要求，请重试或切换模型。";
  }
  if (normalized.includes("ai_runtime_dependency_missing") || normalized.includes("bubblewrap")) {
    return "当前 Codex 运行环境缺少必要依赖，请切换其他渠道或修复运行环境。";
  }
  return message.length > 240 ? `${message.slice(0, 237)}…` : message;
}

function readAIEvent(event: Event): Record<string, unknown> {
  try {
    const raw = (event as MessageEvent).data;
    const value = JSON.parse(typeof raw === "string" ? raw : "{}");
    return value && typeof value === "object" ? (value as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}

async function submitAI(
  task: "enrich" | "outline" | "chapter" | "review" | "logic_check",
  append = false,
) {
  if (!requireSavedChapter() || saving.value || noteRewriteBusy.value || chapterLoading.value || outlineSaving.value) return;
  if (dirtyBrief.value) {
    error.value = "请先在灵感入口保存修改，再让 AI 使用新设定。";
    return;
  }
  if (candidate.value) {
    error.value = "请先接受或放弃当前候选稿。";
    return;
  }
  if (
    !project.value ||
    busy.value ||
    (task === "chapter" && !append && currentChapter.value?.status === "locked")
  ) return;
  busy.value = true;
  error.value = "";
  aiJob.value = null;
  const payload: Record<string, unknown> = {
    task,
    provider: selectedProvider.value,
    model: selectedModel.value,
    effort: selectedEffort.value,
    instruction: [
      task === "outline" ? `计划分为${outlineVolumes.value}卷，每卷约${chaptersPerVolume.value}章。` : "",
      append ? `请衔接已有故事，写第${project.value.chapters.length + 1}章。` : "",
      aiInstruction.value.trim(),
    ].filter(Boolean).join("\n"),
    chapterId:
      !append && (task === "chapter" || task === "review" || task === "logic_check")
        ? currentChapter.value?.id
        : null,
  };
  try {
    const response = await api.startAI(project.value, payload);
    if ("job" in response && response.job?.id) {
      aiJob.value = response.job;
      localStorage.setItem(jobKey(project.value.id), response.job.id);
      await waitForAIJob(response.job.id);
    } else {
      candidate.value = response as AICandidateEnvelope;
      syncProjectVersionFromRun(candidate.value.run);
    }
  } catch (cause) {
    const message = friendlyAIError(cause) || "AI 任务启动失败，请稍后重试。";
    if (aiJob.value) {
      aiJob.value = { ...aiJob.value, status: "failed", message };
    }
    error.value = message;
  } finally {
    busy.value = false;
  }
}
function jobKey(id: string) { return `ai-novel-studio.pending-job.${id}`; }
async function resumeAI(id: string, jobId: string) {
  busy.value = true;
  try {
    await waitForAIJob(jobId);
  } catch (cause) {
    error.value = friendlyAIError(cause) || "请从最近生成里重新查看候选稿。";
    if (aiJob.value?.status === "failed" || String(cause).includes("404")) localStorage.removeItem(jobKey(id));
  } finally {
    busy.value = false;
  }
}
async function recoverCandidate(runId: string) {
  if (!project.value || busy.value || saving.value || candidate.value || !requireSavedChapter()) return;
  busy.value = true;
  try {
    const recovered = await api.pendingCandidate(project.value.id, runId);
    if (recovered.run.chapterId && recovered.run.chapterId !== currentChapter.value?.id) {
      if (!await loadChapter(recovered.run.chapterId)) return;
    }
    candidate.value = recovered;
  } catch {
    error.value = "这份候选稿已处理或没有留存，请刷新查看记录。";
  } finally { busy.value = false; }
}
async function finishAIJob(response: {job: AIJob}): Promise<void> {
  if (!project.value) return;
  const result = (response.job as AIJob & { result?: AICandidateEnvelope })
    .result;
  if (response.job.status === "completed" && result) {
    const previous = project.value.aiRuns?.find((run) => run.id === result.run.id);
    if (previous && previous.status !== "completed") {
      localStorage.removeItem(jobKey(project.value.id));
      return;
    }
    if (result.run.chapterId && result.run.chapterId !== currentChapter.value?.id) {
      if (!await loadChapter(result.run.chapterId)) return;
    }
    candidate.value = result;
    syncProjectVersionFromRun(result.run);
    void loadInspectorData();
  } else if (response.job.status === "completed") {
    throw new Error("AI 服务已完成，但没有返回候选内容，请重试。");
  }
}
async function syncFailedRuns() {
  // Failed attempts increment the project version. Never skip a human revision.
  const target = project.value;
  if (!target) return;
  try {
    const {items} = await api.listAIRuns(target.id);
    if (project.value !== target) return;
    for (const run of items) {
      if (run.status === "failed" && run.projectVersion === target.version + 1) target.version++;
    }
    recentRuns.value = items.slice(-5).reverse();
  } catch { /* Preserve the original task error. */ }
}
async function pollAI(jobId: string, startedAt = Date.now()): Promise<void> {
  if (!project.value) return;
  if (Date.now() - startedAt >= AI_JOB_MAX_WAIT_MS) {
    throw new Error("AI 任务等待超时，请稍后查看任务记录或重新生成。");
  }
  const response = await api.getAIJob(project.value.id, jobId);
  aiJob.value = response.job;
  if (response.job.status === "completed") {
    await finishAIJob(response);
    return;
  }
  if (response.job.status === "failed") {
    localStorage.removeItem(jobKey(project.value.id));
    await syncFailedRuns();
    throw new Error(response.job.message || "AI 任务失败");
  }
  await new Promise<void>((resolve) => {
    aiPollTimer = window.setTimeout(resolve, 1000);
  });
  return pollAI(jobId, startedAt);
}
async function waitForAIJob(jobId: string): Promise<void> {
  // Polling is deliberately the authoritative completion path. The SSE
  // stream can remain open when a reverse proxy drops its terminal event,
  // which would otherwise leave the editor stuck in the busy state. The job
  // endpoint still returns stage/preview fields, so the UI keeps live progress
  // while guaranteeing that completed and failed jobs release the controls.
  return pollAI(jobId);
}
async function acceptCandidate() {
  if (!requireSavedChapter() || busy.value || saving.value || outlineSaving.value || noteRewriteBusy.value) return;
  if (candidate.value?.task === "enrich" && dirtyBrief.value) {
    error.value = "请先保存灵感，避免覆盖未保存的修改。";
    return;
  }
  if (
    !project.value ||
    !candidate.value ||
    (currentChapter.value?.status === "locked" &&
      ["chapter", "note_rewrite"].includes(candidate.value.task) &&
      candidate.value.run.chapterId === currentChapter.value.id)
  ) return;
  busy.value = true;
  try {
    const acceptedTask = candidate.value.task;
    const response = await api.acceptAI(project.value, candidate.value);
    const acceptedStatePatch = response.run?.statePatchCandidate;
    project.value = response.project;
    localStorage.removeItem(jobKey(response.project.id));
    candidate.value = null;
    if (acceptedTask === "enrich") briefDraft.value = String(response.project.creativeBrief?.idea || response.project.premise || "");
    if (acceptedTask === "outline") void loadOutline();
    if (response.chapter) {
      resetChapter(response.chapter.id);
      showChapter(response.chapter);
      if (acceptedStatePatch && Object.keys(acceptedStatePatch).length) pendingStatePatch.value = acceptedStatePatch;
    } else if (acceptedTask === "outline") {
      void loadMemoryGraph();
    }
    selectedStep.value = acceptedTask === "outline" ? "outline" : acceptedTask === "enrich" ? "enrich" : "chapters";
    if (!response.chapter) void loadInspectorData();
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "候选稿确认失败";
  } finally {
    busy.value = false;
  }
}
async function rejectCandidate() {
  if (!project.value || !candidate.value || busy.value || saving.value || noteRewriteBusy.value || outlineSaving.value) return;
  busy.value = true;
  try {
    const response = await api.rejectAI(project.value, candidate.value);
    project.value = response.project;
    localStorage.removeItem(jobKey(response.project.id));
    candidate.value = null;
    void loadInspectorData();
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "候选稿放弃失败";
  } finally {
    busy.value = false;
  }
}
const ttsPlaying = ref(false);
const ttsPending = computed(() => ["queued", "running"].includes(ttsJob.value?.status || ""));
const ttsReady = computed(() => ttsJob.value?.status === "completed" &&
  ttsJob.value.sourceRevision === currentChapter.value?.currentRevision &&
  !!ttsJob.value.manifest?.segments?.some(item => item.audioUrl));
async function loadTTSHistory() {
  if (!project.value || !currentChapter.value) return;
  const request = chapterRequest;
  try {
    const response = await api.listTTS(project.value.id, currentChapter.value.id);
    if (request !== chapterRequest || ttsJob.value || ttsStarting.value) return;
    ttsJob.value = response.items.find(item => item.sourceRevision === currentChapter.value?.currentRevision) || null;
    if (ttsPending.value && ttsJob.value) await pollTTS(ttsJob.value.id, request);
  } catch {
    if (request === chapterRequest && !ttsStarting.value) ttsJob.value = null;
  }
}
async function loadTTSVoices() {
  try {
    const response = await api.getTTSVoices();
    ttsVoices.value = response.items || [];
    if (!ttsVoice.value)
      ttsVoice.value = response.defaultVoice || ttsVoices.value[0]?.id || "";
  } catch {
    /* optional */
  }
}
const ttsStarting = ref(false);
async function startTTS() {
  if (!project.value || !currentChapter.value || busy.value || saving.value || ttsPending.value ||
      ttsStarting.value || !requireSavedChapter()) return;
  const request = chapterRequest;
  stopAudio();
  error.value = "";
  ttsStarting.value = true;
  try {
    const response = await api.startTTS(project.value, currentChapter.value, ttsVoice.value);
    if (request !== chapterRequest) return;
    ttsJob.value = response.job;
    await pollTTS(response.job.id, request);
  } catch (cause) {
    if (request === chapterRequest) {
      ttsJob.value = null;
      error.value = cause instanceof Error ? cause.message : "语音生成失败";
    }
  } finally {
    if (request === chapterRequest) ttsStarting.value = false;
  }
}
async function pollTTS(jobId: string, request: number): Promise<void> {
  while (project.value && currentChapter.value && request === chapterRequest && ttsJob.value?.id === jobId) {
    const response = await api.getTTSJob(project.value.id, currentChapter.value.id, jobId);
    if (request !== chapterRequest || ttsJob.value?.id !== jobId) return;
    ttsJob.value = response.job;
    if (!ttsPending.value) return;
    await new Promise<void>(resolve => { ttsPollTimer = window.setTimeout(resolve, 1500); });
  }
}
function stopAudio() {
  const audio = ttsAudio.value;
  if (audio) {
    audio.onended = null;
    audio.onerror = null;
    audio.pause();
    audio.removeAttribute("src");
    audio.load();
  }
  ttsPlaying.value = false;
  ttsAudio.value = null;
}
function playTTS() {
  if (ttsPlaying.value) { stopAudio(); return; }
  if (!ttsReady.value || !requireSavedChapter()) return;
  const segments = ttsJob.value?.manifest?.segments?.filter(item => item.audioUrl) || [];
  const audio = new Audio();
  ttsAudio.value = audio;
  let index = 0;
  function failed() {
    if (ttsAudio.value !== audio) return;
    stopAudio();
    error.value = "音频播放失败，请重新生成朗读。";
  }
  function next() {
    if (ttsAudio.value !== audio) return;
    const url = segments[index++]?.audioUrl;
    if (!url) { stopAudio(); return; }
    audio.src = url;
    ttsPlaying.value = true;
    void audio.play().catch(failed);
  }
  audio.onended = next;
  audio.onerror = failed;
  next();
}
async function createProject() {
  if (busy.value || saving.value || outlineSaving.value || noteRewriteBusy.value || !canLeaveProject()) return;
  if (!newProjectTitle.value.trim() || !newProjectPremise.value.trim()) return;
  error.value = "";
  busy.value = true;
  try {
    const response = await api.createProject({
      title: newProjectTitle.value.trim(),
      premise: newProjectPremise.value.trim(),
      targetWords: newProjectTargetWords.value,
      genre: newProjectGenre.value,
      tone: newProjectTone.value.trim(),
      subtypes: newProjectSubtypes.value.join("、"),
      creativeType: ({ webnovel: "网络小说", traditional: "传统小说", "light-novel": "轻小说", custom: "自定义" } as Record<string, string>)[newProjectCreativeType.value] || newProjectCreativeType.value,
      pacing: ({ "": "未限定", slow: "慢热", normal: "正常", fast: "快节奏", "high-hook": "高频爽点" } as Record<string, string>)[newProjectPacing.value] || newProjectPacing.value,
      viewpoint: newProjectViewpoint.value,
      chapterTargetWords: newProjectChapterTargetWords.value,
      aiMode: ({ guided: "引导式：AI 提案，逐步确认", collaborative: "协作式：共同补充和写作", automatic: "自动规划：AI 规划后人工确认", "deep-custom": "深度自定义：每步手动控制" } as Record<string, string>)[newProjectAiMode.value] || newProjectAiMode.value,
      povRule: ({ "no-switch": "不允许切换", "limited-switch": "允许少量切换", "multi-pov": "多 POV" } as Record<string, string>)[newProjectPovRule.value] || newProjectPovRule.value,
      languageStyle: newProjectLanguageStyle.value,
      customRequirements: newProjectCustomRequirements.value.trim(),
    });
    newProjectOpen.value = false;
    mobileMenu.value = false;
    selectedStep.value = "idea";
    focusMode.value = false;
    localStorage.setItem("ai-novel-studio.focus-mode", "false");
    newProjectTitle.value = "";
    newProjectPremise.value = "";
    newProjectGenre.value = "";
    newProjectTone.value = "";
    newProjectSubtypes.value = [];
    newProjectCreativeType.value = "webnovel";
    newProjectPacing.value = "normal";
    newProjectViewpoint.value = "第三人称限知";
    newProjectTargetWords.value = 100000;
    newProjectChapterTargetWords.value = 3000;
    newProjectAiMode.value = "guided";
    newProjectPovRule.value = "no-switch";
    newProjectLanguageStyle.value = "现代中文";
    newProjectCustomRequirements.value = "";
    await loadWorkspace(response.project.id);
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "创建项目失败";
  } finally {
    busy.value = false;
  }
}
function onEditorScroll() {
  if (viewedRevision.value === null) captureEditorPosition();
  syncAnnotationScroll();
  if (selectedRange.value && editorEl.value)
    positionSelectionToolbar(editorEl.value);
}
onMounted(async () => {
  applyTheme(theme.value);
  window.addEventListener("beforeunload", warnUnsaved);
  document.addEventListener("pointerdown", dismissOutside, true);
  document.addEventListener("click", dismissOutside, true);
  document.addEventListener("keydown", onEscape);
  document.fonts.addEventListener("loadingdone", layoutAnnotations);
  await Promise.all([loadProviders(), loadTTSVoices(), loadWorkspace()]);
});
onBeforeUnmount(() => {
  memoryResizeObserver?.disconnect();
  memoryResizeObserver = null;
  window.removeEventListener("beforeunload", warnUnsaved);
  stopAudio();
  document.removeEventListener("pointerdown", dismissOutside, true);
  document.removeEventListener("click", dismissOutside, true);
  document.removeEventListener("keydown", onEscape);
  document.fonts.removeEventListener("loadingdone", layoutAnnotations);
  if (aiPollTimer) clearTimeout(aiPollTimer);
  if (ttsPollTimer) clearTimeout(ttsPollTimer);
});
</script>

<template>
  <div
    class="app-shell"
    id="app-shell"
    :class="{
      'is-sidebar-collapsed': sidebarCollapsed,
      'is-focus-mode': focusMode,
    }"
  >
    <button v-if="mobileMenu" class="project-shade" type="button" aria-label="关闭项目导航" @click="mobileMenu = false"></button>
    <aside class="sidebar" :inert="modalOpen" id="projects" :class="{ 'is-open': mobileMenu }" aria-label="项目导航" @keydown.esc="mobileMenu = false">
      <button class="button button-secondary mobile-projects" type="button" @click="mobileMenu = false">返回创作空间</button>
      <div class="brand-lockup">
        <div class="brand-mark" aria-hidden="true">N</div>
        <div class="brand-copy">
          <p class="eyebrow">LOCAL WRITING ROOM</p>
          <h1>AI Novel Studio</h1>
        </div>
      </div>
      <button
        class="button button-secondary sidebar-collapse-button"
        type="button"
        :aria-expanded="!sidebarCollapsed"
        :aria-label="sidebarCollapsed ? '展开项目导航' : '收起项目导航'"
        @click="toggleSidebar"
      >
        <span class="sidebar-collapse-icon" aria-hidden="true">{{
          sidebarCollapsed ? "›" : "‹"
        }}</span
        ><span class="button-label">{{
          sidebarCollapsed ? "展开导航" : "收起导航"
        }}</span></button
      ><button
        class="button button-primary button-full"
        type="button"
        aria-label="新建小说项目"
        @click="newProjectOpen = true"
      >
        <span class="button-icon">＋</span
        ><span class="button-label">新建小说项目</span>
      </button>
      <div class="sidebar-section">
        <div class="section-label-row">
          <span class="section-label">我的项目</span
          ><span class="count-badge">{{ projects.length }}</span>
        </div>
        <label class="search-field" for="project-search"
          ><span class="sr-only">搜索项目</span
          ><input
            id="project-search"
            v-model="projectSearch"
            type="search"
            placeholder="搜索项目"
            autocomplete="off"
        /></label>
        <div class="project-list" role="list">
          <button
            v-for="item in filteredProjects"
            :key="item.id"
            class="project-item"
            :class="{ 'is-active': project?.id === item.id }"
            type="button"
            @click="chooseProject(item.id)"
          >
            <span class="project-item-marker" aria-hidden="true"></span
              ><span
                ><span class="project-item-title">{{ item.title }}</span
              ><span class="project-item-meta"
                >{{ projectMeta(item) }}</span
              ></span
            >
          </button>
          <p v-if="!filteredProjects.length" class="project-list-empty">
            没有匹配的项目
          </p>
        </div>
      </div>
      <div class="sidebar-footer">
        <div class="local-status">
          <span class="status-dot status-dot-live" aria-hidden="true"></span
          ><span>项目数据</span>
        </div>
        <p>正文和灵感修改后，请点击保存。</p>
        <div class="sidebar-footer-actions">
          <button
            class="button button-quiet button-small"
            type="button"
            @click="toggleTheme"
          >
            {{ theme === "dark" ? "浅色" : "深色" }}</button
          ><button
            class="button button-quiet button-small"
            type="button"
            @click="toggleFocusMode"
          >
            {{ focusMode ? "退出专注" : "专注模式" }}</button
          ><a
            class="button button-quiet button-small"
            :href="exportUrl"
            title="导出 ZIP 备份"
            aria-label="导出当前项目 ZIP 备份"
            >导出备份</a
          >
        </div>
      </div>
    </aside>
    <main class="main-shell" :inert="modalOpen">
      <header class="topbar">
        <div class="topbar-leading">
          <button v-if="!focusMode" class="button button-secondary mobile-projects" type="button" :aria-expanded="mobileMenu" aria-controls="projects" @click="mobileMenu = true">项目</button>
          <div class="breadcrumb">
            <span>创作空间</span><span aria-hidden="true">/</span
            ><strong>{{ project?.title || "正在载入…" }}</strong>
          </div>
          <div class="route-identity route-identity-vue" aria-label="当前页面版本">
            <span class="route-identity-dot" aria-hidden="true"></span>
            <strong>新版</strong>
          </div>
          <div v-if="project" class="workspace-meta" aria-label="项目保存状态">
            <span class="version-label">版本 {{ project.version || 1 }}</span>
            <span class="save-label" role="status" :class="{ 'is-saving': dirtyChapter || hasProjectDraft || saving || outlineSaving }">{{ saving || outlineSaving ? '保存中…' : dirtyChapter || hasProjectDraft ? '未保存' : '已保存' }}</span>
          </div>
        </div>
        <div class="topbar-actions">
          <button class="button button-secondary focus-mode-toggle" type="button" :class="{ 'is-active': focusMode }" :aria-pressed="focusMode" :title="focusMode ? '退出专注' : '进入专注写作'" @click="toggleFocusMode"><span class="focus-mode-icon" aria-hidden="true">↗</span><span>{{ focusMode ? "退出专注" : "专注" }}</span></button>
          <button class="icon-button theme-toggle" type="button" :aria-label="theme === 'dark' ? '切换到浅色模式' : '切换到暗夜模式'" :title="theme === 'dark' ? '切换到浅色模式' : '切换到暗夜模式'" @click="toggleTheme"><span class="theme-toggle-icon" aria-hidden="true">{{ theme === 'dark' ? '☀' : '☾' }}</span></button>
          <div class="provider-picker"><label for="provider-select">生成引擎</label>
            <select id="provider-select" :value="selectedProvider" @change="selectProvider(($event.target as HTMLSelectElement).value)"><option v-for="provider in providers" :key="provider.id" :value="provider.id">{{ provider.label || provider.id }}</option></select>
          </div>
          <span class="health-chip" :class="{ 'is-live': providers.length && activeProvider?.available !== false }">{{
            activeProvider?.available === false ? "不可用" : providers.length ? "已就绪" : "未连接"
          }}</span
          ><button
            class="button button-secondary"
            type="button"
            @click="modelSettingsOpen = true"
          >
            模型设置
          </button>
          <div class="publication-export-actions" role="group" aria-label="正文导出">
            <a
              class="button button-secondary publication-export-button"
              :href="markdownExportUrl"
              title="导出 Markdown 正文"
              aria-label="导出当前项目 Markdown 正文"
              >Markdown</a
            >
            <a
              class="button button-secondary publication-export-button"
              :href="textExportUrl"
              title="导出 TXT 正文"
              aria-label="导出当前项目 TXT 正文"
              >TXT</a
            >
            <a
              class="button button-secondary publication-export-button"
              :href="exportUrl"
              title="导出 ZIP 备份"
              aria-label="导出当前项目 ZIP 备份"
              >ZIP 备份</a
            >
          </div>
        </div>
      </header>
      <div v-if="error" class="vue-migration-notice" role="alert">
        {{ error }}
        <button
          v-if="project"
          type="button"
          class="button button-quiet button-small"
          @click="error = ''"
        >
          关闭
        </button>
      </div>
      <section v-if="loading" class="loading-state">
        <p class="eyebrow">LOADING WORKSPACE</p>
        <h2>正在载入创作空间</h2>
      </section>
      <section v-else-if="!project && error" class="empty-state">
        <button class="button button-primary" type="button" @click="loadWorkspace()">重新加载创作空间</button>
      </section>
      <section v-else-if="!project" class="empty-state">
        <h2>还没有小说项目</h2>
        <button
          class="button button-primary"
          type="button"
          @click="newProjectOpen = true"
        >
          创建第一个项目
        </button>
      </section>
      <section v-else class="workspace">
        <div v-if="busy && aiJob && ['running', 'queued'].includes(aiJob.status)" class="job-progress" role="status">{{ aiJob.message || '正在生成候选稿…' }}</div>
        <nav class="stepper" aria-label="小说创作步骤">
          <button
            v-for="step in [
              { id: 'idea', title: '灵感入口' },
              { id: 'enrich', title: '丰富小说' },
              { id: 'outline', title: '大纲与世界观' },
              { id: 'memory', title: '故事记忆' },
              { id: 'chapters', title: '章节生成' },
            ]"
            :key="step.id"
            class="step-button"
            :class="{ 'is-active': selectedStep === step.id }"
            type="button"
            @click="selectedStep = step.id as Step"
          >
            <span class="step-number">{{
              String(
                ["idea", "enrich", "outline", "memory", "chapters"].indexOf(step.id) + 1,
              ).padStart(2, "0")
            }}</span
            ><span
              ><strong>{{ step.title }}</strong></span
            >
          </button>
        </nav>
        <div v-if="selectedStep !== 'chapters'" class="workspace-grid section-workspace-grid">
          <section class="canvas-panel section-stage">
            <template v-if="selectedStep === 'idea'">
              <article class="surface-card section-hero">
                <div>
                  <p class="eyebrow">01 · THE SEED</p>
                  <h3>把还没成形的想法，放到桌面上。</h3>
                  <p class="lead-copy">这里保存的是作者的原始意图。你可以先写一个画面、一种情绪，或者一句“不知道会发生什么”的设想。下一步的 AI 只负责提出可能性。</p>
                  <div class="section-actions">
                    <button class="button button-primary" type="button" :disabled="busy" @click="submitAI('enrich')">让 AI 丰富小说</button>
                    <button class="button button-secondary" type="button" @click="selectedStep = 'enrich'">查看提案区</button>
                  </div>
                </div>
                <div class="signal-card">
                  <p>当前创作信号</p>
                  <strong>{{ currentCreativeSignal.genre }}</strong>
                  <p>{{ currentCreativeSignal.tone }}</p>
                </div>
              </article>
              <article class="surface-card">
                <div class="field-heading">
                  <div><p class="eyebrow">AUTHOR NOTES</p><h3>原始灵感</h3></div>
                  <span class="field-hint">修改后请点击保存灵感</span>
                </div>
                <div class="field-group section-field">
                  <label for="creative-idea">故事灵感</label>
                  <textarea id="creative-idea" v-model="briefDraft" :readonly="saving || busy" maxlength="12000" rows="9"></textarea>
                  <small>这段文字会作为后续所有 AI 阶段的根。可以随时回来修改。</small>
                </div>
                <div class="section-actions">
                  <button class="button button-secondary" type="button" :disabled="saving" @click="saveCreativeBrief">{{ saving ? "保存中…" : "保存灵感" }}</button>
                </div>
              </article>
            </template>

            <template v-else-if="selectedStep === 'enrich'">
              <article class="surface-card section-hero">
                <div>
                  <p class="eyebrow">02 · FIND THE PULL</p>
                  <h3>让故事变得更有吸引力，但不替你拍板。</h3>
                  <p class="lead-copy">AI 会把灵感整理成标题方向、主线、世界观种子与人物冲突。候选稿只停留在这里，确认后才会进入项目档案。</p>
                  <div class="section-actions">
                    <button class="button button-amber" type="button" :disabled="busy" @click="submitAI('enrich')">{{ busy ? "生成中…" : "重新丰富" }}</button>
                    <button class="button button-secondary" type="button" @click="selectedStep = 'outline'">去搭建大纲</button>
                  </div>
                </div>
                <div class="signal-card">
                  <p>当前已保存方向</p>
                  <strong>{{ briefTitleSuggestion }}</strong>
                  <div class="tag-list">
                    <span v-if="!briefThemes.length" class="field-hint">还没有主题标签</span>
                    <span v-for="theme in briefThemes" :key="theme" class="tag">{{ theme }}</span>
                  </div>
                </div>
              </article>
              <article class="surface-card">
                <div class="field-heading">
                  <div><p class="eyebrow">GUIDANCE</p><h3>给这次生成一句方向</h3></div>
                  <span class="field-hint">可留空</span>
                </div>
                <div class="field-group section-field">
                  <label for="enrich-instruction">修改要求</label>
                  <textarea id="enrich-instruction" v-model="aiInstruction" rows="4" maxlength="5000" placeholder="例如：增加一点温柔的爱情线，但不要削弱悬疑感。"></textarea>
                  <small>把“想要什么”说清楚即可，不需要写成复杂提示词。</small>
                </div>
              </article>
            </template>

            <template v-else-if="selectedStep === 'outline'">
              <article class="surface-card">
                <div class="outline-toolbar">
                  <div><p class="eyebrow">03 · STORY FRAMEWORK</p><h3>先知道故事往哪里走</h3></div>
                  <div class="toolbar-actions">
                    <button class="button button-amber" type="button" :disabled="busy" @click="submitAI('outline')">{{ busy ? "生成中…" : "生成大纲与世界观" }}</button>
                    <button class="button button-secondary" type="button" @click="selectedStep = 'chapters'">进入章节</button>
                  </div>
                </div>
                <p class="helper-copy">世界规则、人物状态和卷章目标会成为逐章生成时的护栏。你可以多次生成候选，只有点击接受才会替换当前版本。</p>
                <div class="outline-stats">
                  <div class="outline-stat"><strong>{{ savedOutline.outline.length }}</strong><span>卷</span></div>
                  <div class="outline-stat"><strong>{{ outlineChapterCount }}</strong><span>章卡</span></div>
                  <div class="outline-stat"><strong>{{ outlineCharacterCount }}</strong><span>主要人物</span></div>
                </div>
                <div v-if="savedOutline.outline.length" class="outline-list">
                  <section v-for="(volume, volumeIndex) in savedOutline.outline" :key="`${volume.volume || volumeIndex}-${volume.title || ''}`" class="outline-volume">
                    <div class="outline-volume-heading">
                      <div><strong>{{ volume.title || `第${volumeIndex + 1}卷` }}</strong><p>{{ volume.summary }}</p></div>
                      <span class="outline-volume-number">V{{ String(volume.volume || volumeIndex + 1).padStart(2, '0') }}</span>
                    </div>
                    <div class="outline-chapter-list">
                      <div v-for="(chapter, chapterIndex) in (volume.chapters || [])" :key="`${chapter.number || chapterIndex}-${chapter.title || ''}`" class="outline-chapter">
                        <span class="outline-chapter-number">{{ chapter.number || chapterIndex + 1 }}</span>
                        <div>
                          <strong>{{ chapter.title || `第${chapterIndex + 1}章` }}</strong>
                          <p>{{ chapter.summary }}</p>
                          <div class="outline-chapter-facts">
                            <span v-if="chapter.goal">目标 · {{ chapter.goal }}</span>
                            <span v-if="chapter.conflict">冲突 · {{ chapter.conflict }}</span>
                            <span v-if="chapter.endingHook">钩子 · {{ chapter.endingHook }}</span>
                          </div>
                        </div>
                      </div>
                    </div>
                  </section>
                </div>
                <div v-else class="empty-chapter"><h3>还没有故事大纲</h3><p>先让 AI 根据你的灵感生成第一版故事框架。它会带着世界规则和人物动机一起回来。</p></div>
              </article>
              <article class="surface-card outline-tree-card">
                <div class="outline-toolbar">
                  <div>
                    <p class="eyebrow">EDITABLE OUTLINE TREE</p>
                    <h3>四级大纲树</h3>
                    <p class="helper-copy">正式保存的全书、分卷、章节和场景节点。</p>
                  </div>
                  <div class="outline-tree-progress" aria-label="大纲完成进度">
                    <strong>{{ outlineProgress.percent }}%</strong>
                    <span>{{ outlineProgress.done }} / {{ outlineProgress.total }} 已完成</span>
                  </div>
                </div>
                <div class="outline-progress-track" aria-hidden="true"><span :style="{ width: `${outlineProgress.percent}%` }"></span></div>
                <div v-if="!outlineLoading && !outlineNodes.length && outlineTemplates.length" class="quality-loop-actions">
                  <button v-for="item in outlineTemplates" :key="item.id" class="button button-secondary" :title="item.beats.join(' · ')" :disabled="outlineSaving" @click="changeOutline({templateId: item.id})">使用{{ item.name }}模板</button>
                </div>
                <div class="outline-tree-add">
                  <div class="field-group">
                    <label for="outline-node-type">节点类型</label>
                    <select id="outline-node-type" v-model="outlineNewType">
                      <option v-for="(label, type) in outlineNodeTypeLabels" :key="type" :value="type">{{ label }}</option>
                    </select>
                  </div>
                  <div v-if="outlineNewType !== 'book'" class="field-group">
                    <label for="outline-node-parent">上级节点</label>
                    <select id="outline-node-parent" v-model="outlineNewParentId">
                      <option :value="null">请选择</option>
                      <option v-for="row in outlineParentOptions" :key="row.node.id" :value="row.node.id">{{ '　'.repeat(row.depth) }}{{ outlineNodeTypeLabels[row.node.type] }} · {{ row.node.title }}</option>
                    </select>
                  </div>
                  <div class="field-group outline-tree-title-field">
                    <label for="outline-node-title">节点名称</label>
                    <input id="outline-node-title" v-model="outlineNewTitle" maxlength="240" :placeholder="`新增${outlineNodeTypeLabels[outlineNewType]}`" @keyup.enter="addOutlineNode" />
                  </div>
                  <button class="button button-secondary" type="button" :disabled="outlineSaving || outlineLoading" @click="addOutlineNode">新增节点</button>
                </div>
                <div v-if="outlineLoading" class="empty-chapter outline-tree-empty"><p>正在读取正式大纲…</p></div>
                <div v-else-if="!outlineRows.length" class="empty-chapter outline-tree-empty"><h3>还没有正式大纲节点</h3><p>先新增一个“全书”节点，再逐级添加分卷、章节和场景。</p></div>
                <div v-else class="outline-tree-list">
                  <div v-for="row in outlineRows" :key="row.node.id" class="outline-tree-row" :class="{ 'is-editing': outlineEditingId === row.node.id, 'is-locked': row.node.status === 'locked' }" :style="{ '--outline-depth': row.depth }">
                    <div class="outline-tree-node">
                      <span class="outline-tree-marker" aria-hidden="true"></span>
                      <div class="outline-tree-copy">
                        <strong>{{ row.node.title }}</strong>
                        <span>{{ outlineNodeTypeLabels[row.node.type] }} · {{ row.node.order + 1 }}</span>
                        <div v-if="row.node.parentId && row.node.status !== 'locked'">
                          <button v-if="row.node.order > 0" :disabled="outlineSaving" class="button button-small button-quiet" @click="changeOutline({node:row.node,order:row.node.order-1})">上移</button>
                          <button v-if="outlineNodes.some(n => n.parentId === row.node.parentId && n.order > row.node.order)" :disabled="outlineSaving" class="button button-small button-quiet" @click="changeOutline({node:row.node,order:row.node.order+1})">下移</button>
                        </div>
                      </div>
                      <select class="outline-tree-status" :value="row.node.status" :disabled="outlineSaving" :aria-label="`${row.node.title}状态`" @change="updateOutlineStatus(row.node, ($event.target as HTMLSelectElement).value as OutlineNodeStatus)">
                        <option v-for="status in outlineStatusOptions" :key="status.value" :value="status.value">{{ status.label }}</option>
                      </select>
                      <button class="button button-small button-secondary" type="button" :disabled="outlineSaving || row.node.status === 'locked'" @click="beginOutlineEdit(row.node)">编辑</button>
                      <button class="button button-small button-danger" type="button" :disabled="outlineSaving || row.node.status === 'locked'" @click="deleteOutlineNode(row.node)">删除</button>
                    </div>
                    <div v-if="outlineEditingId === row.node.id" class="outline-tree-editor">
                      <div class="field-group"><label :for="`outline-edit-title-${row.node.id}`">名称</label><input :id="`outline-edit-title-${row.node.id}`" v-model="outlineEditingDraft.title" maxlength="240" /></div>
                      <div class="field-group"><label :for="`outline-edit-goal-${row.node.id}`">目标</label><input :id="`outline-edit-goal-${row.node.id}`" v-model="outlineEditingDraft.goal" maxlength="2000" /></div>
                      <div class="field-group"><label :for="`outline-edit-conflict-${row.node.id}`">冲突</label><input :id="`outline-edit-conflict-${row.node.id}`" v-model="outlineEditingDraft.conflict" maxlength="2000" /></div>
                      <div class="field-group"><label :for="`outline-edit-hook-${row.node.id}`">结尾钩子</label><input :id="`outline-edit-hook-${row.node.id}`" v-model="outlineEditingDraft.endingHook" maxlength="2000" /></div>
                      <div class="outline-tree-editor-actions"><button class="button button-primary button-small" type="button" :disabled="outlineSaving" @click="saveOutlineNode">{{ outlineSaving ? '保存中…' : '保存节点' }}</button><button class="button button-secondary button-small" type="button" :disabled="outlineSaving" @click="cancelOutlineEdit">取消</button></div>
                    </div>
                  </div>
                </div>
              </article>
              <article class="surface-card">
                <div class="field-heading"><div><p class="eyebrow">DIRECTION</p><h3>规划偏好</h3></div><span class="field-hint">生成前可调整</span></div>
                <div class="form-grid form-grid-two section-field">
                  <div class="field-group"><label for="outline-volume-count">希望分成几卷</label><select id="outline-volume-count" v-model.number="outlineVolumes"><option value="2">2 卷</option><option value="3" selected>3 卷</option><option value="4">4 卷</option><option value="5">5 卷</option></select></div>
                  <div class="field-group"><label for="outline-chapter-count">每卷大约几章</label><select id="outline-chapter-count" v-model.number="chaptersPerVolume"><option value="8">8 章</option><option value="12" selected>12 章</option><option value="16">16 章</option><option value="20">20 章</option></select></div>
                  <div class="field-group field-span-two"><label for="outline-instruction">补充要求</label><textarea id="outline-instruction" v-model="aiInstruction" rows="3" maxlength="5000" placeholder="例如：结局要留下余韵，但主线真相必须闭合。"></textarea></div>
                </div>
              </article>
              <article class="surface-card" v-if="outlineCharacterCount || savedStoryBible.logline || savedStoryBible.endingDirection">
                <div class="field-heading"><div><p class="eyebrow">STORY BIBLE</p><h3>故事 Bible</h3></div><span class="field-hint">已保存设定</span></div>
                <div class="bible-grid">
                  <div class="bible-block"><h4>主线</h4><p>{{ savedStoryBible.logline || '尚未定义' }}</p></div>
                  <div class="bible-block"><h4>结局方向</h4><p>{{ savedStoryBible.endingDirection || '尚未定义' }}</p></div>
                  <div class="bible-block"><h4>主题</h4><div class="tag-list"><span v-for="theme in (Array.isArray(savedStoryBible.themes) ? savedStoryBible.themes : [])" :key="String(theme)" class="tag">{{ theme }}</span><span v-if="!Array.isArray(savedStoryBible.themes) || !savedStoryBible.themes.length" class="field-hint">暂无</span></div></div>
                  <div class="bible-block"><h4>世界规则</h4><div class="character-mini-list"><div v-for="(rule, index) in (Array.isArray(savedStoryBible.worldRules) ? savedStoryBible.worldRules.slice(0, 5) : [])" :key="index" class="character-mini"><strong>{{ typeof rule === 'object' && rule ? (rule as Record<string, unknown>).id || '规则' : '规则' }}</strong><span>{{ typeof rule === 'object' && rule ? (rule as Record<string, unknown>).description || '' : rule }}</span></div><span v-if="!Array.isArray(savedStoryBible.worldRules) || !savedStoryBible.worldRules.length" class="field-hint">暂无</span></div></div>
                  <div class="bible-block field-span-two"><h4>主要人物</h4><div class="character-mini-list"><div v-for="(character, index) in (Array.isArray(savedStoryBible.characters) ? savedStoryBible.characters.slice(0, 8) : [])" :key="index" class="character-mini"><strong>{{ typeof character === 'object' && character ? (character as Record<string, unknown>).name || '未命名' : '未命名' }}</strong><span>{{ typeof character === 'object' && character ? (character as Record<string, unknown>).goal || (character as Record<string, unknown>).growthArc || '等待定义' : character }}</span></div></div></div>
                </div>
              </article>
            </template>
            <template v-else>
              <article class="surface-card memory-hero">
                <div>
                  <p class="eyebrow">04 · STORY MEMORY</p>
                  <h3>把人物和事件变成可以回看的记忆体。</h3>
                  <p class="lead-copy">锁稿后确认的状态会进入记忆库：谁加入、谁离场、谁死亡，人物学会或失去什么，物品在谁手里，以及每个章节的目的、地点、场景和时间线。</p>
                </div>
                <div class="memory-hero-stats">
                  <div><strong>{{ memoryGraph.counts.characters || 0 }}</strong><span>人物</span></div>
                  <div><strong>{{ memoryGraph.counts.relationships || 0 }}</strong><span>关系</span></div>
                  <div><strong>{{ memoryGraph.counts.items || 0 }}</strong><span>物品</span></div>
                  <div><strong>{{ memoryGraph.counts.events || 0 }}</strong><span>事件</span></div>
                </div>
              </article>
              <article v-if="selectedStateCategory" class="surface-card state-category">
                <h3>{{ selectedStateCategory.label }} · {{ selectedStateCategory.count }} 条</h3>
                <ul v-if="stateEntries.length"><li v-for="(entry, index) in stateEntries" :key="index">{{ entry }}</li></ul>
                <p v-else class="card-copy">还没有已确认的{{ selectedStateCategory.label }}记录。</p>
              </article>
              <article class="surface-card memory-graph-card">
                <div class="relationship-board-heading">
                  <div class="case-board-title-block">
                    <p class="eyebrow">RELATIONSHIP MAP · STORY MEMORY</p>
                    <h3>{{ memoryCaseTitle }}</h3>
                    <p>{{ memoryCaseSubtitle }}</p>
                  </div>
                  <div class="relationship-board-meta">
                    <span class="relationship-board-stat"><b>{{ memoryGraphNodes.length }}</b> 人物</span>
                    <span class="relationship-board-stat"><b>{{ memoryGraph.edges.length }}</b> 关系</span>
                    <button class="button button-secondary button-small" type="button" @click="loadMemoryGraph">刷新记忆</button>
                  </div>
                </div>
                <div class="relationship-board-strip">
                  <span>人物、属性和事件按关系分散排列</span>
                  <span class="relationship-board-hint">拖拽画布 · 滚轮缩放 · 点击人物查看详情</span>
                </div>
                <div class="relationship-board-legend" aria-label="人物状态图例">
                  <span><i class="legend-node legend-node-main"></i>主要人物</span>
                  <span><i class="legend-node legend-node-core"></i>主角</span>
                  <span><i class="legend-node legend-node-dead"></i>已离场</span>
                  <span><i class="legend-node legend-node-fact"></i>属性 / 事件</span>
                </div>
                <div v-if="memoryGraphNodes.length" class="memory-graph-layout">
                  <div ref="memoryGraphCanvasRef" class="memory-graph-canvas" role="img" aria-label="以主角为中心的人物关系图">
                    <VueFlow
                      :nodes="memoryFlowNodes"
                      :edges="memoryFlowEdges"
                      :node-types="memoryFlowNodeTypes"
                      :default-viewport="{ x: 70, y: 45, zoom: 0.82 }"
                      :min-zoom="0.35"
                      :max-zoom="1.8"
                      :fit-view-on-init="true"
                      :nodes-connectable="false"
                      :elements-selectable="true"
                      :default-edge-options="{ type: 'bezier' }"
                      :fit-view-params="{ padding: '12%' }"
                      @init="onMemoryFlowInit"
                      @node-click="onMemoryNodeClick"
                      @node-mouse-enter="onMemoryNodeMouseEnter"
                      @node-mouse-leave="onMemoryNodeMouseLeave"
                    >
                      <Background :variant="BackgroundVariant.Dots" :gap="26" :size="1.2" color="rgba(178, 184, 192, 0.22)" />
                      <Controls position="bottom-left" :show-interactive="false" />
                      <MiniMap position="bottom-right" :pannable="true" :zoomable="true" :node-color="(node) => node.data?.isProtagonist ? '#6b8f7b' : '#d18b43'" :node-stroke-color="(node) => node.data?.dead ? '#b94a48' : '#6b8f7b'" />
                    </VueFlow>
                  </div>
                  <aside v-if="activeMemoryNode" class="memory-node-detail">
                    <p class="eyebrow">CHARACTER MEMORY</p>
                    <h4>{{ activeMemoryNode.label }}</h4>
                    <dl>
                      <div><dt>状态</dt><dd>{{ activeMemoryNode.status || '未记录' }}</dd></div>
                      <div><dt>年龄</dt><dd>{{ activeMemoryNode.age || '未记录' }}</dd></div>
                      <div><dt>性格</dt><dd>{{ activeMemoryNode.personality || '未记录' }}</dd></div>
                      <div><dt>技能</dt><dd>{{ (activeMemoryNode.skills || []).join('、') || '未记录' }}</dd></div>
                      <div><dt>知识</dt><dd>{{ (activeMemoryNode.knowledge || []).join('、') || '未记录' }}</dd></div>
                      <div><dt>关系与事件</dt><dd><span v-for="edge in memoryEdgesForNode(activeMemoryNode.id).slice(0, 5)" :key="edge.id" class="memory-detail-relation">{{ edge.label || '关联' }} · {{ edge.chapterId || '未关联章节' }}</span><span v-if="!memoryEdgesForNode(activeMemoryNode.id).length">未记录</span></dd></div>
                    </dl>
                  </aside>
                </div>
                <div v-else class="empty-chapter"><h3>还没有人物关系数据</h3><p>在锁稿时确认人物状态和 relationships 后，关系图会自动展开。</p></div>
              </article>
              <article class="surface-card memory-records-grid">
                <section>
                  <div class="field-heading"><div><p class="eyebrow">MEMORY CHANGES</p><h3>最近状态变化</h3></div><span class="field-hint">来自锁稿记录</span></div>
                  <div v-if="memoryGraph.changes.length" class="memory-change-list">
                    <div v-for="change in [...memoryGraph.changes].reverse().slice(0, 10)" :key="String(change.id)" class="memory-change-row">
                      <span class="memory-change-dot" :class="String(change.type)"></span><div><strong>{{ String(change.entityName || change.entityId) }}</strong><p>{{ String(change.type || 'updated') }} · {{ String(change.collection || '') }} · {{ String(change.chapterId || '未关联章节') }}</p></div>
                    </div>
                  </div>
                  <p v-else class="empty-list-copy">锁稿并确认状态后，这里会显示人物、技能、知识和物品的变化。</p>
                </section>
                <section>
                  <div class="field-heading"><div><p class="eyebrow">RESEARCH GATE</p><h3>现实资料核查</h3></div><span class="field-hint">百度 / Google 资料只作证据</span></div>
                  <p class="card-copy">现实地点、历史、民俗、天气和交通资料要进入 researchSources，并经过作者确认后才可成为小说事实。当前记录 {{ memoryGraph.counts.researchSources || 0 }} 条。</p>
                  <div class="research-status-row"><span class="status-dot status-dot-live"></span><strong>研究资料与虚构设定分开保存</strong></div>
                  <div class="research-form">
                    <label><span>检索词</span><input v-model="researchQuery" maxlength="500" placeholder="例如：哀牢山十月天气" /></label>
                    <label><span>来源标题</span><input v-model="researchTitle" maxlength="500" placeholder="网页或资料标题" /></label>
                    <label><span>链接</span><input v-model="researchUrl" type="url" maxlength="2000" placeholder="https://..." /></label>
                    <label><span>发布者</span><input v-model="researchPublisher" maxlength="240" placeholder="机构、作者或媒体" /></label>
                    <label class="research-form-wide"><span>摘录</span><textarea v-model="researchExcerpt" rows="3" maxlength="8000" placeholder="只记录与创作有关的原文摘录或事实依据"></textarea></label>
                    <label class="research-form-wide"><span>可用事实（每行一条）</span><textarea v-model="researchFacts" rows="3" maxlength="6000" placeholder="只填写来源明确支持的事实"></textarea></label>
                    <label><span>可信度</span><select v-model="researchConfidence"><option value="high">高</option><option value="medium">中</option><option value="low">低</option></select></label>
                    <button class="button button-secondary button-small" type="button" :disabled="saving || (!researchTitle.trim() && !researchUrl.trim())" @click="saveResearchSource">记录候选来源</button>
                  </div>
                  <div v-if="researchSources.length" class="research-source-list">
                    <article v-for="source in researchSources.slice().reverse().slice(0, 8)" :key="source.id" class="research-source-item">
                      <div><strong>{{ source.title || source.url || source.query || '未命名来源' }}</strong><small>{{ source.publisher || '未标注发布者' }} · {{ source.status === 'confirmed' ? '已确认' : source.status === 'rejected' ? '已拒绝' : '待确认' }} · 可信度{{ source.confidence || 'medium' }}</small></div>
                      <div class="research-source-actions"><a v-if="source.url" :href="source.url" target="_blank" rel="noreferrer">打开来源</a><button v-if="source.status !== 'confirmed'" class="button button-quiet button-small" type="button" :disabled="saving" @click="setResearchSourceStatus(source, 'confirmed')">确认</button><button v-if="source.status !== 'rejected'" class="button button-quiet button-small" type="button" :disabled="saving" @click="setResearchSourceStatus(source, 'rejected')">拒绝</button></div>
                    </article>
                  </div>
                  <p class="field-hint">来源确认只改变研究证据状态，不会自动改写正文或故事圣经。</p>
                </section>
              </article>
            </template>
          </section>
          <aside class="inspector-panel">
            <div class="inspector-card context-card">
              <div class="card-heading"><div><p class="eyebrow">PROJECT PULSE</p><h3>写作进度</h3></div><strong class="progress-value">{{ projectProgress }}%</strong></div>
              <progress class="progress-track" max="100" :value="projectProgress" aria-label="项目写作进度"></progress>
              <div class="pulse-stats"><div><strong>{{ project.chapters.length }}</strong><span>章节</span></div><div><strong>{{ project.chapters.filter((item) => item.status === 'locked').length }}</strong><span>已锁稿</span></div><div><strong>{{ totalWords.toLocaleString() }}</strong><span>当前字数</span></div></div>
            </div>
            <section class="inspector-card state-card" aria-label="故事状态">
              <div class="card-heading"><div><p class="eyebrow">STORY STATE</p><h3>状态库</h3></div><span class="count-badge">0</span></div>
              <div class="state-summary"><button v-for="item in storyStateCounts" :key="item.key" class="state-summary-item" type="button" @click="viewState(item.key)" :aria-label="`查看${item.label}（${item.count}条）`"><strong>{{ item.count }}</strong><span>{{ item.label }}</span></button></div>
              <p class="card-copy">{{ storyStateCommitted ? '当前状态已提交；锁稿后继续记录章节变化。' : '锁稿后记录人物、事件和伏笔状态。' }}</p>
              <div v-if="storyStateSourceCounts.length" class="state-source"><div class="state-source-copy"><strong>{{ storyStateCommitted ? '故事框架来源' : '故事框架待确认' }}</strong><span>{{ storyStateSourceCounts.map((item) => `${item.count} ${item.label}`).join(' · ') }}</span></div><p>已提交状态和计划设定分开保存，后续锁稿时可继续补充当前章变化。</p></div>
            </section>
            <section class="inspector-card runs-card" aria-label="最近生成">
              <div class="card-heading"><div><p class="eyebrow">RECENT RUNS</p><h3>最近生成</h3></div><span class="count-badge">{{ project.aiRuns?.length || recentRuns.length }}</span></div>
              <div class="run-list"><p v-if="!recentRuns.length" class="empty-list-copy">完成第一次生成后，记录会显示在这里。</p><div v-for="run in recentRuns" :key="String(run.id)" class="run-item"><span class="run-status" :class="String(run.status || '')"></span><div><strong>{{ runTaskLabel(run.task) }}</strong><small>{{ formatRunDate(run.createdAt) }}<span v-if="run.durationMs"> · {{ Number(run.durationMs).toLocaleString() }} ms</span></small></div><button v-if="run.status === 'completed'" class="button button-secondary" type="button" :disabled="busy || saving || !!candidate" @click="recoverCandidate(String(run.id))">查看候选</button><span v-else class="run-provider">{{ String(run.provider || '').toUpperCase() }}</span></div></div>
            </section>
          </aside>
        </div>
        <div v-else class="workspace-grid">
          <section class="canvas-panel">
            <article v-if="project.chapters.length" class="chapter-workspace">
              <nav class="chapter-nav" aria-label="章节列表">
                <button class="button button-primary" type="button" :disabled="busy || saving || !!candidate" @click="submitAI('chapter', true)">{{ busy ? '处理中…' : `写第${project.chapters.length + 1}章` }}</button>
                <select class="chapter-jump" aria-label="切换章节" :value="selectedChapterId" :disabled="busy || saving || noteRewriteBusy" @change="jumpChapter">
                  <option v-for="item in project.chapters" :key="item.id" :value="item.id">第{{ item.ordinal }}章 · {{ item.title }}</option>
                </select>
                <div class="chapter-nav-heading">
                  <strong>章节目录</strong><span class="count-badge">{{ project.chapters.length }}</span>
                </div>
                <div class="chapter-nav-list">
                  <div v-for="item in project.chapters" :key="item.id" class="chapter-nav-item-wrap" :class="{ 'has-review': reviewScoreFor(item.id) !== null }">
                    <button
                      type="button"
                      class="chapter-nav-item"
                      :class="{ 'is-active': selectedChapterId === item.id }"
                      :disabled="busy || saving || noteRewriteBusy"
                      @click="loadChapter(item.id)"
                    >
                      <span class="chapter-nav-number">{{ item.ordinal }}</span>
                      <span>
                        <span class="chapter-nav-title">{{ item.title }}</span>
                        <span class="chapter-nav-status">{{ item.status === 'locked' ? '已锁稿' : '草稿' }} · {{ chapterWordCount(item).toLocaleString() }} 字</span>
                      </span>
                    </button>
                    <span v-if="reviewScoreFor(item.id) !== null" class="chapter-review-trigger" aria-label="AI 评分">AI {{ reviewScoreFor(item.id) }}</span>
                  </div>
                </div>
              </nav>
              <div v-if="!currentChapter" class="empty-chapter" role="status">
                <p>{{ chapterLoading ? '正在读取正文…' : '正文读取失败' }}</p>
                <button v-if="!chapterLoading" class="button button-secondary" @click="loadChapter(selectedChapterId)">重新读取</button>
              </div>
              <div v-else class="editor-column">
                <div class="editor-surface surface-card">
                  <div class="editor-head">
                    <div class="chapter-head-main">
                      <p class="eyebrow">CHAPTER {{ String(currentChapter.ordinal).padStart(2, '0') }}</p>
                      <h3 class="chapter-title">{{ currentChapter.title || `第${currentChapter.ordinal}章` }}</h3>
                      <div class="chapter-engine-badge"><span>当前稿</span><strong>{{ currentChapter.currentRevisionModel || revisionSourceLabel(currentChapter.currentRevisionSource) }}</strong></div>
                    </div>
                    <div class="editor-head-actions">
                      <div class="revision-history" :class="{ 'is-open': historyOpen }">
                        <button
                          class="button button-secondary revision-history-trigger"
                          type="button"
                          :aria-expanded="historyOpen"
                          @click="loadRevisions"
                        >
                          版本历史 <span>{{ currentChapter.revisionCount || currentChapter.currentRevision || 0 }}</span>
                        </button>
                        <div
                          v-if="historyOpen"
                          class="revision-history-menu"
                          role="menu"
                          aria-label="章节版本历史"
                        >
                          <div class="revision-history-title">
                            <strong>版本历史</strong>
                            <span>选择后只读预览</span>
                          </div>
                          <div class="revision-history-list">
                            <p v-if="!revisions.length" class="revision-history-empty">正在读取版本记录…</p>
                            <button
                              v-for="revision in [...revisions].reverse()"
                              v-else
                              :key="revision.number"
                              class="revision-history-item"
                              :class="{ 'is-active': viewedRevision === revision.number }"
                              type="button"
                              role="menuitem"
                              @click="viewRevision(revision)"
                            >
                              <span>
                                <strong>版本 {{ revision.number }}<template v-if="revision.number === currentChapter.currentRevision"> · 当前</template></strong>
                                <small>{{ revisionSourceLabel(revision.source) }} · {{ formatRevisionDate(revision.createdAt) }}</small>
                              </span>
                              <span>{{ wordCount(revision.content).toLocaleString() }} 字</span>
                            </button>
                          </div>
                        </div>
                      </div>
                      <details ref="qualityMenu" class="quality-loop-menu">
                        <summary class="quality-loop-trigger">
                          <span>质量循环</span><small>审查后优化</small>
                        </summary>
                        <div class="quality-loop-popover">
                          <p class="eyebrow">QUALITY LOOP</p>
                          <strong>先审查，再定向优化</strong>
                          <p class="field-hint">
                            AI 会根据当前章节的审查结果生成下一版候选，正文仍需你确认后才会保存。
                          </p>
                          <label for="chapter-instruction">本次生成要求</label>
                          <textarea
                            id="chapter-instruction"
                            v-model="aiInstruction"
                            rows="4"
                            maxlength="5000"
                            :disabled="currentChapter.status === 'locked' || busy || viewedRevision !== null"
                            placeholder="例如：保留证据优先的叙事，只修正时间线和人物动机。"
                          ></textarea>
                          <div class="quality-loop-actions">
                            <button
                              class="button button-amber"
                              type="button"
                              :disabled="busy || currentChapter.status === 'locked' || viewedRevision !== null"
                              @click="closeQualityMenu(); submitAI('chapter')"
                            >
                              生成下一版候选
                            </button>
                            <button
                              class="button button-quiet"
                              type="button"
                              @click="selectedStep = 'outline'"
                            >
                              回看故事框架
                            </button>
                          </div>
                        </div>
                      </details>
                      <button class="button button-secondary notes-toggle" type="button" :aria-expanded="notesOpen" @click="notesOpen = !notesOpen">批注 <span>{{ notes.length }}</span></button>
                      <button
                        class="button button-secondary chapter-lock-button"
                        :class="{ 'is-locked': currentChapter.status === 'locked' }"
                        type="button"
                        :disabled="saving || busy || noteRewriteBusy || viewedRevision !== null"
                        :aria-label="currentChapter.status === 'locked' ? '解锁当前稿' : '锁定当前稿'"
                        @click="toggleLock"
                      >
                        {{ currentChapter.status === 'locked' ? '解锁当前稿' : '锁定当前稿' }}
                      </button>
                    </div>
                  </div>
                  <div class="editor-body">
                    <div
                      class="editor-with-notes"
                      :class="{
                        'is-notes-open': notesOpen,
                      }"
                    >
              <div class="editor-text-column">
                <div
                  v-if="selectedRange && !composerOpen"
                  ref="selectionToolbarEl"
                  class="selection-note-toolbar"
                  @mousedown.prevent
                  :style="{
                    left: `${selectionToolbarLeft}px`,
                    top: `${selectionToolbarTop}px`,
                  }"
                >
                  <span>已选 {{ Array.from(selectedRange.quote).length }} 字</span>
                  <button class="button button-amber" type="button" @click="openComposer">添加备注</button>
                  <button class="note-toolbar-close" type="button" aria-label="取消选区备注" @click="dismissSelection()">×</button>
                </div>
                <div
                  ref="annotationEl"
                  class="editor-annotation-layer"
                  aria-label="正文批注标记"
                >
                  <div ref="annotationContentEl" class="editor-annotation-content" aria-hidden="true" v-text="visibleText"></div>
                  <i v-for="(line, i) in underlines" :key="i" aria-hidden="true" class="editor-note-underline"
                    :class="{ 'is-active': line.key === notePopoverKey }"
                    :style="{ left: `${line.left}px`, top: `${line.top}px`, width: `${line.width}px` }"></i>
                  <button v-for="marker in noteMarkers" :key="marker.groups[0].key" class="editor-note-marker-inline" type="button"
                    :style="{ left: `${marker.left}px`, top: `${marker.top}px` }" :aria-label="`查看 ${marker.count} 条批注，${marker.groups[0].quote.slice(-18)}`" :title="`此处有 ${marker.count} 条批注`"
                    :aria-expanded="activeMarker === marker" @click="togglePopover($event, marker)"><span>{{ marker.count }}</span></button>
                </div>
                <textarea
                  ref="editorEl"
                  id="chapter-content"
                  v-model="visibleText"
                  @input="selectedRange = null; closePopover()"
                  class="editor-textarea"
                  :readonly="currentChapter.status === 'locked' || viewedRevision !== null || saving || busy || noteRewriteBusy"
                  aria-label="章节正文"
                  @select="updateSelection"
                  @mouseup="updateSelection"
                  @keyup="updateSelection"
                  @scroll="onEditorScroll"
                ></textarea>
                <aside
                  v-if="activeGroup"
                  class="editor-note-popover"
                  :style="{
                    left: `${notePopoverLeft}px`,
                    top: `${notePopoverTop}px`,
                  }"
                  role="dialog"
                  aria-label="此处的正文批注"
                >
                  <div class="editor-note-popover-head">
                    <div>
                      <span class="eyebrow">ANNOTATIONS</span
                      ><strong>{{ activeGroup.notes.length }} 条批注</strong>
                    </div>
                    <button
                      class="note-popover-close"
                      type="button"
                      aria-label="关闭批注详情"
                      @click="closePopover"
                    >
                      ×
                    </button>
                  </div>
                  <label v-if="activeMarker && activeMarker.groups.length > 1" class="note-quote-picker">此处批注
                    <select v-model="notePopoverKey" :disabled="!!noteEditId || noteRewriteBusy || saving">
                      <option v-for="(group, i) in activeMarker.groups" :key="group.key" :value="group.key">{{ i + 1 }}. {{ group.quote }}（{{ group.notes.length }}）</option>
                    </select>
                  </label>
                  <div class="editor-note-ai-actions">
                    <button class="button button-amber button-small" type="button" :disabled="noteRewriteBusy || currentChapter.status === 'locked'" @click="requestNoteRewrite">
                      {{ noteRewriteBusy ? "AI 修改中…" : "AI 修改这一段" }}
                    </button>
                    <span v-if="noteRewriteBusy" class="editor-note-ai-status" role="status">正在读取前后文和批注</span>
                  </div>
                  <p class="editor-note-popover-quote">
                    “{{ activeGroup.quote }}”
                  </p>
                  <div class="editor-note-popover-list">
                    <article
                      v-for="note in activeGroup.notes"
                      :key="note.id"
                      class="editor-note-popover-item"
                    >
                      <div class="editor-note-popover-item-head">
                        <span>批注</span>
                        <div class="note-popover-item-actions">
                          <button
                            v-if="noteEditId !== note.id"
                            class="note-popover-edit"
                            type="button"
                            :disabled="currentChapter.status === 'locked'"
                            @click="beginEdit(note)"
                          >
                            编辑</button
                          ><button
                            v-if="noteEditId !== note.id"
                            class="note-popover-edit"
                            type="button"
                            :disabled="currentChapter.status === 'locked'"
                            @click="removeNote(note)"
                          >
                            删除
                          </button>
                        </div>
                      </div>
                      <template v-if="noteEditId === note.id">
                        <textarea
                          v-model="noteEditText"
                          class="note-popover-edit-input"
                          rows="4"
                        ></textarea>
                        <div class="note-popover-edit-actions">
                          <button
                            class="button button-primary button-small"
                            type="button"
                            :disabled="saving"
                            @click="saveNoteEdit(note)"
                          >
                            保存</button
                          ><button
                            class="button button-secondary button-small"
                            type="button"
                            @click="noteEditId = null"
                          >
                            取消
                          </button>
                        </div></template
                      >
                      <p v-else>{{ note.text }}</p>
                    </article>
                  </div>
                  <div v-if="noteRewriteCandidate && activeGroup.key === rewriteGroup" class="editor-note-ai-preview">
                    <p class="eyebrow">AI 修改候选</p>
                    <blockquote>
                      {{ String(noteRewriteCandidate.replacement || "").trim() || "AI 建议删除这段文字" }}
                    </blockquote>
                    <p v-if="noteRewriteCandidate.rationale">{{ String(noteRewriteCandidate.rationale) }}</p>
                    <div class="note-popover-item-actions">
                          <button class="button button-primary button-small" type="button" :disabled="noteRewriteBusy || currentChapter.status === 'locked'" @click="acceptNoteRewrite">替换原文</button>
                      <button class="button button-secondary button-small" type="button" :disabled="noteRewriteBusy" @click="noteRewriteCandidate = null">暂不采用</button>
                    </div>
                  </div>
                </aside>
              </div>
              <section
                v-if="notesOpen"
                class="chapter-notes-dock"
                aria-label="正文备注"
              >
                <div class="chapter-notes-head">
                  <div>
                    <span class="eyebrow">NOTES</span><strong>正文备注</strong>
                  </div>
                  <span class="count-badge">{{ notes.length }}</span>
                </div>
                <p class="chapter-notes-hint">
                  点击波浪线末尾右上方的数字，查看批注。
                </p>
                <article
                  v-for="note in notes"
                  :key="note.id"
                  class="chapter-note-card"
                >
                  <div class="chapter-note-card-head">
                    <span>批注</span
                    ><button
                      class="note-remove-button"
                      type="button"
                      :disabled="saving || currentChapter.status === 'locked'"
                      @click="removeNote(note)"
                      aria-label="删除备注"
                    >
                      ×
                    </button>
                  </div>
                  <p>{{ note.text }}</p>
                  <small>“{{ note.quote }}”</small>
                </article>
                <p v-if="!notes.length" class="chapter-notes-empty">
                  选中正文中的一段文字，即可添加备注。
                </p>
              </section>
                    </div>
                  </div>
                  <section v-if="qualityReport && viewedRevision === null && !dirtyChapter" class="quality-result" role="status">
                    <button class="button button-quiet button-small" @click="qualityReport = null">关闭</button>
                    <strong>版本 {{ qualityReport.revision }} · 一致性 {{ qualityReport.score }} 分</strong>
                    <p v-if="!qualityIssues.length">本次检查未发现问题。</p>
                    <p v-for="(issue, index) in qualityIssues" :key="index">{{ issue.title }} · {{ issue.evidence }}。{{ issue.suggestion }}</p>
                  </section>
                  <div class="editor-footer" aria-label="章节操作">
                    <span class="word-count">{{ visibleText.length.toLocaleString() }} 字 · 版本 {{ viewedRevision ?? currentChapter.currentRevision }}</span>
                    <template v-if="viewedRevision === null">
                    <button v-if="dirtyChapter" class="button button-secondary" type="button" :disabled="saving || busy" @click="discardDraft">撤销未保存修改</button>
                    <button v-if="ttsReady" class="button button-secondary" type="button" @click="playTTS">{{ ttsPlaying ? '停止朗读' : '播放本章' }}</button>
                    <button class="button button-secondary" type="button" :disabled="busy || ttsPending || ttsStarting" @click="startTTS">{{ ttsPending || ttsStarting ? (ttsJob?.message || '正在生成朗读…') : ttsReady ? '重新生成朗读' : '生成女声语音' }}</button>
                    <span v-if="ttsJob?.status === 'failed'" role="status">{{ ttsJob.message }}</span>
                    <button class="button button-primary" type="button" :disabled="saving || busy || noteRewriteBusy || !dirtyChapter || !editorDraft.trim() || currentChapter.status === 'locked'" @click="saveChapter">保存人工修改</button>
                    <button class="button button-secondary" type="button" :disabled="busy" @click="runQualityCheck">运行一致性检查</button>
                    <button class="button button-secondary" type="button" :disabled="busy" @click="runReview">AI 审查本章</button>
                    <button class="button button-secondary" type="button" :disabled="busy" @click="runLogicCheck">逻辑/感官校验</button>
                    </template>
                  </div>
                </div>
              </div>
            </article>
            <article v-else-if="!project.chapters.length" class="surface-card empty-chapter">
              <h3>开始第一章</h3>
              <p>根据当前设定和大纲生成候选稿，确认后才会加入正文。</p>
              <button class="button button-primary" type="button" :disabled="busy || !!candidate" @click="submitAI('chapter', true)">{{ busy ? '正在生成…' : '写第一章' }}</button>
            </article>
          </section>
          <aside class="inspector-panel">
            <div class="inspector-card context-card">
              <div class="card-heading">
                <div><p class="eyebrow">PROJECT PULSE</p><h3>写作进度</h3></div>
                <strong class="progress-value">{{ projectProgress }}%</strong>
              </div>
              <progress class="progress-track" max="100" :value="projectProgress" aria-label="项目写作进度"></progress>
              <div class="pulse-stats">
                <div>
                  <strong>{{ project.chapters.length }}</strong
                  ><span>章节</span>
                </div>
                <div>
                  <strong>{{
                    project.chapters.filter((item) => item.status === "locked")
                      .length
                  }}</strong
                  ><span>已锁稿</span>
                </div>
                <div>
                    <strong>{{ editorDraft.length.toLocaleString() }}</strong
                  ><span>当前字数</span>
                </div>
              </div>
            </div>
            <section class="inspector-card state-card" aria-label="故事状态">
              <div class="card-heading"><div><p class="eyebrow">STORY STATE</p><h3>状态库</h3></div><span class="count-badge">{{ storyStateCounts.reduce((sum, item) => sum + item.count, 0) }}</span></div>
              <div class="state-summary">
                <button v-for="item in storyStateCounts" :key="item.key" class="state-summary-item" type="button" @click="viewState(item.key)" :aria-label="`查看${item.label}（${item.count}条）`"><strong>{{ item.count }}</strong><span>{{ item.label }}</span></button>
              </div>
              <p class="card-copy">{{ storyStateCommitted ? '当前状态已提交；锁稿后继续记录章节变化。' : '锁稿后记录人物、事件和伏笔状态。' }}</p>
              <div v-if="storyStateSourceCounts.length" class="state-source"><div class="state-source-copy"><strong>{{ storyStateCommitted ? '故事框架来源' : '故事框架待确认' }}</strong><span>{{ storyStateSourceCounts.map((item) => `${item.count} ${item.label}`).join(' · ') }}</span></div><p>已提交状态和计划设定分开保存，后续锁稿时可继续补充当前章变化。</p></div>
            </section>
            <section class="inspector-card runs-card" aria-label="最近生成">
              <div class="card-heading"><div><p class="eyebrow">RECENT RUNS</p><h3>最近生成</h3></div><span class="count-badge">{{ project.aiRuns?.length || recentRuns.length }}</span></div>
              <div class="run-list">
                <p v-if="!recentRuns.length" class="empty-list-copy">完成第一次生成后，记录会显示在这里。</p>
                <div v-for="run in recentRuns" :key="String(run.id)" class="run-item"><span class="run-status" :class="String(run.status || '')"></span><div><strong>{{ runTaskLabel(run.task) }}</strong><small>{{ formatRunDate(run.createdAt) }}<span v-if="run.durationMs"> · {{ Number(run.durationMs).toLocaleString() }} ms</span></small></div><button v-if="run.status === 'completed'" class="button button-secondary" type="button" :disabled="busy || saving || !!candidate" @click="recoverCandidate(String(run.id))">查看候选</button><span v-else class="run-provider">{{ String(run.provider || '').toUpperCase() }}</span></div>
              </div>
            </section>
          </aside>
        </div>
        <div v-if="candidate" class="candidate-card" :key="candidate.run.id">
          <div>
            <p class="eyebrow">CANDIDATE · {{ candidate.task }}</p>
            <h3>{{ activeCandidateTitle }}</h3>
            <p class="candidate-intro" v-if="candidate.task === 'chapter'">{{ candidate.run.chapterId ? `将修订第${project.chapters.find(item => item.id === candidate?.run.chapterId)?.ordinal}章` : `将新增第${project.chapters.length + 1}章` }}，确认后才会写入正文。</p>
            <p class="candidate-intro" v-else>请先审核，确认后才会保存。</p>
            <div v-if="candidate.task === 'review' || candidate.task === 'logic_check'" class="prose-review-report">
              <p v-if="candidateIssues.length === 0" class="empty-list-copy">这次审查没有发现需要列出的具体问题。</p>
              <article v-for="(issue, index) in candidateIssues" :key="`${candidate.run.id}-${index}`" class="prose-review-issue">
                <div class="prose-review-issue-heading">
                  <strong>{{ String(issue.title || issue.category || issue.dimension || `问题 ${index + 1}`) }}</strong>
                  <span>{{ String(issue.action || issue.severity || '审查建议') }}</span>
                </div>
                <dl>
                  <div><dt>原句</dt><dd>{{ String(issue.originalText || issue.evidence || issue.quote || '报告未提供原句') }}</dd></div>
                  <div><dt>处理建议</dt><dd>{{ [String(issue.action || ''), String(issue.suggestion || issue.replacement || '')].filter(Boolean).join('：') || '报告未提供建议' }}</dd></div>
                  <div><dt>理由</dt><dd>{{ String(issue.reason || issue.evidence || '报告未提供理由') }}</dd></div>
                  <div v-if="issue.example || issue.replacement"><dt>修改示例</dt><dd>{{ String(issue.example || issue.replacement) }}</dd></div>
                </dl>
              </article>
              <div v-if="Array.isArray(candidate.candidate.strengths) && candidate.candidate.strengths.length" class="prose-review-strengths">
                <strong>保留的有效内容</strong>
                <ul><li v-for="(strength, index) in candidate.candidate.strengths" :key="`${candidate.run.id}-strength-${index}`">{{ String(strength) }}</li></ul>
              </div>
            </div>
            <pre v-else class="candidate-content">{{
              candidate.candidate.content ||
              JSON.stringify(candidate.candidate, null, 2)
            }}</pre>
          </div>
          <div class="candidate-actions">
            <button
              class="button button-primary"
              type="button"
              :disabled="busy || saving || noteRewriteBusy || outlineSaving"
              @click="acceptCandidate"
            >
              接受并保存</button
            ><button
              class="button button-secondary"
              type="button"
              :disabled="busy || saving || noteRewriteBusy || outlineSaving"
              @click="rejectCandidate"
            >
              放弃候选
            </button>
          </div>
        </div>
        <div v-if="viewedRevision !== null && selectedStep === 'chapters'" class="revision-preview-banner">
          <span>只读预览版本 {{ viewedRevision }}{{ dirtyChapter ? "，未保存的修改已保留" : "" }}</span
          ><button
            class="button button-quiet button-small"
            type="button"
            @click="returnCurrentRevision"
          >
            返回当前稿
          </button>
        </div>
      </section>
    </main>
    <div v-if="statePatchReviewOpen && pendingStatePatch" class="modal-backdrop" role="dialog" aria-modal="true">
      <section class="modal-card state-patch-modal">
        <div class="modal-heading"><div><p class="eyebrow">MEMORY COMMIT</p><h2>锁稿前确认状态变化</h2></div><button class="icon-button" type="button" aria-label="关闭状态变更确认" @click="statePatchReviewOpen = false">×</button></div>
        <p class="card-copy">AI 只提交了候选变化。确认后才会写入人物、关系、物品、章节计划、场景和时间线记忆。</p>
        <div class="state-patch-summary"><span v-for="([key, value]) in pendingStatePatchEntries" :key="key">{{ key }} · {{ Array.isArray(value) ? value.length : 1 }} 条</span></div>
        <pre class="state-patch-content">{{ JSON.stringify(pendingStatePatch, null, 2) }}</pre>
        <div class="modal-actions"><button class="button button-primary" type="button" :disabled="saving" @click="confirmStatePatchAndLock">确认并写入记忆</button></div>
      </section>
    </div>
    <div
      v-if="composerOpen && selectedRange"
      class="modal-backdrop note-composer-backdrop"
      role="dialog"
      aria-modal="true"
      @click.self="!saving && dismissSelection()"
    >
      <section class="modal-card note-composer-card">
        <div class="modal-heading">
          <div>
            <p class="eyebrow">ANNOTATION</p>
            <h2>添加正文批注</h2>
          </div>
          <button
            class="icon-button"
            type="button"
            aria-label="关闭添加批注窗口"
            :disabled="saving"
            @click="dismissSelection()"
          >
            ×
          </button>
        </div>
        <div class="note-composer-quote">
          <span>已选文字</span>
          <blockquote>“{{ selectedRange.quote }}”</blockquote>
        </div>
        <p v-if="error" role="alert">{{ error }}</p>
        <label class="note-composer-label" for="note-composer-input"
          >批注内容</label
        ><textarea
          id="note-composer-input"
          v-model="composerText"
          :readonly="saving"
          rows="5"
          maxlength="2000"
          placeholder="写下修改想法、事实核对或语气要求…"
        ></textarea>
        <div class="modal-actions">
          <button
            class="button button-secondary"
            type="button"
            :disabled="saving"
            @click="dismissSelection()"
          >
            取消</button
          ><button
            class="button button-primary"
            type="button"
            :disabled="saving || !composerText.trim()"
            @click="saveNote"
          >
            {{ saving ? "保存中…" : "保存批注" }}
          </button>
        </div>
      </section>
    </div>
    <div
      v-if="modelSettingsOpen"
      class="modal-backdrop"
      role="dialog"
      aria-modal="true"
      @click.self="modelSettingsOpen = false"
    >
      <section class="modal-card">
        <div class="modal-heading">
          <div>
            <p class="eyebrow">MODEL ROUTING</p>
            <h2>模型设置</h2>
          </div>
          <button
            class="icon-button"
            type="button"
            @click="modelSettingsOpen = false"
          >
            ×
          </button>
        </div>
        <label class="note-composer-label" for="model-select">模型</label
        ><select
          id="model-select"
          v-model="selectedModel"
          @change="persistSettings"
        >
          <option
            v-for="model in activeProvider?.models || []"
            :key="model"
            :value="model"
          >
            {{ model }}
          </option></select
        ><label class="note-composer-label" for="effort-select">推理强度</label
        ><select
          id="effort-select"
          v-model="selectedEffort"
          @change="persistSettings"
        >
          <option
            v-for="effort in activeProvider?.efforts || []"
            :key="effort"
            :value="effort"
          >
            {{ effort }}
          </option>
        </select>
        <div class="modal-actions">
          <button
            class="button button-primary"
            type="button"
            @click="modelSettingsOpen = false"
          >
            应用
          </button>
        </div>
      </section>
    </div>
    <div
      v-if="newProjectOpen"
      class="modal-backdrop"
      role="dialog"
      aria-modal="true"
      @click.self="newProjectOpen = false"
    >
      <section class="modal-card">
        <div class="modal-heading">
          <div>
            <p class="eyebrow">NEW PROJECT</p>
            <h2>新建小说项目</h2>
          </div>
          <button
            class="icon-button"
            type="button"
            @click="newProjectOpen = false"
          >
            ×
          </button>
        </div>
        <div class="form-grid form-grid-two vue-project-form">
          <div class="field-group field-span-two">
            <label for="project-title">项目名称 <span class="required-mark">*</span></label>
            <input id="project-title" v-model="newProjectTitle" maxlength="120" placeholder="例如：长夜回声" />
            <small>先用工作名即可，后续可以在提案里找到更好的标题。</small>
          </div>
          <div class="field-group field-span-two">
            <label for="project-premise">故事灵感 <span class="required-mark">*</span></label>
            <textarea id="project-premise" v-model="newProjectPremise" rows="5" maxlength="6000" placeholder="一座城市忘记了太阳，而档案员发现每一份被删掉的记录都在呼唤她……"></textarea>
            <small>这是第一阶段的原始素材，AI 会先整理，不会直接覆盖它。</small>
          </div>
          <div class="field-group">
            <label for="project-genre">题材</label>
            <select id="project-genre" v-model="newProjectGenre">
              <option value="">未限定</option><option v-for="item in ['玄幻','仙侠','都市','悬疑','灵异','科幻','历史','言情','游戏','末世','军事','其他']" :key="item" :value="item">{{ item }}</option>
            </select>
          </div>
          <div class="field-group">
            <label for="project-tone">故事气质</label>
            <input id="project-tone" v-model="newProjectTone" maxlength="80" placeholder="克制、潮湿、温柔" />
          </div>
          <div class="field-group field-span-two">
            <span class="field-label">子类型 / 标签</span>
            <div class="choice-grid" role="group" aria-label="子类型或标签">
              <label v-for="item in newProjectSubtypesOptions" :key="item" class="choice-pill"><input v-model="newProjectSubtypes" type="checkbox" :value="item" /><span>{{ item }}</span></label>
            </div>
            <small>可选。它会帮助 AI 对齐节奏、爽点和读者预期。</small>
          </div>
          <div class="field-group">
            <label for="project-creative-type">创作类型</label>
            <select id="project-creative-type" v-model="newProjectCreativeType"><option value="webnovel">网络小说</option><option value="traditional">传统小说</option><option value="light-novel">轻小说</option><option value="custom">自定义</option></select>
          </div>
          <div class="field-group">
            <label for="project-pacing">阅读节奏</label>
            <select id="project-pacing" v-model="newProjectPacing"><option value="">未限定</option><option value="slow">慢热</option><option value="normal">正常</option><option value="fast">快节奏</option><option value="high-hook">高频爽点</option></select>
          </div>
          <div class="field-group">
            <label for="project-viewpoint">叙事视角</label>
            <select id="project-viewpoint" v-model="newProjectViewpoint"><option>第三人称限知</option><option>第一人称</option><option>第三人称全知</option><option>多 POV / 多主角</option><option>AI 根据题材推荐</option></select>
          </div>
          <div class="field-group">
            <label for="project-target-words">目标总字数</label>
            <select id="project-target-words" v-model.number="newProjectTargetWords"><option :value="80000">8 万字</option><option :value="100000">10 万字</option><option :value="150000">15 万字</option><option :value="200000">20 万字</option></select>
          </div>
          <div class="field-group">
            <label for="project-chapter-words">单章目标字数</label>
            <select id="project-chapter-words" v-model.number="newProjectChapterTargetWords"><option :value="1500">1500 字</option><option :value="2000">2000 字</option><option :value="3000">3000 字</option><option :value="4000">4000 字</option><option :value="5000">5000 字</option></select>
          </div>
          <div class="field-group estimate-field">
            <span class="field-label">预计章节数</span><output class="chapter-estimate">约 {{ newProjectChapterEstimate }} 章</output><small>后续可由 AI 根据剧情规划调整。</small>
          </div>
          <div class="field-span-two wizard-advanced">
            <details><summary>高级设置</summary><div class="advanced-grid">
              <div class="field-group"><label for="project-ai-mode">AI 创作模式</label><select id="project-ai-mode" v-model="newProjectAiMode"><option value="guided">引导式：AI 提案，逐步确认</option><option value="collaborative">协作式：共同补充和写作</option><option value="automatic">自动规划：AI 规划后人工确认</option><option value="deep-custom">深度自定义：每步手动控制</option></select></div>
              <div class="field-group"><label for="project-pov-rule">POV 切换规则</label><select id="project-pov-rule" v-model="newProjectPovRule"><option value="no-switch">不允许切换</option><option value="limited-switch">允许少量切换</option><option value="multi-pov">多 POV</option></select></div>
              <div class="field-group"><label for="project-language-style">语言风格</label><select id="project-language-style" v-model="newProjectLanguageStyle"><option>现代中文</option><option>古雅中文</option><option>口语化</option><option>简洁克制</option></select></div>
              <div class="field-group field-span-two"><label for="project-custom-requirements">自定义创作要求</label><textarea id="project-custom-requirements" v-model="newProjectCustomRequirements" rows="3" maxlength="3000" placeholder="例如：结局要留下余韵，但主线真相必须闭合。"></textarea></div>
            </div></details>
          </div>
        </div>
        <p v-if="error" role="alert">{{ error }}</p>
        <div class="modal-actions">
          <button
            class="button button-secondary"
            type="button"
            @click="newProjectOpen = false"
          >
            取消</button
          ><button
            class="button button-primary"
            type="button"
            :disabled="busy || saving || !newProjectTitle.trim() || !newProjectPremise.trim()"
            @click="createProject"
          >
            创建项目
          </button>
        </div>
      </section>
    </div>
    <div
      v-if="confirmDeleteNote"
      class="modal-backdrop"
      role="dialog"
      aria-modal="true"
      @click.self="confirmDeleteNote = null"
    >
      <section class="modal-card note-delete-card">
        <div class="modal-heading">
          <div>
            <p class="eyebrow">ANNOTATION</p>
            <h2>删除这条批注？</h2>
          </div>
          <button
            class="icon-button"
            type="button"
            aria-label="关闭删除确认"
            @click="confirmDeleteNote = null"
          >
            ×
          </button>
        </div>
        <p class="field-hint">删除后正文中的波浪线和角标也会同步移除。</p>
        <div class="modal-actions">
          <button
            class="button button-secondary"
            type="button"
            @click="confirmDeleteNote = null"
          >
            取消</button
          ><button
            class="button button-primary"
            type="button"
            :disabled="saving"
            @click="confirmRemoveNote"
          >
            确认删除
          </button>
        </div>
      </section>
    </div>
  </div>
</template>
