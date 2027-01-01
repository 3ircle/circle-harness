import type {
  AppSettings,
  BrowserStatus,
  MemorySnapshot,
  PermissionMode,
  ProviderId,
  RegisteredTool,
  SessionSummary,
  SlashCommandItem,
  StoredMessage,
  WorkspaceDiffResponse,
  WorkspaceFileEntry,
  WorktreeStatus,
} from '../types';

const DEFAULT_BASE_URL = 'http://127.0.0.1:8000';

let resolvedBaseUrl = DEFAULT_BASE_URL;

export async function initApiBaseUrl(): Promise<string> {
  if (window.circleDesktop?.getConfig) {
    try {
      const cfg = await window.circleDesktop.getConfig();
      if (cfg?.backendUrl) {
        resolvedBaseUrl = cfg.backendUrl.replace(/\/$/, '');
      }
    } catch {
      // Fallback to default localhost URL
    }
  }
  return resolvedBaseUrl;
}

export function getApiBaseUrl(): string {
  return resolvedBaseUrl;
}

async function apiJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${resolvedBaseUrl}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers || {}),
    },
  });
  const text = await res.text();
  let data: unknown = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { raw: text };
  }
  if (!res.ok) {
    const errMsg =
      (typeof data === 'object' && data !== null && 'error' in data && String((data as { error: unknown }).error)) ||
      `HTTP ${res.status}`;
    throw new Error(errMsg);
  }
  return data as T;
}

// ------------------------------------------------------------------
// Global App Settings APIs
// ------------------------------------------------------------------
export const settingsApi = {
  get(): Promise<AppSettings> {
    return apiJson('/chat/settings/');
  },
  update(payload: Partial<AppSettings>): Promise<AppSettings> {
    return apiJson('/chat/settings/', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },
};

// ------------------------------------------------------------------
// Browser Engine Control APIs
// ------------------------------------------------------------------
export const browserApi = {
  status(provider = 'deepseek'): Promise<BrowserStatus> {
    return apiJson(`/browser/status/?provider=${encodeURIComponent(provider)}`);
  },
  start(headless = false, provider = 'deepseek'): Promise<BrowserStatus> {
    return apiJson('/browser/start/', {
      method: 'POST',
      body: JSON.stringify({ provider, headless }),
    });
  },
  stop(provider = 'deepseek'): Promise<BrowserStatus> {
    return apiJson('/browser/stop/', {
      method: 'POST',
      body: JSON.stringify({ provider }),
    });
  },
  newChat(provider = 'deepseek'): Promise<{ success: boolean; url: string; session_id: string | null }> {
    return apiJson('/browser/new-chat/', {
      method: 'POST',
      body: JSON.stringify({ provider }),
    });
  },
  stopGeneration(provider = 'deepseek'): Promise<{ stopped: boolean }> {
    return apiJson('/browser/stop-generation/', {
      method: 'POST',
      body: JSON.stringify({ provider }),
    });
  },
};

// ------------------------------------------------------------------
// Sessions, Tools, Memory, Commands, Files & Worktree APIs
// ------------------------------------------------------------------
export const sessionsApi = {
  list(): Promise<{ count: number; sessions: SessionSummary[] }> {
    return apiJson('/chat/sessions/');
  },
  createOrUpdate(payload: {
    session_id: string;
    provider?: ProviderId;
    project_path: string;
    project_name?: string;
    permission_mode?: PermissionMode;
    is_worktree_enabled?: boolean;
  }): Promise<SessionSummary & { status: string; system_prompt: string; filename: string }> {
    return apiJson('/chat/sessions/', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },
  messages(sessionId: string): Promise<{ session_id: string; count: number; messages: StoredMessage[] }> {
    return apiJson(`/chat/sessions/${encodeURIComponent(sessionId)}/messages/`);
  },
  delete(sessionId: string): Promise<{ deleted: boolean; session_id: string }> {
    return apiJson(`/chat/sessions/${encodeURIComponent(sessionId)}/`, {
      method: 'DELETE',
    });
  },
  clear(sessionId: string): Promise<{ cleared: boolean; session_id: string }> {
    return apiJson(`/chat/sessions/${encodeURIComponent(sessionId)}/clear/`, {
      method: 'POST',
      body: JSON.stringify({}),
    });
  },
  updateMode(sessionId: string, mode: PermissionMode): Promise<{ success: boolean; permission_mode: PermissionMode }> {
    return apiJson(`/chat/sessions/${encodeURIComponent(sessionId)}/mode/`, {
      method: 'POST',
      body: JSON.stringify({ mode }),
    });
  },
  listTools(): Promise<{ count: number; tools: RegisteredTool[] }> {
    return apiJson('/chat/tools/');
  },
  memory(sessionId: string): Promise<MemorySnapshot> {
    return apiJson(`/chat/sessions/${encodeURIComponent(sessionId)}/memory/`);
  },
  saveMemory(
    sessionId: string,
    payload: {
      key: string;
      title?: string;
      content: string;
      memory_type?: string;
      scope?: 'project' | 'global';
    }
  ): Promise<{ saved: boolean; snapshot: MemorySnapshot }> {
    return apiJson(`/chat/sessions/${encodeURIComponent(sessionId)}/memory/`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },
  saveCircleMd(sessionId: string, content: string): Promise<{ saved: boolean; path: string; snapshot: MemorySnapshot }> {
    return apiJson(`/chat/sessions/${encodeURIComponent(sessionId)}/memory/`, {
      method: 'POST',
      body: JSON.stringify({ action: 'save_circle_md', content }),
    });
  },
  deleteMemory(
    sessionId: string,
    key: string,
    scope: 'project' | 'global' = 'project'
  ): Promise<{ deleted: boolean; snapshot: MemorySnapshot }> {
    return apiJson(
      `/chat/sessions/${encodeURIComponent(sessionId)}/memory/?key=${encodeURIComponent(key)}&scope=${encodeURIComponent(scope)}`,
      { method: 'DELETE' }
    );
  },
  commands(sessionId: string): Promise<{ count: number; commands: SlashCommandItem[] }> {
    return apiJson(`/chat/sessions/${encodeURIComponent(sessionId)}/commands/`);
  },
  expandCommand(
    sessionId: string,
    name: string,
    args: string
  ): Promise<{
    name: string;
    kind: string;
    action: string;
    source: string;
    arguments: string;
    expanded_prompt: string;
  }> {
    return apiJson(`/chat/sessions/${encodeURIComponent(sessionId)}/commands/expand/`, {
      method: 'POST',
      body: JSON.stringify({ name, arguments: args }),
    });
  },
  files(
    sessionId: string,
    query = '',
    limit = 40
  ): Promise<{ count: number; files: WorkspaceFileEntry[] }> {
    return apiJson(
      `/chat/sessions/${encodeURIComponent(sessionId)}/files/?q=${encodeURIComponent(query)}&limit=${limit}`
    );
  },
  worktreeStatus(sessionId: string): Promise<WorktreeStatus> {
    return apiJson(`/chat/sessions/${encodeURIComponent(sessionId)}/worktree/status/`);
  },
  workspaceDiff(sessionId: string): Promise<WorkspaceDiffResponse> {
    return apiJson(`/chat/sessions/${encodeURIComponent(sessionId)}/diff/`);
  },
  worktreeDiff(sessionId: string): Promise<{ success: boolean; branch: string; stat: string; diff: string; error?: string }> {
    return apiJson(`/chat/sessions/${encodeURIComponent(sessionId)}/worktree/diff/`);
  },
  worktreeMerge(
    sessionId: string,
    strategy: 'squash' | 'ff' | 'merge' = 'squash',
    commitMessage?: string
  ): Promise<{ success: boolean; message?: string; error?: string; target_branch?: string }> {
    return apiJson(`/chat/sessions/${encodeURIComponent(sessionId)}/worktree/merge/`, {
      method: 'POST',
      body: JSON.stringify({ strategy, commit_message: commitMessage }),
    });
  },
  worktreeDiscard(sessionId: string): Promise<{ success: boolean; message?: string }> {
    return apiJson(`/chat/sessions/${encodeURIComponent(sessionId)}/worktree/discard/`, {
      method: 'POST',
      body: JSON.stringify({}),
    });
  },
};

// ------------------------------------------------------------------
// SSE Streaming Client for Agent Loop
// ------------------------------------------------------------------
export type SseEventHandler = (eventName: string, data: Record<string, unknown>) => void;

async function streamPostSse(
  path: string,
  body: Record<string, unknown>,
  onEvent: SseEventHandler,
  signal?: AbortSignal
): Promise<void> {
  const response = await fetch(`${resolvedBaseUrl}${path}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    },
    body: JSON.stringify(body),
    signal,
  });

  if (!response.ok || !response.body) {
    const errText = await response.text().catch(() => '');
    throw new Error(errText || `Stream request failed (HTTP ${response.status})`);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';

  const dispatchBlock = (block: string) => {
    const trimmed = block.trim();
    if (!trimmed) return;
    let evName = 'message';
    const dataLines: string[] = [];
    for (const line of trimmed.split(/\r?\n/)) {
      if (line.startsWith('event:')) {
        evName = line.slice(6).trim();
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trim());
      }
    }
    if (!dataLines.length) return;
    const rawData = dataLines.join('\n');
    try {
      const parsed = JSON.parse(rawData);
      onEvent(evName, parsed);
    } catch {
      onEvent(evName, { raw: rawData });
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let sepIndex = buffer.indexOf('\n\n');
    while (sepIndex !== -1) {
      const block = buffer.slice(0, sepIndex);
      buffer = buffer.slice(sepIndex + 2);
      dispatchBlock(block);
      sepIndex = buffer.indexOf('\n\n');
    }
  }

  if (buffer.trim()) {
    dispatchBlock(buffer);
  }
}

export const agentApi = {
  run(
    payload: {
      session_id: string;
      message: string;
      provider?: string;
      new_chat?: boolean;
      attach_system_prompt?: boolean | null;
      max_steps?: number;
    },
    onEvent: SseEventHandler,
    signal?: AbortSignal
  ): Promise<void> {
    return streamPostSse('/chat/agent/run/', payload, onEvent, signal);
  },

  approve(
    payload: {
      session_id: string;
      provider?: string;
      decisions: Array<{ approval_id: string; approved: boolean; tool?: string }>;
      executed_so_far: Array<Record<string, unknown>>;
      max_steps?: number;
    },
    onEvent: SseEventHandler,
    signal?: AbortSignal
  ): Promise<void> {
    return streamPostSse('/chat/agent/approve/', payload, onEvent, signal);
  },

  compact(
    payload: {
      session_id: string;
      provider?: string;
      instructions?: string;
    },
    onEvent: SseEventHandler,
    signal?: AbortSignal
  ): Promise<void> {
    return streamPostSse('/chat/agent/compact/', payload, onEvent, signal);
  },

  answer(
    payload: {
      session_id: string;
      provider?: string;
      interaction_id: string;
      answers: Record<string, unknown>;
      executed_so_far: Array<Record<string, unknown>>;
      max_steps?: number;
    },
    onEvent: SseEventHandler,
    signal?: AbortSignal
  ): Promise<void> {
    return streamPostSse('/chat/agent/answer/', payload, onEvent, signal);
  },

  planDecision(
    payload: {
      session_id: string;
      provider?: string;
      interaction_id: string;
      approved: boolean;
      target_mode?: 'accept_edits' | 'manual' | 'bypass_permissions';
      feedback?: string;
      executed_so_far: Array<Record<string, unknown>>;
      max_steps?: number;
    },
    onEvent: SseEventHandler,
    signal?: AbortSignal
  ): Promise<void> {
    return streamPostSse('/chat/agent/plan-decision/', payload, onEvent, signal);
  },
};
