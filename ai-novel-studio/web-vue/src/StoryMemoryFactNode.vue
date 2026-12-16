<script setup lang="ts">
import { Handle, Position } from "@vue-flow/core";
import type { NodeProps } from "@vue-flow/core";

type StoryMemoryFactData = {
  label: string;
  category?: string;
};

const props = defineProps<NodeProps<StoryMemoryFactData>>();
</script>

<template>
  <div class="story-memory-fact-node" :aria-label="props.data.label">
    <Handle type="target" :position="Position.Left" :connectable="false" />
    <span v-if="props.data.category" class="story-memory-fact-category">{{ props.data.category }}</span>
    <strong>{{ props.data.label }}</strong>
    <Handle type="source" :position="Position.Right" :connectable="false" />
  </div>
</template>
