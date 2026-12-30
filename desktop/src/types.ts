export type PermissionMode = 'manual' | 'accept_edits' | 'plan' | 'bypass_permissions';
export type ProviderId = 'deepseek' | 'qwen';

export interface SessionSummary {
  session_id: string;
  provider?: ProviderId;
  title?: string;
  project_path: string;
  project_name: string;
  permission_mode: PermissionMode;
  is_worktree_enabled: boolean;
  worktree_path: string;
  worktree_branch: string;
  base_ref: string;
  effective_path: string;
  message_count?: number;
  created_at?: string;
  updated_at?: string;
}

export interface WorkspaceDiffFile {
  path: string;
  status: string;
  diff: string;
}

export interface WorkspaceDiffResponse {
  is_git: boolean;
  has_workspace: boolean;
  workspace_path?: string;
  branch: string;
  is_worktree_enabled: boolean;
  worktree_branch?: string;
  file_count?: number;
  files: WorkspaceDiffFile[];
  stat: string;
  full_diff: string;
}

export interface StoredMessage {
  id: number;
  session_slug: string;
  role: 'user' | 'assistant' | 'tool' | string;
  message: string;
  thinking: string | null;
  model: string;
  url: string;
  created_at: string;
}

export interface BrowserStatus {
  provider: string;
  running: boolean;
  headless: boolean;
  logged_in: boolean;
  busy: boolean;
  needs_human_action: boolean;
  human_action_reason: 'login_required' | 'verification_required' | string | null;
  current_url: string;
  session_id: string | null;
  profile_dir: string;
  browser_channel: string;
  last_error: string | null;
  supported_providers?: string[];
}

export interface WorktreeStatus {
  is_git?: boolean;
  is_worktree_enabled?: boolean;
  is_worktree_active?: boolean;
  worktree_path?: string;
  branch?: string;
  base_ref?: string;
  has_uncommitted_changes?: boolean;
  uncommitted_files?: string[];
  commits_ahead?: number;
  shortstat?: string;
}

export interface ToolEventItem {
  id: string;
  tool: string;
  params: Record<string, unknown>;
  status: 'running' | 'success' | 'error' | 'denied';
  output?: unknown;
  error?: string | null;
  diff_preview?: string | null;
  step?: number;
}

export interface PendingApprovalItem {
  index: number;
  approval_id: string;
  tool: string;
  params: Record<string, unknown>;
  reason: string;
  mode: PermissionMode | string;
  diff_preview?: string | null;
}

export interface PendingApprovalBatch {
  session_id: string;
  step: number;
  mode: string;
  approval_items: PendingApprovalItem[];
  executed_so_far: Array<{
    tool: string;
    params: Record<string, unknown>;
    result: Record<string, unknown>;
  }>;
}

export interface HumanActionNotice {
  reason: 'login_required' | 'verification_required' | string;
  message: string;
  url?: string;
  headless?: boolean;
  pendingPrompt?: string;
}

export interface TimelineEntry {
  id: string;
  kind: 'user' | 'assistant' | 'tool' | 'system';
  text: string;
  thinking?: string;
  streaming?: boolean;
  toolData?: ToolEventItem;
  model?: string;
  source?: string;
  timestamp: string;
}

export interface RegisteredTool {
  name: string;
  description: string;
  category: string;
  parameters: Record<string, unknown>;
}

export interface AppSettings {
  message_delay_seconds: number;
  random_jitter_seconds: number;
  active_provider: ProviderId;
  default_permission_mode: PermissionMode;
  max_steps: number;
}

declare global {
  interface Window {
    circleDesktop?: {
      isElectron: boolean;
      platform: string;
      pickFolder: () => Promise<string | null>;
      getConfig: () => Promise<{ backendUrl: string; platform: string; isElectron: boolean }>;
      openExternal?: (url: string) => Promise<boolean>;
    };
  }
}
