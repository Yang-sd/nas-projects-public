export class AiHubError extends Error {
  constructor(status, code, message, requestId = null) {
    super(message);
    this.name = "AiHubError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

export class AiHubClient {
  constructor({ baseUrl, token, clientId, agentToken = null, timeoutMs = 30000 }) {
    this.baseUrl = baseUrl.replace(/\/$/, "");
    this.token = token;
    this.clientId = clientId;
    this.agentToken = agentToken;
    this.timeoutMs = timeoutMs;
  }

  status() {
    return this.request("GET", "/v1/status");
  }

  simpleTask(taskType, content, model = "news-fast") {
    return this.request("POST", "/v1/simple-tasks", { taskType, content, model });
  }

  submitJob(taskType, prompt, options = {}) {
    const headers = {};
    if (options.idempotencyKey) headers["Idempotency-Key"] = options.idempotencyKey;
    if (taskType === "agent_task") {
      if (!this.agentToken) throw new Error("agentToken is required for agent_task");
      headers["X-Agent-Token"] = this.agentToken;
    }
    return this.request("POST", "/v1/jobs", {
      taskType,
      prompt,
      inputFiles: options.inputFiles || [],
      timeoutSeconds: options.timeoutSeconds || 900,
      priority: options.priority || 0,
      metadata: options.metadata || {},
      engine: options.engine || "default",
    }, headers);
  }

  async waitForJob(jobId, { timeoutMs = 900000, pollMs = 2000 } = {}) {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      const current = await this.request("GET", `/v1/jobs/${jobId}`);
      if (["succeeded", "failed", "cancelled", "timed_out"].includes(current.job.status)) {
        return this.request("GET", `/v1/jobs/${jobId}/result`);
      }
      await new Promise((resolve) => setTimeout(resolve, pollMs));
    }
    throw new Error(`job ${jobId} timed out`);
  }

  job(jobId) {
    return this.request("GET", `/v1/jobs/${jobId}`).then((body) => body.job);
  }

  jobResult(jobId) {
    return this.request("GET", `/v1/jobs/${jobId}/result`);
  }

  async request(method, path, payload = undefined, extraHeaders = {}) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), this.timeoutMs);
    try {
      const response = await fetch(`${this.baseUrl}${path}`, {
        method,
        signal: controller.signal,
        headers: {
          Authorization: `Bearer ${this.token}`,
          Accept: "application/json",
          "Content-Type": "application/json",
          "X-Client-ID": this.clientId,
          "X-Request-ID": crypto.randomUUID(),
          ...extraHeaders,
        },
        body: payload === undefined ? undefined : JSON.stringify(payload),
      });
      const body = await response.json();
      if (!response.ok) {
        const error = body.error || {};
        throw new AiHubError(response.status, error.code || "http_error", error.message || response.statusText, error.requestId);
      }
      return body;
    } finally {
      clearTimeout(timer);
    }
  }
}
