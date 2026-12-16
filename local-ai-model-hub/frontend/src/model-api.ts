export type ModelRecord = {
  id: string;
  provider: string;
  version: string;
  capabilities: string[];
  enabled: boolean;
  licenseReviewed: boolean;
  lifecycle: "active" | "canary" | "standby" | "rolled_back";
  rolloutPercent: number;
};

export async function listModels(baseUrl = ""): Promise<ModelRecord[]> {
  const response = await fetch(`${baseUrl}/v1/models`);
  if (!response.ok) throw new Error(`models_request_failed:${response.status}`);
  const payload = (await response.json()) as { items: ModelRecord[] };
  return payload.items;
}

export async function modelAction(modelId: string, action: "promote" | "rollback", baseUrl = "") {
  const response = await fetch(`${baseUrl}/v1/models/${encodeURIComponent(modelId)}/${action}`, { method: "POST" });
  if (!response.ok) throw new Error(`model_action_failed:${response.status}`);
  return response.json() as Promise<{ model: ModelRecord }>;
}

export async function verifyManifest(baseUrl: string, modelId: string) {
  const response = await fetch(`${baseUrl}/v1/models/${encodeURIComponent(modelId)}/verify`, { method: "POST" });
  if (!response.ok) throw new Error(`model_verify_failed:${response.status}`);
  return response.json();
}
