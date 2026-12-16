export type DispatchRequest = { capability: string; input: Record<string, unknown>; idempotencyKey?: string };
export type Job = { id: string; status: string; modelId: string; result?: unknown };

export class HubError extends Error {
  constructor(public readonly code: string, public readonly traceId?: string) { super(code); }
}

export class HubClient {
  constructor(private readonly baseUrl: string, private readonly fetchImpl: typeof fetch = fetch) {}

  async dispatch(request: DispatchRequest, signal?: AbortSignal): Promise<Job> {
    return this.request<Job>("/v1/router/dispatch", { method: "POST", body: JSON.stringify(request), signal });
  }

  async cancel(jobId: string): Promise<Job> {
    return this.request<Job>(`/v1/jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST" });
  }

  async upload(file: Blob, signal?: AbortSignal): Promise<Response> {
    return this.fetchImpl(`${this.baseUrl}/v1/uploads`, { method: "POST", body: file, signal });
  }

  private async request<T>(path: string, init: RequestInit, retries = 2): Promise<T> {
    for (let attempt = 0; ; attempt += 1) {
      const response = await this.fetchImpl(this.baseUrl + path, { ...init, headers: { "content-type": "application/json", ...(init.headers ?? {}) } });
      if (response.ok) return (await response.json()) as T;
      if (response.status >= 500 && attempt < retries) continue;
      const payload = await response.json().catch(() => ({}));
      throw new HubError(payload.code ?? "request_failed", payload.traceId);
    }
  }
}
