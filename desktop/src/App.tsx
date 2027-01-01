import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  ArrowUp,
  AtSign,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Folder,
  MessageSquare,
  Minimize2,
  Plus,
  Shield,
  Slash,
  Square,
} from 'lucide-react';
import { agentApi, browserApi, initApiBaseUrl, sessionsApi, settingsApi } from './api/client';
import { ApprovalMinimizedBar, ApprovalModal } from './components/ApprovalModal';
import { ChangesDrawer } from './components/ChangesDrawer';
import { CircleChatLoader, CircleLoader } from './components/CircleLoader';
import { ComposerMenu } from './components/ComposerMenu';
import { HumanActionBanner } from './components/HumanActionBanner';
import { MemoryModal } from './components/MemoryModal';
import { NewSessionModal } from './components/NewSessionModal';
import { PlanReviewCard } from './components/PlanReviewCard';
import { PROVIDER_META, ProviderAvatar } from './components/ProviderAvatar';
import { QuestionCard } from './components/QuestionCard';
import { SettingsModal } from './components/SettingsModal';
import { Sidebar } from './components/Sidebar';
import { TodoPanel } from './components/TodoPanel';
import { ToolActivityGroup } from './components/ToolActivityGroup';
import { TopBar } from './components/TopBar';
import { WorktreeModal } from './components/WorktreeModal';
import { applyThemeToDocument, normalizeTheme } from './themes';
import type {
  AppSettings,
  BrowserStatus,
  HumanActionNotice,
  PendingApprovalBatch,
  PendingPlanReview,
  PendingQuestionBatch,
  PermissionMode,
  ProviderId,
  SessionSummary,
  SlashCommandItem,
  StoredMessage,
  ThemeId,
  TimelineEntry,
  TodoItem,
  ToolEventItem,
  WorkspaceFileEntry,
} from './types';
import {
  extractToolCallsFromText,
  parseStoredToolResults,
  stripToolCallBlocks,
} from './utils/stripToolCalls';

function uid(prefix: string): string {
  return `${prefix}_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
}

function normalizeProvider(raw?: string | null): ProviderId {
  if (raw === 'qwen' || raw === 'zai' || raw === 'chatgpt' || raw === 'deepseek') {
    return raw;
  }
  return 'deepseek';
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
              className="text-accent-soft hover:text-fg-strong underline underline-offset-2 break-all cursor-pointer"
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
    <div dir="ltr" className="my-3 rounded-xl border border-tint/[0.09] bg-code overflow-hidden">
      <div className="flex items-center justify-between px-3.5 py-1.5 bg-tint/[0.03] border-b border-tint/[0.07] text-[11px] font-mono text-fg-muted">
        <span>{lang || 'code'}</span>
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex items-center gap-1 hover:text-fg transition-colors cursor-pointer"
        >
          {copied ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
          <span>{copied ? 'Copied' : 'Copy'}</span>
        </button>
      </div>
      <pre className="!m-0 !border-0 !rounded-none !bg-transparent p-3.5 overflow-x-auto text-[13px] leading-relaxed font-mono text-fg">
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
      className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] text-fg-muted hover:text-fg hover:bg-tint/[0.06] transition-colors cursor-pointer ${className}`}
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
    <div className="mb-3 rounded-xl border border-tint/[0.08] bg-sidebar overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center gap-2 px-3 py-2 text-left text-xs text-fg-secondary hover:text-fg hover:bg-tint/[0.04] transition-colors cursor-pointer"
      >
        {open ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
        <span className="font-medium">{streaming ? 'در حال فکر کردن...' : 'فرآیند تفکر'}</span>
        {streaming && <CircleLoader size="xs" className="ml-auto" label="در حال فکر کردن" />}
      </button>
      {open && (
        <div
          dir="auto"
          className="px-3.5 py-2.5 border-t border-tint/[0.07] text-xs text-fg-secondary whitespace-pre-wrap leading-relaxed max-h-64 overflow-y-auto"
        >
          {text}
        </div>
      )}
    </div>
  );
}

function CompactedBlock({ text }: { text: string }) {
  const [open, setOpen] = useState(false);

  return (
    <div className="my-3 rounded-2xl border border-sky-400/25 bg-sky-500/[0.06] overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center justify-between gap-2 px-4 py-2.5 text-xs text-sky-400 hover:bg-tint/[0.03] transition-colors cursor-pointer"
      >
        <div className="flex items-center gap-2 min-w-0">
          <Minimize2 className="w-3.5 h-3.5 text-sky-400 shrink-0" />
          <span className="font-medium">کانتکست فشرده‌سازی شد — پیام بعدی در چت تازه ادامه می‌یابد</span>
        </div>
        <span className="inline-flex items-center gap-1 text-[11px] text-sky-400/80 shrink-0">
          {open ? 'بستن خلاصه' : 'مشاهده خلاصه'}
          {open ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
        </span>
      </button>
      {open && (
        <div
          dir="auto"
          className="px-4 py-3 border-t border-sky-400/15 text-xs text-fg claude-prose max-h-72 overflow-y-auto"
        >
          <ReactMarkdown remarkPlugins={[remarkGfm]}>{text}</ReactMarkdown>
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
  const [pendingQuestion, setPendingQuestion] = useState<PendingQuestionBatch | null>(null);
  const [pendingPlanReview, setPendingPlanReview] = useState<PendingPlanReview | null>(null);
  const [humanNotice, setHumanNotice] = useState<HumanActionNotice | null>(null);

  const [todos, setTodos] = useState<TodoItem[]>([]);
  const [todosOpen, setTodosOpen] = useState(true);
  const [memoryOpen, setMemoryOpen] = useState(false);

  const [slashCommands, setSlashCommands] = useState<SlashCommandItem[]>([]);
  const [mentionFiles, setMentionFiles] = useState<WorkspaceFileEntry[]>([]);
  const [menuMode, setMenuMode] = useState<'slash' | 'mention' | null>(null);
  const [menuQuery, setMenuQuery] = useState('');
  const [menuIndex, setMenuIndex] = useState(0);
  const [mentionRange, setMentionRange] = useState<{ start: number; end: number } | null>(null);

  const [newSessionOpen, setNewSessionOpen] = useState(false);
  const [worktreeOpen, setWorktreeOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [appSettings, setAppSettings] = useState<AppSettings>(() => {
    let delay = 0;
    let jitter = 0;
    let activeProvider: ProviderId = 'deepseek';
    let defaultMode: PermissionMode = 'manual';
    let maxSteps = 12;
    let theme: ThemeId = 'claude';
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
      if (savedProv === 'qwen' || savedProv === 'zai' || savedProv === 'chatgpt' || savedProv === 'deepseek') {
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
      theme = normalizeTheme(window.localStorage.getItem('circle_theme'));
    } catch {
      // Ignore storage access errors
    }
    return {
      message_delay_seconds: delay,
      random_jitter_seconds: jitter,
      active_provider: activeProvider,
      default_permission_mode: defaultMode,
      max_steps: maxSteps,
      theme,
    };
  });

  // Keep document theme, color-scheme meta & Electron titlebar overlay synced
  useEffect(() => {
    applyThemeToDocument(appSettings.theme);
  }, [appSettings.theme]);

  // Sync theme across tabs/windows if changed in localStorage
  useEffect(() => {
    const onStorage = (ev: StorageEvent) => {
      if (ev.key === 'circle_theme' && ev.newValue) {
        const nextTheme = normalizeTheme(ev.newValue);
        setAppSettings((prev) => (prev.theme === nextTheme ? prev : { ...prev, theme: nextTheme }));
      }
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, []);

  const activeProvider: ProviderId = appSettings.active_provider;

  const abortRef = useRef<AbortController | null>(null);
  const scrollEndRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const activeAssistantEntryIdRef = useRef<string | null>(null);
  const lastPromptRef = useRef<string>('');

  const hasProject = Boolean(activeSession?.project_path?.trim());

  const filteredCommands = useMemo(() => {
    if (menuMode !== 'slash') return [];
    const q = menuQuery.trim().toLowerCase();
    if (!q) return slashCommands;
    return slashCommands.filter(
      (c) => c.name.toLowerCase().includes(q) || c.description.toLowerCase().includes(q)
    );
  }, [menuMode, menuQuery, slashCommands]);

  const scrollToBottom = useCallback(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, []);

  useEffect(() => {
    if (timeline.length > 0) {
      scrollToBottom();
    }
  }, [timeline, pendingApproval, pendingQuestion, pendingPlanReview, humanNotice, scrollToBottom]);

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
        if (m.role === 'compact') {
          lastAssistantCalls = [];
          mapped.push({
            id: `db_${m.id}`,
            kind: 'compact',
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
          const normalizedProvider: ProviderId = normalizeProvider(cfg.active_provider);
          const normalizedMode: PermissionMode =
            cfg.default_permission_mode === 'accept_edits' ||
            cfg.default_permission_mode === 'plan' ||
            cfg.default_permission_mode === 'bypass_permissions'
              ? cfg.default_permission_mode
              : 'manual';
          const stepsVal = Number(cfg.max_steps ?? 12);
          const normalizedSteps = Number.isFinite(stepsVal) && stepsVal >= 1 && stepsVal <= 30 ? Math.round(stepsVal) : 12;
          const normalizedTheme = normalizeTheme(cfg.theme);
          bootProvider = normalizedProvider;
          setAppSettings({
            message_delay_seconds: normalizedDelay,
            random_jitter_seconds: normalizedJitter,
            active_provider: normalizedProvider,
            default_permission_mode: normalizedMode,
            max_steps: normalizedSteps,
            theme: normalizedTheme,
          });
          try {
            window.localStorage.setItem('circle_message_delay_seconds', String(normalizedDelay));
            window.localStorage.setItem('circle_random_jitter_seconds', String(normalizedJitter));
            window.localStorage.setItem('circle_active_provider', normalizedProvider);
            window.localStorage.setItem('circle_default_permission_mode', normalizedMode);
            window.localStorage.setItem('circle_max_steps', String(normalizedSteps));
            window.localStorage.setItem('circle_theme', normalizedTheme);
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

  // Load history, todos, commands & diff badge when switching active session
  useEffect(() => {
    if (activeSession?.session_id && !isRunning) {
      setPendingApproval(null);
      setPendingQuestion(null);
      setPendingPlanReview(null);
      setTodos(activeSession.todos || []);
      void loadSessionMessages(activeSession.session_id);
      void refreshDiffBadge(activeSession);
      void sessionsApi
        .commands(activeSession.session_id)
        .then((res) => setSlashCommands(res.commands || []))
        .catch(() => setSlashCommands([]));
      if (!activeSession.project_path?.trim()) {
        setDiffOpen(false);
      }
    } else if (!activeSession) {
      setTodos([]);
      setSlashCommands([]);
    }
  }, [activeSession?.session_id]);

  // Fetch matching workspace files when `@` mention menu is open
  useEffect(() => {
    if (menuMode !== 'mention' || !activeSession?.session_id || !hasProject) {
      setMentionFiles([]);
      return;
    }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      void sessionsApi
        .files(activeSession.session_id, menuQuery, 40)
        .then((res) => {
          if (!cancelled) {
            setMentionFiles(res.files || []);
            setMenuIndex(0);
          }
        })
        .catch(() => {
          if (!cancelled) setMentionFiles([]);
        });
    }, 80);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [menuMode, menuQuery, activeSession?.session_id, hasProject]);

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

      if (eventName === 'todo_update') {
        const nextTodos = Array.isArray(data.todos) ? (data.todos as TodoItem[]) : [];
        setTodos(nextTodos);
        setTodosOpen(true);
        return;
      }

      if (eventName === 'user_question_required') {
        setLiveStatus('در انتظار پاسخ شما...');
        setPendingQuestion(data as unknown as PendingQuestionBatch);
        return;
      }

      if (eventName === 'plan_review_required') {
        setLiveStatus('در انتظار تایید پلن اجرا...');
        setPendingPlanReview(data as unknown as PendingPlanReview);
        return;
      }

      if (eventName === 'mode_changed') {
        const nextMode = String(data.permission_mode || '') as PermissionMode;
        if (nextMode) {
          setActiveSession((prev) => (prev ? { ...prev, permission_mode: nextMode } : prev));
        }
        return;
      }

      if (eventName === 'compact_start') {
        setLiveStatus('در حال فشرده‌سازی کانتکست مکالمه...');
        return;
      }

      if (eventName === 'compact_complete') {
        const summary = String(data.summary || '');
        if (summary) {
          setTimeline((prev) => [
            ...prev,
            {
              id: uid('cmp'),
              kind: 'compact',
              text: summary,
              timestamp: new Date().toISOString(),
            },
          ]);
        }
        setLiveStatus('');
        const sid = String(data.session_id || '');
        void refreshSessions(sid || undefined);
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
  // Composer Autocomplete (`/` Slash Commands & `@` Workspace Files)
  // ------------------------------------------------------------------
  const handlePromptChange = (val: string, caretPos?: number) => {
    setPromptInput(val);
    const caret = caretPos ?? val.length;
    const beforeCaret = val.slice(0, caret);

    // 1. Slash command at start of input (single token before first space)
    if (beforeCaret.startsWith('/') && !/\s/.test(beforeCaret)) {
      setMenuMode('slash');
      setMenuQuery(beforeCaret.slice(1));
      setMenuIndex(0);
      setMentionRange(null);
      return;
    }

    // 2. @file mention anywhere (preceded by start or whitespace/open bracket)
    if (hasProject) {
      const m = /(?:^|[\s(\[{])@([A-Za-z0-9_.\-/\\]*)$/.exec(beforeCaret);
      if (m) {
        const atIndex = beforeCaret.lastIndexOf('@');
        setMenuMode('mention');
        setMenuQuery(m[1] || '');
        setMenuIndex(0);
        setMentionRange({ start: atIndex, end: caret });
        return;
      }
    }

    setMenuMode(null);
    setMenuQuery('');
    setMentionRange(null);
  };

  const handleSelectSlashCommand = (cmd: SlashCommandItem) => {
    setMenuMode(null);
    setMenuQuery('');
    if (cmd.action === 'memory') {
      setPromptInput('');
      setMemoryOpen(true);
      return;
    }
    if (cmd.action === 'todos') {
      setPromptInput('');
      setTodosOpen((v) => !v);
      return;
    }
    if (cmd.action === 'clear') {
      setPromptInput('');
      void handleClearSession();
      return;
    }
    if (cmd.argument_hint) {
      setPromptInput(`/${cmd.name} `);
      textareaRef.current?.focus();
    } else {
      setPromptInput('');
      void sendPrompt(`/${cmd.name}`);
    }
  };

  const handleSelectMentionFile = (file: WorkspaceFileEntry) => {
    if (!mentionRange) return;
    const formatted = file.path.includes(' ') ? `@"${file.path}" ` : `@${file.path} `;
    const nextVal =
      promptInput.slice(0, mentionRange.start) + formatted + promptInput.slice(mentionRange.end);
    setPromptInput(nextVal);
    setMenuMode(null);
    setMenuQuery('');
    setMentionRange(null);
    window.setTimeout(() => {
      const el = textareaRef.current;
      if (el) {
        const nextPos = mentionRange.start + formatted.length;
        el.focus();
        el.setSelectionRange(nextPos, nextPos);
      }
    }, 0);
  };

  // ------------------------------------------------------------------
  // Context Compaction (`/compact`) & Session Clear (`/clear`)
  // ------------------------------------------------------------------
  const ensureBrowserReady = async (runProvider: ProviderId, pendingPromptForNotice?: string): Promise<boolean> => {
    if (browserStatus?.running && browserStatus.provider === runProvider) {
      return true;
    }
    setBrowserBusy(true);
    try {
      const st = await browserApi.start(false, runProvider);
      setBrowserStatus(st);
      if (st.needs_human_action || !st.logged_in) {
        if (pendingPromptForNotice) lastPromptRef.current = pendingPromptForNotice;
        setHumanNotice({
          reason: st.human_action_reason || 'login_required',
          message: 'پنجره مرورگر باز شد. لاگین یا کپچا را حل کن و روی ادامه بزن.',
          url: st.current_url,
          headless: st.headless,
          pendingPrompt: pendingPromptForNotice,
        });
        return false;
      }
      return true;
    } catch (err) {
      setTimeline((prev) => [
        ...prev,
        {
          id: uid('err'),
          kind: 'system',
          text: `Could not start browser: ${err instanceof Error ? err.message : String(err)}`,
          timestamp: new Date().toISOString(),
        },
      ]);
      return false;
    } finally {
      setBrowserBusy(false);
    }
  };

  const handleCompactSession = async (instructions = '') => {
    if (!activeSession || isRunning) return;
    if (timeline.length === 0) {
      setTimeline((prev) => [
        ...prev,
        {
          id: uid('sys'),
          kind: 'system',
          text: 'پیامی برای فشرده‌سازی وجود ندارد.',
          timestamp: new Date().toISOString(),
        },
      ]);
      return;
    }

    const runProvider: ProviderId = activeSession.provider || activeProvider;
    const ready = await ensureBrowserReady(runProvider);
    if (!ready) return;

    setPendingApproval(null);
    setPendingQuestion(null);
    setPendingPlanReview(null);
    setHumanNotice(null);
    setIsRunning(true);
    setLiveStatus('در حال فشرده‌سازی کانتکست...');

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await agentApi.compact(
        {
          session_id: activeSession.session_id,
          provider: runProvider,
          instructions,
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
            text: `Compact error: ${err instanceof Error ? err.message : String(err)}`,
            timestamp: new Date().toISOString(),
          },
        ]);
      }
    } finally {
      setIsRunning(false);
      setLiveStatus('');
      abortRef.current = null;
      void refreshBrowserStatus(runProvider);
    }
  };

  const handleClearSession = async () => {
    if (!activeSession || isRunning) return;
    try {
      await sessionsApi.clear(activeSession.session_id);
      setTimeline([]);
      setTodos([]);
      setPendingApproval(null);
      setPendingQuestion(null);
      setPendingPlanReview(null);
      const runProvider: ProviderId = activeSession.provider || activeProvider;
      if (browserStatus?.running && browserStatus.provider === runProvider && browserStatus.logged_in) {
        await browserApi.newChat(runProvider).catch(() => {});
      }
      void refreshSessions(activeSession.session_id);
    } catch (err) {
      setTimeline((prev) => [
        ...prev,
        {
          id: uid('err'),
          kind: 'system',
          text: `Clear error: ${err instanceof Error ? err.message : String(err)}`,
          timestamp: new Date().toISOString(),
        },
      ]);
    }
  };

  // ------------------------------------------------------------------
  // Send Prompt & Resume Approvals / Questions / Plan Reviews
  // ------------------------------------------------------------------
  const sendPrompt = async (overrideMessage?: string) => {
    const rawMessage = (overrideMessage ?? promptInput).trim();
    if (!rawMessage || isRunning) return;

    setMenuMode(null);
    setMenuQuery('');
    setMentionRange(null);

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

    // Intercept Slash Commands & Skills (`/command [args]`)
    let displayMessage = rawMessage;
    let promptToSend = rawMessage;

    const slashMatch = /^\/([a-zA-Z0-9_:\-]+)(?:\s+([\s\S]*))?$/.exec(rawMessage);
    if (slashMatch) {
      const cmdName = slashMatch[1].toLowerCase();
      const cmdArgs = (slashMatch[2] || '').trim();

      if (cmdName === 'compact') {
        if (!overrideMessage) setPromptInput('');
        await handleCompactSession(cmdArgs);
        return;
      }
      if (cmdName === 'memory') {
        if (!overrideMessage) setPromptInput('');
        setMemoryOpen(true);
        return;
      }
      if (cmdName === 'todos') {
        if (!overrideMessage) setPromptInput('');
        setTodosOpen((v) => !v);
        if (todos.length === 0) {
          setTimeline((prev) => [
            ...prev,
            {
              id: uid('sys'),
              kind: 'system',
              text: 'در این سشن هنوز تسکی توسط ایجنت ثبت نشده است.',
              timestamp: new Date().toISOString(),
            },
          ]);
        }
        return;
      }
      if (cmdName === 'clear') {
        if (!overrideMessage) setPromptInput('');
        await handleClearSession();
        return;
      }
      if (cmdName === 'plan') {
        if (!overrideMessage) setPromptInput('');
        await sessionsApi.updateMode(targetSession.session_id, 'plan');
        targetSession = { ...targetSession, permission_mode: 'plan' };
        setActiveSession(targetSession);
        if (!cmdArgs) {
          setTimeline((prev) => [
            ...prev,
            {
              id: uid('sys'),
              kind: 'system',
              text: 'حالت Plan Mode فعال شد. حالا تسکت رو بنویس تا ایجنت اول پلن بسازه.',
              timestamp: new Date().toISOString(),
            },
          ]);
          return;
        }
        displayMessage = `/plan ${cmdArgs}`;
        promptToSend = cmdArgs;
      } else {
        // Try expanding built-in prompt commands (`/init`, `/review`) or custom commands/skills
        try {
          const expanded = await sessionsApi.expandCommand(targetSession.session_id, cmdName, cmdArgs);
          if (expanded.action === 'prompt' && expanded.expanded_prompt) {
            displayMessage = rawMessage;
            promptToSend = expanded.expanded_prompt;
          }
        } catch {
          // Unknown slash command: pass through as normal text
        }
      }
    }

    const ready = await ensureBrowserReady(runProvider, rawMessage);
    if (!ready) return;

    lastPromptRef.current = promptToSend;
    if (!overrideMessage) {
      setPromptInput('');
    }
    setTimeline((prev) => [
      ...prev,
      {
        id: uid('usr'),
        kind: 'user',
        text: displayMessage,
        timestamp: new Date().toISOString(),
      },
    ]);

    setPendingApproval(null);
    setPendingQuestion(null);
    setPendingPlanReview(null);
    setHumanNotice(null);
    setIsRunning(true);
    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await agentApi.run(
        {
          session_id: targetSession.session_id,
          message: promptToSend,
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

  const handleQuestionSubmit = async (answers: Record<string, unknown>) => {
    if (!pendingQuestion || isRunning) return;
    const batch = pendingQuestion;
    const runProvider: ProviderId = activeSession?.provider || activeProvider;
    setPendingQuestion(null);
    setIsRunning(true);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await agentApi.answer(
        {
          session_id: batch.session_id,
          provider: runProvider,
          interaction_id: batch.interaction_id,
          answers,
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
            text: `Answer resume error: ${err instanceof Error ? err.message : String(err)}`,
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

  const handlePlanDecision = async (decision: {
    approved: boolean;
    target_mode: 'accept_edits' | 'manual' | 'bypass_permissions';
    feedback: string;
  }) => {
    if (!pendingPlanReview || isRunning) return;
    const review = pendingPlanReview;
    const runProvider: ProviderId = activeSession?.provider || activeProvider;
    setPendingPlanReview(null);
    setIsRunning(true);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await agentApi.planDecision(
        {
          session_id: review.session_id,
          provider: runProvider,
          interaction_id: review.interaction_id,
          approved: decision.approved,
          target_mode: decision.target_mode,
          feedback: decision.feedback,
          executed_so_far: review.executed_so_far || [],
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
            text: `Plan decision error: ${err instanceof Error ? err.message : String(err)}`,
            timestamp: new Date().toISOString(),
          },
        ]);
      }
    } finally {
      setIsRunning(false);
      setLiveStatus('');
      abortRef.current = null;
      void refreshDiffBadge(activeSession);
      void refreshSessions(review.session_id);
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
        const normalizedProv: ProviderId = normalizeProvider(updated.active_provider);
        setAppSettings((prev) => ({
          ...prev,
          message_delay_seconds: Number(updated.message_delay_seconds ?? prev.message_delay_seconds ?? 0),
          random_jitter_seconds: Number(updated.random_jitter_seconds ?? prev.random_jitter_seconds ?? 0),
          active_provider: normalizedProv,
          default_permission_mode: updated.default_permission_mode || prev.default_permission_mode,
          max_steps: Number(updated.max_steps ?? prev.max_steps ?? 12),
          theme: normalizeTheme(updated.theme ?? prev.theme),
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
    const sessionProv: ProviderId = normalizeProvider(session.provider);
    if (sessionProv !== activeProvider) {
      void applyActiveProvider(sessionProv, true);
    }
  };

  const handleSaveSettings = async (next: AppSettings) => {
    const prevProvider = activeProvider;
    const updated = await settingsApi.update(next);
    const normalizedDelay = Number(updated.message_delay_seconds ?? next.message_delay_seconds ?? 0);
    const normalizedJitter = Number(updated.random_jitter_seconds ?? next.random_jitter_seconds ?? 0);
    const normalizedProv: ProviderId = normalizeProvider(updated.active_provider);
    const normalizedMode: PermissionMode = updated.default_permission_mode || next.default_permission_mode || 'manual';
    const normalizedSteps = Number(updated.max_steps ?? next.max_steps ?? 12);
    const normalizedTheme: ThemeId = normalizeTheme(updated.theme ?? next.theme);
    setAppSettings({
      message_delay_seconds: normalizedDelay,
      random_jitter_seconds: normalizedJitter,
      active_provider: normalizedProv,
      default_permission_mode: normalizedMode,
      max_steps: normalizedSteps,
      theme: normalizedTheme,
    });
    try {
      window.localStorage.setItem('circle_message_delay_seconds', String(normalizedDelay));
      window.localStorage.setItem('circle_random_jitter_seconds', String(normalizedJitter));
      window.localStorage.setItem('circle_active_provider', normalizedProv);
      window.localStorage.setItem('circle_default_permission_mode', normalizedMode);
      window.localStorage.setItem('circle_max_steps', String(normalizedSteps));
      window.localStorage.setItem('circle_theme', normalizedTheme);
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
    <div className="w-full">
      <ComposerMenu
        mode={menuMode}
        commands={filteredCommands}
        files={mentionFiles}
        selectedIndex={menuIndex}
        onSelectCommand={handleSelectSlashCommand}
        onSelectFile={handleSelectMentionFile}
      />

      <div className="mx-auto w-full max-w-3xl rounded-[22px] border border-tint/[0.11] bg-surface focus-within:border-tint/[0.20] transition-colors shadow-xl shadow-black/25">
        <textarea
          ref={textareaRef}
          dir="auto"
          rows={isEmptyWelcome ? 3 : 2}
          value={promptInput}
          disabled={isRunning}
          onChange={(e) => handlePromptChange(e.target.value, e.target.selectionStart ?? e.target.value.length)}
          onKeyDown={(e) => {
            if (menuMode) {
              const listLen = menuMode === 'slash' ? filteredCommands.length : mentionFiles.length;
              if (listLen > 0) {
                if (e.key === 'ArrowDown') {
                  e.preventDefault();
                  setMenuIndex((i) => (i + 1) % listLen);
                  return;
                }
                if (e.key === 'ArrowUp') {
                  e.preventDefault();
                  setMenuIndex((i) => (i - 1 + listLen) % listLen);
                  return;
                }
                if (e.key === 'Enter' || e.key === 'Tab') {
                  e.preventDefault();
                  if (menuMode === 'slash') {
                    handleSelectSlashCommand(filteredCommands[menuIndex] || filteredCommands[0]);
                  } else {
                    handleSelectMentionFile(mentionFiles[menuIndex] || mentionFiles[0]);
                  }
                  return;
                }
              }
              if (e.key === 'Escape') {
                e.preventDefault();
                setMenuMode(null);
                return;
              }
            }
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              void sendPrompt();
            }
          }}
          placeholder={hasProject ? 'چطور می‌تونم کمکت کنم؟ (از / برای دستورات و از @ برای اشاره به فایل استفاده کن)' : 'چطور می‌تونم کمکت کنم؟ (از / برای دستورات استفاده کن)'}
          className="w-full resize-none bg-transparent px-4 pt-3.5 pb-2 text-[14.5px] text-fg placeholder:text-fg-muted focus:outline-none max-h-48 leading-relaxed"
        />

        <div className="flex items-center justify-between gap-2 px-3 pb-2.5 pt-1">
          <div className="flex items-center gap-1.5 min-w-0">
            {hasProject && activeSession && (
              <div className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-tint/[0.05] hover:bg-tint/[0.09] border border-tint/[0.07] text-xs transition-colors">
                <Shield className="w-3 h-3 text-accent" />
                <select
                  value={activeSession.permission_mode}
                  onChange={(e) => void handleModeChange(e.target.value as PermissionMode)}
                  className="bg-transparent text-xs text-fg focus:outline-none cursor-pointer"
                >
                  {MODE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value} className="bg-canvas text-fg">
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
            )}

            <button
              type="button"
              disabled={isRunning}
              onClick={() => {
                setPromptInput('/');
                setMenuMode('slash');
                setMenuQuery('');
                setMenuIndex(0);
                textareaRef.current?.focus();
              }}
              title="دستورات اسلش و اسکیل‌ها (/)"
              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-tint/[0.04] hover:bg-tint/[0.09] border border-tint/[0.07] text-[11px] text-fg-secondary hover:text-fg transition-colors cursor-pointer"
            >
              <Slash className="w-3 h-3 text-accent" />
            </button>

            {hasProject && (
              <button
                type="button"
                disabled={isRunning}
                onClick={() => {
                  const base = promptInput && !promptInput.endsWith(' ') ? `${promptInput} @` : `${promptInput}@`;
                  handlePromptChange(base, base.length);
                  textareaRef.current?.focus();
                }}
                title="اشاره به فایل یا پوشه پروژه (@)"
                className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-tint/[0.04] hover:bg-tint/[0.09] border border-tint/[0.07] text-[11px] text-fg-secondary hover:text-fg transition-colors cursor-pointer"
              >
                <AtSign className="w-3 h-3 text-accent" />
              </button>
            )}

            {hasProject && activeSession ? (
              <span
                dir="ltr"
                title={activeSession.effective_path || activeSession.project_path}
                className="hidden sm:inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-mono text-fg-muted truncate max-w-[180px]"
              >
                <Folder className="w-3 h-3 shrink-0" />
                <span className="truncate">{activeSession.project_name}</span>
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] text-fg-muted">
                <MessageSquare className="w-3 h-3 text-accent" />
                چت آزاد
              </span>
            )}

            {liveStatus && (
              <span className="inline-flex items-center gap-1.5 text-[11px] text-accent-soft truncate max-w-[200px]">
                <CircleLoader size="xs" provider={activeSession?.provider || activeProvider} label={liveStatus} />
                <span className="truncate">{liveStatus}</span>
              </span>
            )}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <span className="hidden sm:inline-flex items-center gap-1.5 text-[11px] text-fg-muted">
              <ProviderAvatar provider={activeSession?.provider || activeProvider} size="xs" />
              <span>{PROVIDER_META[activeSession?.provider || activeProvider].name}</span>
            </span>

            {isRunning ? (
              <button
                type="button"
                onClick={() => void handleStopRun()}
                title="توقف"
                className="w-8 h-8 rounded-full bg-rose-500/20 border border-rose-500/50 hover:bg-rose-500/30 text-rose-400 flex items-center justify-center transition-colors cursor-pointer"
              >
                <Square className="w-3 h-3 fill-current" />
              </button>
            ) : (
              <button
                type="button"
                disabled={!promptInput.trim() || !backendOnline}
                onClick={() => void sendPrompt()}
                title="ارسال (Enter)"
                className="w-8 h-8 rounded-full bg-accent hover:bg-accent-hover disabled:bg-tint/[0.08] disabled:text-fg-muted text-accent-fg flex items-center justify-center transition-colors cursor-pointer"
              >
                <ArrowUp className="w-4 h-4 stroke-[2.5]" />
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-canvas text-fg">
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
          canCompact={Boolean(activeSession) && timeline.length > 0}
          isRunning={isRunning}
          onToggleSidebar={() => setSidebarCollapsed((v) => !v)}
          onToggleDiff={() => setDiffOpen((v) => !v)}
          onStartBrowser={handleStartBrowser}
          onStopBrowser={handleStopBrowser}
          onOpenWorktreeModal={() => setWorktreeOpen(true)}
          onOpenMemoryModal={() => setMemoryOpen(true)}
          onCompactSession={() => void handleCompactSession()}
        />

        <div className="flex-1 flex min-h-0 overflow-hidden">
          <div className="flex-1 flex flex-col min-w-0">
            {/* Main Canvas */}
            {!activeSession ? (
              <main className="flex-1 flex flex-col items-center justify-center px-6 text-center">
                <ProviderAvatar provider={activeProvider} size="lg" className="mb-4" />
                <h1 dir="rtl" className="font-claude-serif text-2xl text-fg-strong mb-2">
                  به Circle خوش اومدی
                </h1>
                <p dir="rtl" className="text-sm text-fg-secondary max-w-md mb-6 leading-relaxed">
                  می‌تونی همین الان یک چت آزاد شروع کنی یا یک پوشه پروژه وصل کنی تا ایجنت مستقیم روی کدت کار کنه.
                </p>
                <button
                  type="button"
                  onClick={() => setNewSessionOpen(true)}
                  className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-accent hover:bg-accent-hover text-accent-fg text-sm font-medium transition-colors cursor-pointer"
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
                    <h1 dir="rtl" className="font-claude-serif text-[26px] text-fg-strong font-normal tracking-tight">
                      {hasProject ? (
                        <>
                          چطور می‌تونم روی <span className="text-accent-soft">{activeSession.project_name}</span> کمکت کنم؟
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
                              className="text-center text-[11px] font-mono text-fg-muted py-1"
                            >
                              {entry.text}
                            </div>
                          );
                        }

                        if (entry.kind === 'compact') {
                          return <CompactedBlock key={entry.id} text={entry.text} />;
                        }

                        if (entry.kind === 'user') {
                          return (
                            <div key={entry.id} className="group flex flex-col items-end gap-1">
                              <div
                                dir="auto"
                                className="max-w-[82%] rounded-2xl bg-surface border border-tint/[0.09] px-4 py-3 text-[14.5px] text-fg whitespace-pre-wrap leading-relaxed"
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

                        const lowerModel = (entry.model || '').toLowerCase();
                        const msgProvider: ProviderId =
                          lowerModel.includes('qwen')
                            ? 'qwen'
                            : lowerModel.includes('zai') || lowerModel.includes('z.ai') || lowerModel.includes('glm')
                            ? 'zai'
                            : lowerModel.includes('gpt') || lowerModel.includes('chatgpt') || /^o[134]/.test(lowerModel)
                            ? 'chatgpt'
                            : lowerModel.includes('deepseek')
                            ? 'deepseek'
                            : normalizeProvider(activeSession?.provider || activeProvider);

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
                                                className="cursor-pointer hover:text-fg-strong transition-colors"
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
                <footer className="shrink-0 px-4 md:px-8 pb-4 pt-2 bg-gradient-to-t from-canvas via-canvas to-transparent">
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

                  {pendingQuestion && (
                    <QuestionCard
                      batch={pendingQuestion}
                      disabled={isRunning}
                      onSubmit={(answers) => void handleQuestionSubmit(answers)}
                    />
                  )}

                  {pendingPlanReview && (
                    <PlanReviewCard
                      review={pendingPlanReview}
                      disabled={isRunning}
                      onDecision={(dec) => void handlePlanDecision(dec)}
                    />
                  )}

                  <TodoPanel
                    todos={todos}
                    open={todosOpen}
                    onToggle={() => setTodosOpen((v) => !v)}
                  />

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
        onPreviewTheme={(nextTheme) => applyThemeToDocument(nextTheme)}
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

      <MemoryModal
        open={memoryOpen}
        session={activeSession}
        onClose={() => setMemoryOpen(false)}
        onTriggerInit={() => void sendPrompt('/init')}
      />
    </div>
  );
}
