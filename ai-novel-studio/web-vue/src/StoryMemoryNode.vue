<script setup lang="ts">
import { Handle, Position } from "@vue-flow/core";
import type { NodeProps } from "@vue-flow/core";

type StoryMemoryData = {
  label: string;
  status?: string;
  roleLabel?: string;
  roleTone?: string;
  isProtagonist?: boolean;
  age?: string | number;
  personality?: string;
  skills?: unknown[];
  knowledge?: unknown[];
  dead?: boolean;
  highlighted?: boolean;
  relationSummary?: string[];
  eventSummary?: string[];
};

const props = defineProps<NodeProps<StoryMemoryData>>();
const initial = String(props.data.label || "?").trim().slice(0, 1);
</script>

<template>
  <div
    class="story-memory-flow-node"
    :class="{
      'is-protagonist': props.data.isProtagonist,
      'is-dead': props.data.dead,
      'is-highlighted': props.data.highlighted,
    }"
    :aria-label="`${props.data.label}，${props.data.status || '活动中'}`"
  >
    <Handle type="target" :position="Position.Left" :connectable="false" />
    <div class="story-memory-flow-card-head">
      <span class="story-memory-flow-avatar">{{ initial }}</span>
      <span class="story-memory-flow-copy">
        <strong>{{ props.data.label }}</strong>
        <small>{{ props.data.dead ? "已离场" : props.data.isProtagonist ? "主角" : props.data.status || "人物" }}</small>
      </span>
    </div>
    <span class="story-memory-flow-tooltip" role="tooltip">
      <b>{{ props.data.label }} · {{ props.data.roleLabel || "调查对象" }}</b>
      <i>{{ props.data.personality || "尚未记录人物侧写" }}</i>
      <em>{{ props.data.dead ? "状态：已死亡" : `状态：${props.data.status || "活动中"}` }}</em>
      <span v-if="props.data.age" class="story-memory-flow-tooltip-line is-muted">年龄：{{ props.data.age }}</span>
      <span v-for="relation in (props.data.relationSummary || []).slice(0, 3)" :key="relation" class="story-memory-flow-tooltip-line">{{ relation }}</span>
      <span v-for="event in (props.data.eventSummary || []).slice(0, 2)" :key="event" class="story-memory-flow-tooltip-line is-event">{{ event }}</span>
    </span>
    <Handle type="source" :position="Position.Right" :connectable="false" />
  </div>
</template>
