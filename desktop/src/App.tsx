import { useCallback, useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  ArrowUp,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Folder,
  MessageSquare,
  Plus,
  Shield,
  Square,
} from 'lucide-react';
import { agentApi, browserApi, initApiBaseUrl, sessionsApi, settingsApi } from './api/client';
import { ApprovalMinimizedBar, ApprovalModal } from './components/ApprovalModal';
import { ChangesDrawer } from './components/ChangesDrawer';
import { CircleChatLoader, CircleLoader } from './components/CircleLoader';
import { HumanActionBanner } from './components/HumanActionBanner';
import { NewSessionModal } from './components/NewSessionModal';
import { PROVIDER_META, ProviderAvatar } from './components/ProviderAvatar';
import { SettingsModal } from './components/SettingsModal';
import { Sidebar } from './components/Sidebar';
import { ToolActivityGroup } from './components/ToolActivityGroup';
import { TopBar } from './components/TopBar';
import { WorktreeModal } from './components/WorktreeModal';
import type {
  AppSettings,
  BrowserStatus,
  HumanActionNotice,
  PendingApprovalBatch,
  PermissionMode,
  ProviderId,
  SessionSummary,
  StoredMessage,
  TimelineEntry,
  ToolEventItem,
} from './types';
import {
  extractToolCallsFromText,
  parseStoredToolResults,
  stripToolCallBlocks,
} from './utils/stripToolCalls';

function uid(prefix: string): string {
  return `${prefix}_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
}

function getSafeHref(rawHref?: string): string | null {
  if (!rawHref) return null;
  try {
    const parsed = new URL(rawHref.trim());
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:' || parsed.protocol === 'mailto:') {
      return parsed.toString();
    }
  } catch {
    // Ignore malformed or unsupported URLs
  }
  return null;
}

function handleExternalLinkClick(e: React.MouseEvent<HTMLAnchorElement>, rawHref?: string) {
  const safeHref = getSafeHref(rawHref);
  if (!safeHref) {
    e.preventDefault();
    return;
  }
  if (window.circleDesktop?.openExternal) {
    e.preventDefault();
    void window.circleDesktop.openExternal(safeHref);
  }
}

const URL_TOKEN_RE = /(https?:\/\/[^\s<>'"]+)/gi;
const TRAILING_PUNCT_RE = /[.,;:!?)}\]]+$/;

function renderTextWithLinks(text: string): React.ReactNode {
  if (!text || !text.includes('http')) return text;
  const parts = text.split(URL_TOKEN_RE);
  return parts.map((part, idx) => {
    if (idx % 2 === 1) {
      const punctMatch = TRAILING_PUNCT_RE.exec(part);
      const trailing = punctMatch ? punctMatch[0] : '';
      const cleanUrl = trailing ? part.slice(0, -trailing.length) : part;
      const safeHref = getSafeHref(cleanUrl);
      if (safeHref) {
        return (
          <span key={`lnk_${idx}`}>
            <a
              href={safeHref}
              target="_blank"
              rel="noopener noreferrer"
              dir="ltr"
              onClick={(e) => handleExternalLinkClick(e, safeHref)}
              className="text-[#e79d83] hover:text-[#f4b9a4] underline underline-offset-2 break-all cursor-pointer"
            >
              {cleanUrl}
            </a>
            {trailing}
          </span>
        );
      }
    }
    return <span key={`txt_${idx}`}>{part}</span>;
  });
}

function CodeBlockWithCopy({ className, children }: { className?: string; children?: React.ReactNode }) {
  const [copied, setCopied] = useState(false);
  const langMatch = /language-([a-zA-Z0-9_+-]+)/.exec(className || '');
  const lang = langMatch ? langMatch[1] : '';
  const codeText = String(children ?? '').replace(/\n$/, '');

  const handleCopy = () => {
    void navigator.clipboard.writeText(codeText).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    });
  };

  return (
    <div dir="ltr" className="my-3 rounded-xl border border-white/[0.08] bg-[#1a1918] overflow-hidden">
      <div className="flex items-center justify-between px-3.5 py-1.5 bg-white/[0.03] border-b border-white/[0.06] text-[11px] font-mono text-[#8f8d85]">
        <span>{lang || 'code'}</span>
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex items-center gap-1 hover:text-[#eceae4] transition-colors cursor-pointer"
        >
          {copied ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
          <span>{copied ? 'Copied' : 'Copy'}</span>
        </button>
      </div>
      <pre className="!m-0 !border-0 !rounded-none !bg-transparent p-3.5 overflow-x-auto text-[13px] leading-relaxed font-mono text-[#e5e2da]">
        <code>{codeText}</code>
      </pre>
    </div>
  );
}

function CopyMessageButton({ text, className = '' }: { text: string; className?: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = () => {
    if (!text) return;
    void navigator.clipboard.writeText(text).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    });
  };

  return (
    <button
      type="button"
      onClick={handleCopy}
      title={copied ? 'کپی شد' : 'کپی پیام'}
      aria-label={copied ? 'کپی شد' : 'کپی پیام'}
      className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] text-[#8f8d85] hover:text-[#eceae4] hover:bg-white/[0.06] transition-colors cursor-pointer ${className}`}
    >
      {copied ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
      <span>{copied ? 'کپی شد' : 'کپی'}</span>
    </button>
  );
}

function ThinkingBlock({ text, streaming }: { text: string; streaming?: boolean }) {
  const [open, setOpen] = useState(Boolean(streaming));

  useEffect(() => {
    if (streaming) setOpen(true);
  }, [streaming]);

  return (
    <div className="mb-3 rounded-xl border border-white/[0.07] bg-[#1f1e1d] overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center gap-2 px-3 py-2 text-left text-xs text-[#a8a69e] hover:text-[#eceae4] hover:bg-white/[0.03] transition-colors cursor-pointer"
      >
        {open ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
        <span className="font-medium">{streaming ? 'در حال فکر کردن...' : 'فرآیند تفکر'}</span>
        {streaming && <CircleLoader size="xs" className="ml-auto" label="در حال فکر کردن" />}
      </button>
      {open && (
        <div
          dir="auto"
          className="px-3.5 py-2.5 border-t border-white/[0.06] text-xs text-[#9e9c94] whitespace-pre-wrap leading-relaxed max-h-64 overflow-y-auto"
        >
          {text}
        </div>
      )}
    </div>
  );
}

const MODE_OPTIONS: Array<{ value: PermissionMode; label: string }> = [
  { value: 'manual', label: 'Manual' },
  { value: 'accept_edits', label: 'Accept Edits' },
  { value: 'plan', label: 'Plan' },
  { value: 'bypass_permissions', label: 'Bypass' },
];

export default function App() {
  const [backendOnline, setBackendOnline] = useState(false);
  const [toolCount, setToolCount] = useState(0);
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [activeSession, setActiveSession] = useState<SessionSummary | null>(null);
  const [timeline, setTimeline] = useState<TimelineEntry[]>([]);
  const [browserStatus, setBrowserStatus] = useState<BrowserStatus | null>(null);
  const [browserBusy, setBrowserBusy] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);

  const [diffOpen, setDiffOpen] = useState(false);
  const [diffFileCount, setDiffFileCount] = useState(0);
  const [diffRefreshTrigger, setDiffRefreshTrigger] = useState(0);

  const [promptInput, setPromptInput] = useState('');
  const [isRunning, setIsRunning] = useState(false);
  const [liveStatus, setLiveStatus] = useState('');
  const [pendingApproval, setPendingApproval] = useState<PendingApprovalBatch | null>(null);
  const [approvalMinimized, setApprovalMinimized] = useState(false);
  const [humanNotice, setHumanNotice] = useState<HumanActionNotice | null>(null);

  const [newSessionOpen, setNewSessionOpen] = useState(false);
  const [worktreeOpen, setWorktreeOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [appSettings, setAppSettings] = useState<AppSettings>(() => {
    let delay = 0;
    let jitter = 0;
    let activeProvider: ProviderId = 'deepseek';
    let defaultMode: PermissionMode = 'manual';
    let maxSteps = 12;
    try {
      const raw = window.localStorage.getItem('circle_message_delay_seconds');
      const parsed = raw !== null ? Number(raw) : 0;
      if (Number.isFinite(parsed) && parsed >= 0 && parsed <= 300) {
        delay = parsed;
      }
      const rawJitter = window.localStorage.getItem('circle_random_jitter_seconds');
      const parsedJitter = rawJitter !== null ? Number(rawJitter) : 0;
      if (Number.isFinite(parsedJitter) && parsedJitter >= 0 && parsedJitter <= 30) {
        jitter = parsedJitter;
      }
      const savedProv = window.localStorage.getItem('circle_active_provider');
      if (savedProv === 'qwen' || savedProv === 'deepseek') {
        activeProvider = savedProv;
      }
      const savedMode = window.localStorage.getItem('circle_default_permission_mode');
      if (
        savedMode === 'manual' ||
        savedMode === 'accept_edits' ||
        savedMode === 'plan' ||
        savedMode === 'bypass_permissions'
      ) {
        defaultMode = savedMode;
      }
      const rawSteps = window.localStorage.getItem('circle_max_steps');
      const parsedSteps = rawSteps !== null ? Number(rawSteps) : 12;
      if (Number.isFinite(parsedSteps) && parsedSteps >= 1 && parsedSteps <= 30) {
        maxSteps = Math.round(parsedSteps);
      }
    } catch {
      // Ignore storage access errors
    }
    return {
      message_delay_seconds: delay,
      random_jitter_seconds: jitter,
      active_provider: activeProvider,
      default_permission_mode: defaultMode,
      max_steps: maxSteps,
    };
  });

  const activeProvider: ProviderId = appSettings.active_provider;

  const abortRef = useRef<AbortController | null>(null);
  const scrollEndRef = useRef<HTMLDivElement>(null);
  const activeAssistantEntryIdRef = useRef<string | null>(null);
  const lastPromptRef = useRef<string>('');

  const hasProject = Boolean(activeSession?.project_path?.trim());

  const scrollToBottom = useCallback(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, []);

  useEffect(() => {
    if (timeline.length > 0) {
      scrollToBottom();
    }
  }, [timeline, pendingApproval, humanNotice, scrollToBottom]);

  const refreshDiffBadge = useCallback(async (session: SessionSummary | null) => {
    if (!session?.session_id || !session.project_path?.trim()) {
      setDiffFileCount(0);
      return;
    }
    try {
      const res = await sessionsApi.workspaceDiff(session.session_id);
      setDiffFileCount(res.files?.length ?? 0);
    } catch {
      setDiffFileCount(0);
    }
  }, []);

  const refreshSessions = useCallback(async (selectId?: string, preferredProvider?: ProviderId) => {
    try {
      const res = await sessionsApi.list();
      setSessions(res.sessions);
      setBackendOnline(true);
      if (selectId) {
        const found = res.sessions.find((s) => s.session_id === selectId);
        if (found) setActiveSession(found);
      } else {
        setActiveSession((prev) => {
          if (prev) {
            return res.sessions.find((s) => s.session_id === prev.session_id) || null;
          }
          if (preferredProvider) {
            return res.sessions.find((s) => (s.provider || 'deepseek') === preferredProvider) || null;
          }
          return res.sessions[0] || null;
        });
      }
    } catch {
      setBackendOnline(false);
    }
  }, []);

  const refreshBrowserStatus = useCallback(
    async (providerOverride?: ProviderId) => {
      const targetProvider = providerOverride || activeProvider;
      try {
        const st = await browserApi.status(targetProvider);
        setBrowserStatus(st);
        setBackendOnline(true);
        if (st.running && st.needs_human_action) {
          setHumanNotice((prev) => ({
            reason: st.human_action_reason || 'verification_required',
            message: prev?.message || 'نیاز به ورود یا حل کپچا در پنجره مرورگر',
            url: st.current_url,
            headless: st.headless,
            pendingPrompt: prev?.pendingPrompt,
          }));
        } else {
          setHumanNotice((prev) => (prev?.pendingPrompt ? prev : null));
        }
      } catch {
        setBackendOnline(false);
      }
    },
    [activeProvider]
  );

  const loadSessionMessages = useCallback(async (sessionId: string) => {
    try {
      const res = await sessionsApi.messages(sessionId);
      const mapped: TimelineEntry[] = [];
      let lastAssistantCalls: Array<{ tool: string; params: Record<string, unknown> }> = [];

      for (const m of res.messages as StoredMessage[]) {
        if (m.role === 'user') {
          lastAssistantCalls = [];
          mapped.push({
            id: `db_${m.id}`,
            kind: 'user',
            text: m.message,
            timestamp: m.created_at,
          });
          continue;
        }
        if (m.role === 'tool') {
          const parsedTools = parseStoredToolResults(m.message, `db_tool_${m.id}`, lastAssistantCalls);
          lastAssistantCalls = [];
          for (const t of parsedTools) {
            mapped.push({
              id: t.id,
              kind: 'tool',
              text: t.tool,
              timestamp: m.created_at,
              toolData: t,
            });
          }
          continue;
        }
        // Assistant message: capture raw tool call params for the following tool_result turn, then strip JSONs
        lastAssistantCalls = extractToolCallsFromText(m.message || '');
        const { cleanText } = stripToolCallBlocks(m.message || '');
        if (!cleanText && !m.thinking) {
          continue;
        }
        mapped.push({
          id: `db_${m.id}`,
          kind: 'assistant',
          text: cleanText,
          thinking: m.thinking || undefined,
          model: m.model,
          timestamp: m.created_at,
        });
      }

      setTimeline(mapped);
    } catch {
      setTimeline([]);
    }
  }, []);

  // One-time boot initialization
  useEffect(() => {
    let mounted = true;
    (async () => {
      await initApiBaseUrl();
      if (!mounted) return;
      let bootProvider: ProviderId = activeProvider;
      try {
        const cfg = await settingsApi.get();
        if (mounted) {
          const delay = Number(cfg.message_delay_seconds ?? 0);
          const normalizedDelay = Number.isFinite(delay) && delay >= 0 ? delay : 0;
          const jitterVal = Number(cfg.random_jitter_seconds ?? 0);
          const normalizedJitter = Number.isFinite(jitterVal) && jitterVal >= 0 ? jitterVal : 0;
          const normalizedProvider: ProviderId = cfg.active_provider === 'qwen' ? 'qwen' : 'deepseek';
          const normalizedMode: PermissionMode =
            cfg.default_permission_mode === 'accept_edits' ||
            cfg.default_permission_mode === 'plan' ||
            cfg.default_permission_mode === 'bypass_permissions'
              ? cfg.default_permission_mode
              : 'manual';
          const stepsVal = Number(cfg.max_steps ?? 12);
          const normalizedSteps = Number.isFinite(stepsVal) && stepsVal >= 1 && stepsVal <= 30 ? Math.round(stepsVal) : 12;
          bootProvider = normalizedProvider;
          setAppSettings({
            message_delay_seconds: normalizedDelay,
            random_jitter_seconds: normalizedJitter,
            active_provider: normalizedProvider,
            default_permission_mode: normalizedMode,
            max_steps: normalizedSteps,
          });
          try {
            window.localStorage.setItem('circle_message_delay_seconds', String(normalizedDelay));
            window.localStorage.setItem('circle_random_jitter_seconds', String(normalizedJitter));
            window.localStorage.setItem('circle_active_provider', normalizedProvider);
            window.localStorage.setItem('circle_default_permission_mode', normalizedMode);
            window.localStorage.setItem('circle_max_steps', String(normalizedSteps));
          } catch {
            // Ignore storage access errors
          }
        }
      } catch {
        // Backend may still be booting
      }
      if (!mounted) return;
      await Promise.all([
        refreshSessions(undefined, bootProvider),
        refreshBrowserStatus(bootProvider),
        sessionsApi
          .listTools()
          .then((r) => setToolCount(r.count))
          .catch(() => {}),
      ]);
    })();
    return () => {
      mounted = false;
    };
  }, []);

  // Periodic browser health polling when idle
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (!isRunning) {
        void refreshBrowserStatus();
      }
    }, 8000);
    return () => window.clearInterval(timer);
  }, [refreshBrowserStatus, isRunning]);

  // Load history & diff badge when switching active session
  useEffect(() => {
    if (activeSession?.session_id && !isRunning) {
      setPendingApproval(null);
      void loadSessionMessages(activeSession.session_id);
      void refreshDiffBadge(activeSession);
      if (!activeSession.project_path?.trim()) {
        setDiffOpen(false);
      }
    }
  }, [activeSession?.session_id]);

  // ------------------------------------------------------------------
  // Browser Controls
  // ------------------------------------------------------------------
  const handleStartBrowser = async (headless: boolean, providerOverride?: ProviderId) => {
    setBrowserBusy(true);
    const targetProv = providerOverride || activeProvider;
    try {
      const st = await browserApi.start(headless, targetProv);
      setBrowserStatus(st);
      if (st.logged_in && !st.needs_human_action) {
        setHumanNotice(null);
      } else if (st.needs_human_action) {
        setHumanNotice((prev) => ({
          reason: st.human_action_reason || 'login_required',
          message: 'لطفاً ورود یا کپچا را در پنجره باز شده انجام بده.',
          url: st.current_url,
          headless: st.headless,
          pendingPrompt: prev?.pendingPrompt,
        }));
      }
    } catch (err) {
      setTimeline((prev) => [
        ...prev,
        {
          id: uid('err'),
          kind: 'system',
          text: `Browser start error: ${err instanceof Error ? err.message : String(err)}`,
          timestamp: new Date().toISOString(),
        },
      ]);
    } finally {
      setBrowserBusy(false);
    }
  };

  const handleStopBrowser = async () => {
    setBrowserBusy(true);
    try {
      const st = await browserApi.stop(activeProvider);
      setBrowserStatus(st);
    } finally {
      setBrowserBusy(false);
    }
  };

  // ------------------------------------------------------------------
  // SSE Event Handler
  // ------------------------------------------------------------------
  const handleAgentSseEvent = useCallback(
    (eventName: string, data: Record<string, unknown>) => {
      if (eventName === 'run_start') {
        setLiveStatus('در حال شروع...');
        return;
      }

      if (eventName === 'turn_start') {
        const entryId = uid('asst');
        activeAssistantEntryIdRef.current = entryId;
        setLiveStatus(`مرحله ${String(data.step || 1)}`);
        setTimeline((prev) => [
          ...prev,
          {
            id: entryId,
            kind: 'assistant',
            text: '',
            thinking: '',
            streaming: true,
            timestamp: new Date().toISOString(),
          },
        ]);
        return;
      }

      if (eventName === 'status') {
        setLiveStatus(String(data.message || 'در حال دریافت پاسخ...'));
        return;
      }

      if (eventName === 'thinking') {
        const targetId = activeAssistantEntryIdRef.current;
        const acc = String(data.accumulated_thinking || '');
        if (targetId) {
          setTimeline((prev) =>
            prev.map((item) => (item.id === targetId ? { ...item, thinking: acc, streaming: true } : item))
          );
        }
        return;
      }

      if (eventName === 'content') {
        const targetId = activeAssistantEntryIdRef.current;
        const acc = String(data.accumulated_content || '');
        if (targetId) {
          setTimeline((prev) =>
            prev.map((item) => (item.id === targetId ? { ...item, text: acc, streaming: true } : item))
          );
        }
        return;
      }

      if (eventName === 'session_bound') {
        const newSid = String(data.session_id || '');
        if (newSid) {
          setActiveSession((prev) => (prev ? { ...prev, session_id: newSid } : prev));
          void refreshSessions(newSid);
        }
        return;
      }

      if (eventName === 'assistant_message') {
        const targetId = activeAssistantEntryIdRef.current;
        const rawText = String(data.message || '');
        const { cleanText } = stripToolCallBlocks(rawText);
        const finalThink = data.thinking ? String(data.thinking) : undefined;
        const model = String(data.model || '');
        const source = String(data.source || '');
        if (targetId) {
          setTimeline((prev) => {
            // If assistant response ONLY contained tool JSON blocks, drop the empty text bubble cleanly
            if (!cleanText && !finalThink) {
              return prev.filter((item) => item.id !== targetId);
            }
            return prev.map((item) =>
              item.id === targetId
                ? { ...item, text: cleanText, thinking: finalThink, model, source, streaming: false }
                : item
            );
          });
          activeAssistantEntryIdRef.current = null;
        }
        return;
      }

      if (eventName === 'tool_start') {
        const toolName = String(data.tool || 'tool');
        setLiveStatus(`در حال اجرای ${toolName}...`);
        const tId = uid('tool');
        setTimeline((prev) => [
          ...prev,
          {
            id: tId,
            kind: 'tool',
            text: toolName,
            timestamp: new Date().toISOString(),
            toolData: {
              id: tId,
              tool: toolName,
              params: (data.params as Record<string, unknown>) || {},
              status: 'running',
              diff_preview: data.diff_preview ? String(data.diff_preview) : null,
              step: Number(data.step || 0),
            },
          },
        ]);
        return;
      }

      if (eventName === 'tool_result') {
        const toolName = String(data.tool || 'tool');
        const success = Boolean(data.success);
        const denied = Boolean(data.denied);
        const nextStatus = denied ? 'denied' : success ? 'success' : 'error';

        if (toolName === 'edit_file' || toolName === 'write_file' || toolName === 'bash') {
          setDiffRefreshTrigger((n) => n + 1);
        }

        setTimeline((prev) => {
          const idx = [...prev]
            .reverse()
            .findIndex((it) => it.kind === 'tool' && it.toolData?.tool === toolName && it.toolData.status === 'running');
          if (idx !== -1) {
            const realIdx = prev.length - 1 - idx;
            const copy = [...prev];
            const existing = copy[realIdx];
            copy[realIdx] = {
              ...existing,
              toolData: {
                ...existing.toolData!,
                status: nextStatus,
                output: data.output,
                error: data.error ? String(data.error) : null,
                diff_preview: (data.diff_preview as string | null) ?? existing.toolData?.diff_preview,
              },
            };
            return copy;
          }
          const tId = uid('tool');
          return [
            ...prev,
            {
              id: tId,
              kind: 'tool',
              text: toolName,
              timestamp: new Date().toISOString(),
              toolData: {
                id: tId,
                tool: toolName,
                params: (data.params as Record<string, unknown>) || {},
                status: nextStatus,
                output: data.output,
                error: data.error ? String(data.error) : null,
                diff_preview: data.diff_preview ? String(data.diff_preview) : null,
              },
            },
          ];
        });
        return;
      }

      if (eventName === 'approval_required') {
        setLiveStatus('در انتظار تایید شما...');
        setApprovalMinimized(false);
        setPendingApproval(data as unknown as PendingApprovalBatch);
        return;
      }

      if (eventName === 'human_action_required') {
        const targetId = activeAssistantEntryIdRef.current;
        if (targetId) {
          setTimeline((prev) => prev.filter((item) => item.id !== targetId || item.text || item.thinking));
          activeAssistantEntryIdRef.current = null;
        }
        setLiveStatus('نیاز به تایید انسانی');
        setHumanNotice({
          reason: String(data.reason || 'verification_required'),
          message: String(data.message || 'Verification needed'),
          url: String(data.url || ''),
          headless: Boolean(data.headless),
          pendingPrompt: lastPromptRef.current || undefined,
        });
        return;
      }

      if (eventName === 'tool_feedback_sending') {
        setLiveStatus('ارسال خروجی ابزار به مدل...');
        return;
      }

      if (eventName === 'run_complete') {
        setLiveStatus('');
        const sid = String(data.session_id || '');
        void refreshSessions(sid || undefined);
        setDiffRefreshTrigger((n) => n + 1);
        return;
      }

      if (eventName === 'error') {
        const targetId = activeAssistantEntryIdRef.current;
        if (targetId) {
          setTimeline((prev) => prev.filter((item) => item.id !== targetId || item.text || item.thinking));
          activeAssistantEntryIdRef.current = null;
        }
        setTimeline((prev) => [
          ...prev,
          {
            id: uid('err'),
            kind: 'system',
            text: `Error: ${String(data.error || 'Unknown error')}`,
            timestamp: new Date().toISOString(),
          },
        ]);
        setLiveStatus('');
      }
    },
    [refreshSessions]
  );

  // Refresh diff count whenever trigger bumps
  useEffect(() => {
    if (diffRefreshTrigger > 0 && activeSession) {
      void refreshDiffBadge(activeSession);
    }
  }, [diffRefreshTrigger, activeSession, refreshDiffBadge]);

  // ------------------------------------------------------------------
  // Send Prompt & Resume Approvals
  // ------------------------------------------------------------------
  const sendPrompt = async (overrideMessage?: string) => {
    const message = (overrideMessage ?? promptInput).trim();
    if (!message || isRunning) return;

    // Auto-create a project-free General Chat if no session is active yet!
    let targetSession = activeSession;
    const runProvider: ProviderId = targetSession?.provider || activeProvider;
    if (!targetSession) {
      const newId = `session_${Math.random().toString(36).slice(2, 11)}`;
      const created = await sessionsApi.createOrUpdate({
        session_id: newId,
        provider: activeProvider,
        project_path: '',
        project_name: '',
        permission_mode: 'manual',
        is_worktree_enabled: false,
      });
      targetSession = created;
      setActiveSession(created);
      await refreshSessions(created.session_id);
    }

    if (!browserStatus?.running || browserStatus.provider !== runProvider) {
      setBrowserBusy(true);
      try {
        const st = await browserApi.start(false, runProvider);
        setBrowserStatus(st);
        if (st.needs_human_action || !st.logged_in) {
          lastPromptRef.current = message;
          setHumanNotice({
            reason: st.human_action_reason || 'login_required',
            message: 'پنجره مرورگر باز شد. لاگین یا کپچا را حل کن و روی ادامه بزن.',
            url: st.current_url,
            headless: st.headless,
            pendingPrompt: message,
          });
          setBrowserBusy(false);
          return;
        }
      } catch (err) {
        setBrowserBusy(false);
        setTimeline((prev) => [
          ...prev,
          {
            id: uid('err'),
            kind: 'system',
            text: `Could not start browser: ${err instanceof Error ? err.message : String(err)}`,
            timestamp: new Date().toISOString(),
          },
        ]);
        return;
      } finally {
        setBrowserBusy(false);
      }
    }

    lastPromptRef.current = message;
    if (!overrideMessage) {
      setPromptInput('');
      setTimeline((prev) => [
        ...prev,
        {
          id: uid('usr'),
          kind: 'user',
          text: message,
          timestamp: new Date().toISOString(),
        },
      ]);
    }

    setPendingApproval(null);
    setHumanNotice(null);
    setIsRunning(true);
    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await agentApi.run(
        {
          session_id: targetSession.session_id,
          message,
          provider: runProvider,
        },
        handleAgentSseEvent,
        controller.signal
      );
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        setTimeline((prev) => [
          ...prev,
          {
            id: uid('err'),
            kind: 'system',
            text: `Stream error: ${err instanceof Error ? err.message : String(err)}`,
            timestamp: new Date().toISOString(),
          },
        ]);
      }
    } finally {
      setIsRunning(false);
      setLiveStatus('');
      abortRef.current = null;
      void refreshBrowserStatus(runProvider);
      void refreshDiffBadge(targetSession);
    }
  };

  const handleApprovalDecisions = async (
    decisions: Array<{ approval_id: string; approved: boolean; tool: string }>
  ) => {
    if (!pendingApproval || isRunning) return;
    const batch = pendingApproval;
    const runProvider: ProviderId = activeSession?.provider || activeProvider;
    setPendingApproval(null);
    setIsRunning(true);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await agentApi.approve(
        {
          session_id: batch.session_id,
          provider: runProvider,
          decisions,
          executed_so_far: batch.executed_so_far || [],
        },
        handleAgentSseEvent,
        controller.signal
      );
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        setTimeline((prev) => [
          ...prev,
          {
            id: uid('err'),
            kind: 'system',
            text: `Approval resume error: ${err instanceof Error ? err.message : String(err)}`,
            timestamp: new Date().toISOString(),
          },
        ]);
      }
    } finally {
      setIsRunning(false);
      setLiveStatus('');
      abortRef.current = null;
      void refreshDiffBadge(activeSession);
    }
  };

  const handleStopRun = async () => {
    abortRef.current?.abort();
    const targetId = activeAssistantEntryIdRef.current;
    if (targetId) {
      setTimeline((prev) => prev.filter((item) => item.id !== targetId || item.text || item.thinking));
      activeAssistantEntryIdRef.current = null;
    }
    await browserApi.stopGeneration(activeSession?.provider || activeProvider).catch(() => {});
    setIsRunning(false);
    setLiveStatus('');
  };

  const applyActiveProvider = async (nextProvider: ProviderId, persistToBackend = true) => {
    if (persistToBackend) {
      try {
        const updated = await settingsApi.update({ active_provider: nextProvider });
        const normalizedProv: ProviderId = updated.active_provider === 'qwen' ? 'qwen' : 'deepseek';
        setAppSettings((prev) => ({
          ...prev,
          message_delay_seconds: Number(updated.message_delay_seconds ?? prev.message_delay_seconds ?? 0),
          random_jitter_seconds: Number(updated.random_jitter_seconds ?? prev.random_jitter_seconds ?? 0),
          active_provider: normalizedProv,
          default_permission_mode: updated.default_permission_mode || prev.default_permission_mode,
          max_steps: Number(updated.max_steps ?? prev.max_steps ?? 12),
        }));
      } catch {
        setAppSettings((prev) => ({ ...prev, active_provider: nextProvider }));
      }
    } else {
      setAppSettings((prev) => ({ ...prev, active_provider: nextProvider }));
    }
    try {
      window.localStorage.setItem('circle_active_provider', nextProvider);
    } catch {
      // Ignore storage access errors
    }
    void refreshBrowserStatus(nextProvider);
  };

  const handleSwitchProvider = async (nextProvider: ProviderId) => {
    if (isRunning || nextProvider === activeProvider) return;
    setHumanNotice(null);
    await applyActiveProvider(nextProvider, true);

    if (activeSession && (activeSession.provider || 'deepseek') !== nextProvider) {
      // If active session is an unused placeholder, re-tag it to the new provider; otherwise open fresh canvas
      if (timeline.length === 0 && activeSession.session_id.startsWith('session_')) {
        const updated = await sessionsApi.createOrUpdate({
          session_id: activeSession.session_id,
          provider: nextProvider,
          project_path: activeSession.project_path,
          project_name: activeSession.project_name,
          permission_mode: activeSession.permission_mode,
          is_worktree_enabled: activeSession.is_worktree_enabled,
        });
        setActiveSession(updated);
        void refreshSessions(updated.session_id);
      } else {
        setActiveSession(null);
        setTimeline([]);
        setPendingApproval(null);
      }
    }
  };

  const handleSelectSession = (session: SessionSummary) => {
    setActiveSession(session);
    const sessionProv: ProviderId = session.provider === 'qwen' ? 'qwen' : 'deepseek';
    if (sessionProv !== activeProvider) {
      void applyActiveProvider(sessionProv, true);
    }
  };

  const handleSaveSettings = async (next: AppSettings) => {
    const prevProvider = activeProvider;
    const updated = await settingsApi.update(next);
    const normalizedDelay = Number(updated.message_delay_seconds ?? next.message_delay_seconds ?? 0);
    const normalizedJitter = Number(updated.random_jitter_seconds ?? next.random_jitter_seconds ?? 0);
    const normalizedProv: ProviderId = updated.active_provider === 'qwen' ? 'qwen' : 'deepseek';
    const normalizedMode: PermissionMode = updated.default_permission_mode || next.default_permission_mode || 'manual';
    const normalizedSteps = Number(updated.max_steps ?? next.max_steps ?? 12);
    setAppSettings({
      message_delay_seconds: normalizedDelay,
      random_jitter_seconds: normalizedJitter,
      active_provider: normalizedProv,
      default_permission_mode: normalizedMode,
      max_steps: normalizedSteps,
    });
    try {
      window.localStorage.setItem('circle_message_delay_seconds', String(normalizedDelay));
      window.localStorage.setItem('circle_random_jitter_seconds', String(normalizedJitter));
      window.localStorage.setItem('circle_active_provider', normalizedProv);
      window.localStorage.setItem('circle_default_permission_mode', normalizedMode);
      window.localStorage.setItem('circle_max_steps', String(normalizedSteps));
    } catch {
      // Ignore storage access errors
    }
    if (normalizedProv !== prevProvider) {
      void refreshBrowserStatus(normalizedProv);
      if (activeSession && (activeSession.provider || 'deepseek') !== normalizedProv) {
        if (timeline.length === 0 && activeSession.session_id.startsWith('session_')) {
          const updatedSess = await sessionsApi.createOrUpdate({
            session_id: activeSession.session_id,
            provider: normalizedProv,
            project_path: activeSession.project_path,
            project_name: activeSession.project_name,
            permission_mode: activeSession.permission_mode,
            is_worktree_enabled: activeSession.is_worktree_enabled,
          });
          setActiveSession(updatedSess);
          void refreshSessions(updatedSess.session_id);
        } else {
          setActiveSession(null);
          setTimeline([]);
          setPendingApproval(null);
        }
      }
    }
  };

  const handleVerifyAndResumeHumanAction = async (switchBackToHeadless: boolean) => {
    setBrowserBusy(true);
    const targetProvider = activeSession?.provider || activeProvider;
    try {
      let st = await browserApi.status(targetProvider);
      if (switchBackToHeadless && st.logged_in && !st.needs_human_action) {
        st = await browserApi.start(true, targetProvider);
      }
      setBrowserStatus(st);

      if (st.logged_in && !st.needs_human_action) {
        const pendingPrompt = humanNotice?.pendingPrompt;
        setHumanNotice(null);
        setBrowserBusy(false);
        if (pendingPrompt) {
          await sendPrompt(pendingPrompt);
        }
      } else {
        setHumanNotice((prev) =>
          prev
            ? {
                ...prev,
                reason: st.human_action_reason || prev.reason,
                message: 'هنوز تایید انسانی یا لاگین کامل نشده است.',
              }
            : null
        );
      }
    } finally {
      setBrowserBusy(false);
    }
  };

  const handleCreateSession = async (data: {
    project_path: string;
    project_name: string;
    permission_mode: PermissionMode;
    is_worktree_enabled: boolean;
  }) => {
    const newId = `session_${Math.random().toString(36).slice(2, 11)}`;
    const created = await sessionsApi.createOrUpdate({
      session_id: newId,
      provider: activeProvider,
      ...data,
    });
    await refreshSessions(created.session_id);
    setActiveSession(created);
    setTimeline([]);
    setPendingApproval(null);
    if (browserStatus?.running && browserStatus.provider === activeProvider && browserStatus.logged_in) {
      await browserApi.newChat(activeProvider).catch(() => {});
    }
  };

  const handleNewChatInProject = async (projectPath: string, projectName: string) => {
    await handleCreateSession({
      project_path: projectPath,
      project_name: projectName,
      permission_mode: activeSession?.permission_mode || appSettings.default_permission_mode || 'manual',
      is_worktree_enabled: true,
    });
  };

  const handleDeleteSession = async (sessionId: string) => {
    await sessionsApi.delete(sessionId);
    if (activeSession?.session_id === sessionId) {
      setActiveSession(null);
      setTimeline([]);
    }
    await refreshSessions();
  };

  const handleModeChange = async (newMode: PermissionMode) => {
    if (!activeSession) return;
    await sessionsApi.updateMode(activeSession.session_id, newMode);
    setActiveSession((prev) => (prev ? { ...prev, permission_mode: newMode } : prev));
    void refreshSessions(activeSession.session_id);
  };

  const isEmptyWelcome = Boolean(activeSession) && timeline.length === 0;

  const composerElement = (
    <div className="mx-auto w-full max-w-3xl rounded-[22px] border border-white/[0.10] bg-[#30302e] focus-within:border-white/[0.18] transition-colors shadow-xl shadow-black/25">
      <textarea
        dir="auto"
        rows={isEmptyWelcome ? 3 : 2}
        value={promptInput}
        disabled={isRunning}
        onChange={(e) => setPromptInput(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            void sendPrompt();
          }
        }}
        placeholder="چطور می‌تونم کمکت کنم؟"
        className="w-full resize-none bg-transparent px-4 pt-3.5 pb-2 text-[14.5px] text-[#eceae4] placeholder:text-[#8f8d85] focus:outline-none max-h-48 leading-relaxed"
      />

      <div className="flex items-center justify-between gap-2 px-3 pb-2.5 pt-1">
        <div className="flex items-center gap-1.5 min-w-0">
          {hasProject && activeSession && (
            <div className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white/[0.05] hover:bg-white/[0.08] border border-white/[0.06] text-xs transition-colors">
              <Shield className="w-3 h-3 text-[#d97757]" />
              <select
                value={activeSession.permission_mode}
                onChange={(e) => void handleModeChange(e.target.value as PermissionMode)}
                className="bg-transparent text-xs text-[#d8d6ce] focus:outline-none cursor-pointer"
              >
                {MODE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value} className="bg-[#262624] text-[#eceae4]">
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          )}

          {hasProject && activeSession ? (
            <span
              dir="ltr"
              title={activeSession.effective_path || activeSession.project_path}
              className="hidden sm:inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-mono text-[#8f8d85] truncate max-w-[200px]"
            >
              <Folder className="w-3 h-3 shrink-0" />
              <span className="truncate">{activeSession.project_name}</span>
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] text-[#8f8d85]">
              <MessageSquare className="w-3 h-3 text-[#d97757]" />
              چت آزاد
            </span>
          )}

          {liveStatus && (
            <span className="inline-flex items-center gap-1.5 text-[11px] text-[#d97757] truncate max-w-[200px]">
              <CircleLoader size="xs" provider={activeSession?.provider || activeProvider} label={liveStatus} />
              <span className="truncate">{liveStatus}</span>
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <span className="hidden sm:inline-flex items-center gap-1.5 text-[11px] text-[#8f8d85]">
            <ProviderAvatar provider={activeSession?.provider || activeProvider} size="xs" />
            <span>{PROVIDER_META[activeSession?.provider || activeProvider].name}</span>
          </span>

          {isRunning ? (
            <button
              type="button"
              onClick={() => void handleStopRun()}
              title="توقف"
              className="w-8 h-8 rounded-full bg-[#d97757]/20 border border-[#d97757]/50 hover:bg-[#d97757]/30 text-[#d97757] flex items-center justify-center transition-colors cursor-pointer"
            >
              <Square className="w-3 h-3 fill-current" />
            </button>
          ) : (
            <button
              type="button"
              disabled={!promptInput.trim() || !backendOnline}
              onClick={() => void sendPrompt()}
              title="ارسال (Enter)"
              className="w-8 h-8 rounded-full bg-[#d97757] hover:bg-[#e48565] disabled:bg-white/[0.08] disabled:text-[#65635d] text-white flex items-center justify-center transition-colors cursor-pointer"
            >
              <ArrowUp className="w-4 h-4 stroke-[2.5]" />
            </button>
          )}
        </div>
      </div>
    </div>
  );

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[#262624] text-[#eceae4]">
      <Sidebar
        sessions={sessions}
        activeSessionId={activeSession?.session_id || null}
        activeProvider={activeProvider}
        backendOnline={backendOnline}
        browserStatus={browserStatus}
        toolCount={toolCount}
        messageDelaySeconds={appSettings.message_delay_seconds}
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed((v) => !v)}
        onSelectSession={handleSelectSession}
        onNewSessionClick={() => setNewSessionOpen(true)}
        onNewChatInProject={(p, n) => void handleNewChatInProject(p, n)}
        onDeleteSession={handleDeleteSession}
        onOpenSettings={() => setSettingsOpen(true)}
        onSwitchProvider={(p) => void handleSwitchProvider(p)}
      />

      <div className="flex-1 flex flex-col min-w-0">
        <TopBar
          activeSession={activeSession}
          browserStatus={browserStatus}
          browserBusy={browserBusy}
          sidebarCollapsed={sidebarCollapsed}
          diffOpen={diffOpen}
          diffFileCount={diffFileCount}
          onToggleSidebar={() => setSidebarCollapsed((v) => !v)}
          onToggleDiff={() => setDiffOpen((v) => !v)}
          onStartBrowser={handleStartBrowser}
          onStopBrowser={handleStopBrowser}
          onOpenWorktreeModal={() => setWorktreeOpen(true)}
        />

        <div className="flex-1 flex min-h-0 overflow-hidden">
          <div className="flex-1 flex flex-col min-w-0">
            {/* Main Canvas */}
            {!activeSession ? (
              <main className="flex-1 flex flex-col items-center justify-center px-6 text-center">
                <ProviderAvatar provider={activeProvider} size="lg" className="mb-4" />
                <h1 dir="rtl" className="font-claude-serif text-2xl text-[#eceae4] mb-2">
                  به Circle خوش اومدی
                </h1>
                <p dir="rtl" className="text-sm text-[#a8a69e] max-w-md mb-6 leading-relaxed">
                  می‌تونی همین الان یک چت آزاد شروع کنی یا یک پوشه پروژه وصل کنی تا ایجنت مستقیم روی کدت کار کنه.
                </p>
                <button
                  type="button"
                  onClick={() => setNewSessionOpen(true)}
                  className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-[#d97757] hover:bg-[#e48565] text-white text-sm font-medium transition-colors cursor-pointer"
                >
                  <Plus className="w-4 h-4 stroke-[2.5]" />
                  شروع چت جدید
                </button>
              </main>
            ) : isEmptyWelcome ? (
              <main className="flex-1 flex flex-col items-center justify-center px-4 md:px-8 pb-16">
                <div className="w-full max-w-3xl space-y-6">
                  <div className="flex flex-col items-center text-center space-y-3">
                    <ProviderAvatar provider={activeSession.provider || activeProvider} size="lg" />
                    <h1 dir="rtl" className="font-claude-serif text-[26px] text-[#eceae4] font-normal tracking-tight">
                      {hasProject ? (
                        <>
                          چطور می‌تونم روی <span className="text-[#e79d83]">{activeSession.project_name}</span> کمکت کنم؟
                        </>
                      ) : (
                        'چطور می‌تونم امروز کمکت کنم؟'
                      )}
                    </h1>
                  </div>

                  {humanNotice && (
                    <HumanActionBanner
                      notice={humanNotice}
                      busy={browserBusy}
                      onOpenVisibleBrowser={() => void handleStartBrowser(false)}
                      onVerifyAndResume={(toHeadless) => void handleVerifyAndResumeHumanAction(toHeadless)}
                      onDismiss={() => setHumanNotice(null)}
                    />
                  )}

                  {composerElement}
                </div>
              </main>
            ) : (
              <>
                <main className="flex-1 overflow-y-auto px-4 md:px-8 py-6">
                  <div className="mx-auto w-full max-w-3xl space-y-4">
                    {(() => {
                      const renderItems: Array<
                        | { type: 'tool-group'; id: string; items: ToolEventItem[] }
                        | { type: 'entry'; entry: TimelineEntry }
                      > = [];

                      for (const entry of timeline) {
                        if (entry.kind === 'tool' && entry.toolData) {
                          const prev = renderItems[renderItems.length - 1];
                          if (prev && prev.type === 'tool-group') {
                            prev.items.push(entry.toolData);
                          } else {
                            renderItems.push({
                              type: 'tool-group',
                              id: `tg_${entry.id}`,
                              items: [entry.toolData],
                            });
                          }
                        } else {
                          renderItems.push({ type: 'entry', entry });
                        }
                      }

                      return renderItems.map((block) => {
                        if (block.type === 'tool-group') {
                          return <ToolActivityGroup key={block.id} items={block.items} />;
                        }

                        const entry = block.entry;

                        if (entry.kind === 'system') {
                          return (
                            <div
                              key={entry.id}
                              className="text-center text-[11px] font-mono text-[#7a7871] py-1"
                            >
                              {entry.text}
                            </div>
                          );
                        }

                        if (entry.kind === 'user') {
                          return (
                            <div key={entry.id} className="group flex flex-col items-end gap-1">
                              <div
                                dir="auto"
                                className="max-w-[82%] rounded-2xl bg-[#30302e] border border-white/[0.06] px-4 py-3 text-[14.5px] text-[#eceae4] whitespace-pre-wrap leading-relaxed"
                              >
                                {renderTextWithLinks(entry.text)}
                              </div>
                              <div className="opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity px-1">
                                <CopyMessageButton text={entry.text} />
                              </div>
                            </div>
                          );
                        }

                        // Assistant message: strip raw tool-call JSONs even during live streaming!
                        const { cleanText, hasHiddenTools } = stripToolCallBlocks(entry.text || '');

                        if (!entry.streaming && !cleanText && !entry.thinking) {
                          return null;
                        }

                        const msgProvider: ProviderId =
                          (entry.model || '').toLowerCase().includes('qwen')
                            ? 'qwen'
                            : (entry.model || '').toLowerCase().includes('deepseek')
                            ? 'deepseek'
                            : activeSession?.provider || activeProvider;

                        return (
                          <div key={entry.id} className="group space-y-2">
                            <div className="flex items-start gap-3">
                              <div className="pt-0.5 shrink-0">
                                <ProviderAvatar provider={msgProvider} size="sm" />
                              </div>
                              <div className="flex-1 min-w-0">
                                {entry.thinking && (
                                  <ThinkingBlock text={entry.thinking} streaming={entry.streaming && !cleanText} />
                                )}
                                {cleanText ? (
                                  <>
                                    <div dir="auto" className="claude-prose">
                                      <ReactMarkdown
                                        remarkPlugins={[remarkGfm]}
                                        components={{
                                          a({ href, children, ...props }) {
                                            const safeHref = getSafeHref(href);
                                            if (!safeHref) {
                                              return <span>{children}</span>;
                                            }
                                            return (
                                              <a
                                                {...props}
                                                href={safeHref}
                                                target="_blank"
                                                rel="noopener noreferrer"
                                                onClick={(e) => handleExternalLinkClick(e, safeHref)}
                                                className="cursor-pointer hover:text-[#f0b097] transition-colors"
                                              >
                                                {children}
                                              </a>
                                            );
                                          },
                                          pre({ children }) {
                                            return <>{children}</>;
                                          },
                                          code({ className, children, ...props }) {
                                            const isBlock = Boolean(className) || String(children).includes('\n');
                                            if (isBlock) {
                                              return <CodeBlockWithCopy className={className}>{children}</CodeBlockWithCopy>;
                                            }
                                            return (
                                              <code className={className} {...props}>
                                                {children}
                                              </code>
                                            );
                                          },
                                        }}
                                      >
                                        {cleanText}
                                      </ReactMarkdown>
                                    </div>
                                    {!entry.streaming && (
                                      <div className="mt-1.5 flex items-center gap-1 opacity-65 group-hover:opacity-100 focus-within:opacity-100 transition-opacity">
                                        <CopyMessageButton text={cleanText} />
                                      </div>
                                    )}
                                  </>
                                ) : entry.streaming ? (
                                  <div className="py-1">
                                    <CircleChatLoader
                                      provider={msgProvider}
                                      text={
                                        hasHiddenTools
                                          ? 'در حال آماده‌سازی اجرای ابزار...'
                                          : liveStatus || 'در حال نوشتن پاسخ...'
                                      }
                                    />
                                  </div>
                                ) : null}
                              </div>
                            </div>
                          </div>
                        );
                      });
                    })()}

                    <div ref={scrollEndRef} />
                  </div>
                </main>

                {/* Bottom Floating Composer Dock */}
                <footer className="shrink-0 px-4 md:px-8 pb-4 pt-2 bg-gradient-to-t from-[#262624] via-[#262624] to-transparent">
                  {humanNotice && (
                    <HumanActionBanner
                      notice={humanNotice}
                      busy={browserBusy}
                      onOpenVisibleBrowser={() => void handleStartBrowser(false)}
                      onVerifyAndResume={(toHeadless) => void handleVerifyAndResumeHumanAction(toHeadless)}
                      onDismiss={() => setHumanNotice(null)}
                    />
                  )}

                  {pendingApproval && approvalMinimized && (
                    <ApprovalMinimizedBar
                      batch={pendingApproval}
                      onExpand={() => setApprovalMinimized(false)}
                    />
                  )}

                  {composerElement}
                </footer>
              </>
            )}
          </div>

          {/* Dedicated Changes / Diff Drawer */}
          <ChangesDrawer
            open={diffOpen && hasProject}
            session={activeSession}
            refreshTrigger={diffRefreshTrigger}
            onClose={() => setDiffOpen(false)}
            onOpenWorktreeModal={() => setWorktreeOpen(true)}
          />
        </div>
      </div>

      <NewSessionModal
        open={newSessionOpen}
        defaultPath={activeSession?.project_path || ''}
        defaultMode={appSettings.default_permission_mode}
        onClose={() => setNewSessionOpen(false)}
        onCreate={handleCreateSession}
      />

      <WorktreeModal
        open={worktreeOpen}
        session={activeSession}
        onClose={() => setWorktreeOpen(false)}
        onUpdated={() => {
          void refreshSessions(activeSession?.session_id);
          setDiffRefreshTrigger((n) => n + 1);
        }}
      />

      <SettingsModal
        open={settingsOpen}
        settings={appSettings}
        browserStatus={browserStatus}
        browserBusy={browserBusy}
        onClose={() => setSettingsOpen(false)}
        onSave={handleSaveSettings}
        onOpenVisibleBrowser={(prov) => void handleStartBrowser(false, prov)}
      />

      <ApprovalModal
        batch={pendingApproval}
        worktreeBranch={activeSession?.is_worktree_enabled ? activeSession.worktree_branch : undefined}
        disabled={isRunning}
        minimized={approvalMinimized}
        onMinimize={() => setApprovalMinimized(true)}
        onSubmitDecisions={handleApprovalDecisions}
      />
    </div>
  );
}
