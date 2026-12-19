/**
 * Typed/documented HTTP + SSE client for the local FastAPI control plane (`/api`).
 * Never introduces fake/mock responses on connection or API failure.
 */

const TOKEN_STORAGE_KEY = 'control_plane_token';

export class ApiError extends Error {
  /**
   * @param {number} status
   * @param {string} detail
   */
  constructor(status, detail) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

export function getStoredControlToken() {
  try {
    return window.localStorage.getItem(TOKEN_STORAGE_KEY) || '';
  } catch {
    return '';
  }
}

export function setStoredControlToken(token) {
  try {
    if (token && token.trim()) {
      window.localStorage.setItem(TOKEN_STORAGE_KEY, token.trim());
    } else {
      window.localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage quota errors
  }
}

function buildHeaders(extra = {}) {
  const headers = { ...extra };
  const token = getStoredControlToken();
  if (token) {
    headers['X-Control-Token'] = token;
  }
  return headers;
}

async function requestJson(path, options = {}) {
  let response;
  try {
    response = await fetch(path, {
      ...options,
      headers: buildHeaders({
        ...(options.body ? { 'Content-Type': 'application/json' } : {}),
        ...(options.headers || {}),
      }),
    });
  } catch (err) {
    throw new ApiError(0, err?.message || 'Backend API unreachable at http://127.0.0.1:8000');
  }

  const text = await response.text();
  let parsed = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = null;
    }
  }

  if (!response.ok) {
    const detail = parsed?.detail || text || `HTTP ${response.status}`;
    throw new ApiError(response.status, String(detail));
  }

  return parsed;
}

export const api = {
  getHealth: () => requestJson('/api/health'),
  getHealthReady: () => requestJson('/api/health/ready'),
  getStatus: () => requestJson('/api/status'),
  getBatches: (limit = 20) => requestJson(`/api/batches?limit=${limit}`),
  getLocks: () => requestJson('/api/locks'),
  getAudit: () => requestJson('/api/audit'),
  getRepos: () => requestJson('/api/repos'),
  addRepo: (repo) =>
    requestJson('/api/repos', { method: 'POST', body: JSON.stringify({ repo }) }),
  pauseRepo: (owner, repo) =>
    requestJson(`/api/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/pause`, {
      method: 'POST',
    }),
  unpauseRepo: (owner, repo) =>
    requestJson(`/api/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/unpause`, {
      method: 'POST',
    }),
  acquireLock: (owner, repo) =>
    requestJson(`/api/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/lock/acquire`, {
      method: 'POST',
    }),
  releaseLock: (owner, repo) =>
    requestJson(`/api/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/lock/release`, {
      method: 'POST',
    }),
  getRuns: () => requestJson('/api/runs'),
  getRun: (runId) => requestJson(`/api/runs/${encodeURIComponent(runId)}`),
  dispatchRun: (payload) =>
    requestJson('/api/runs', { method: 'POST', body: JSON.stringify(payload) }),
  triggerBatch: (payload) =>
    requestJson('/api/runs/trigger', { method: 'POST', body: JSON.stringify(payload) }),
  cancelRun: (runId) =>
    requestJson(`/api/runs/${encodeURIComponent(runId)}/cancel`, { method: 'POST' }),
  fetchRunReport: async (runId, format = 'json') => {
    const res = await fetch(
      `/api/runs/${encodeURIComponent(runId)}/report?format=${encodeURIComponent(format)}`,
      { headers: buildHeaders() }
    );
    const text = await res.text();
    if (!res.ok) {
      throw new ApiError(res.status, text || `HTTP ${res.status}`);
    }
    return text;
  },
  getConfig: () => requestJson('/api/config'),
  patchConfig: (updates, confirmationPhrase = null) =>
    requestJson('/api/config', {
      method: 'PATCH',
      body: JSON.stringify({ updates, confirmation_phrase: confirmationPhrase }),
    }),
  exportRedactedEnv: () => requestJson('/api/config/env-export'),
  testNotification: () => requestJson('/api/notifications/test', { method: 'POST' }),
  getReadiness: () => requestJson('/api/readiness'),
  patchReadiness: (id, done) =>
    requestJson('/api/readiness', { method: 'PATCH', body: JSON.stringify({ id, done }) }),
  getRecentLogs: (limit = 200) => requestJson(`/api/logs/recent?limit=${limit}`),
  getGitHubTokenInfo: () => requestJson('/api/github/token-info'),
  getGitHubRepos: () => requestJson('/api/github/repos'),
  getWorkflow: () => requestJson('/api/workflow'),
  patchWorkflow: (payload) =>
    requestJson('/api/workflow', { method: 'PATCH', body: JSON.stringify(payload) }),
  syncWorkflowGitHub: () => requestJson('/api/workflow/sync-github', { method: 'POST' }),
  triggerWorkflow: (payload) =>
    requestJson('/api/workflow/trigger', { method: 'POST', body: JSON.stringify(payload) }),
};

/**
 * Subscribe to a run's SSE stream (`GET /api/runs/{runId}/stream`) using fetch so
 * optional `X-Control-Token` headers are supported cleanly.
 */
export function subscribeRunStream(runId, handlers = {}) {
  const controller = new AbortController();

  (async () => {
    try {
      const response = await fetch(`/api/runs/${encodeURIComponent(runId)}/stream`, {
        headers: buildHeaders({ Accept: 'text/event-stream' }),
        signal: controller.signal,
      });
      if (!response.ok || !response.body) {
        const msg = await response.text().catch(() => `HTTP ${response.status}`);
        handlers.onError?.(new ApiError(response.status, msg));
        return;
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split('\n\n');
        buffer = frames.pop() || '';

        for (const frame of frames) {
          if (!frame.trim() || frame.startsWith(':')) continue;
          let eventName = 'message';
          const dataLines = [];
          for (const line of frame.split('\n')) {
            if (line.startsWith('event:')) {
              eventName = line.slice(6).trim();
            } else if (line.startsWith('data:')) {
              dataLines.push(line.slice(5).trim());
            }
          }
          if (!dataLines.length) continue;
          let payload;
          try {
            payload = JSON.parse(dataLines.join('\n'));
          } catch {
            continue;
          }
          if (eventName === 'snapshot') handlers.onSnapshot?.(payload);
          else if (eventName === 'node') handlers.onNode?.(payload);
          else if (eventName === 'log') handlers.onLog?.(payload);
          else if (eventName === 'done') handlers.onDone?.(payload);
          else if (eventName === 'error') handlers.onError?.(new Error(payload.error || 'Stream error'));
        }
      }
    } catch (err) {
      if (err?.name !== 'AbortError') {
        handlers.onError?.(err);
      }
    }
  })();

  return () => controller.abort();
}
