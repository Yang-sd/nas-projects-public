export type ImagePreset = {
  id: string;
  label: string;
  width: number;
  height: number;
  steps: number;
  guidance: number;
  batchSize: number;
};

export type ImageRun = {
  jobId: string;
  modelId: string;
  presetId: string;
  status: string;
  artifacts: string[];
};

export const imagePresets: readonly ImagePreset[] = [
  { id: "preview", label: "Preview", width: 768, height: 768, steps: 20, guidance: 4, batchSize: 1 },
  { id: "quality", label: "Quality", width: 1024, height: 1024, steps: 30, guidance: 4, batchSize: 1 },
];

export function compareImageRuns(runs: readonly ImageRun[]) {
  return runs.map((run) => ({ modelId: run.modelId, presetId: run.presetId, status: run.status, artifacts: run.artifacts }));
}
