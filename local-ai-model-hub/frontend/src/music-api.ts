export type MusicRun = {
  jobId: string;
  modelId: string;
  status: string;
  audioArtifact?: string;
  waveformArtifact?: string;
  durationSeconds?: number;
  sampleRate?: number;
};

export function compareMusicRuns(runs: readonly MusicRun[]) {
  return runs.map((run) => ({
    jobId: run.jobId,
    modelId: run.modelId,
    status: run.status,
    audioArtifact: run.audioArtifact,
    waveformArtifact: run.waveformArtifact,
    durationSeconds: run.durationSeconds,
    sampleRate: run.sampleRate,
  }));
}

export function audioSource(run: MusicRun): string | null {
  return run.audioArtifact ?? null;
}
