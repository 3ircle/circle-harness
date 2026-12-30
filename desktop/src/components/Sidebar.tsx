import { useEffect, useMemo, useState } from 'react';
import {
  ChevronDown,
  ChevronLeft,
  Folder,
  FolderOpen,
  GitBranch,
  MessageSquare,
  PanelLeftClose,
  Plus,
  Search,
  Settings,
  Trash2,
} from 'lucide-react';
import type { BrowserStatus, ProviderId, SessionSummary } from '../types';
import { PROVIDER_META, ProviderAvatar } from './ProviderAvatar';

interface ProjectGroup {
  key: string;
  projectName: string;
  projectPath: string;
  sessions: SessionSummary[];
}

interface SidebarProps {
  sessions: SessionSummary[];
  activeSessionId: string | null;
  activeProvider: ProviderId;
  backendOnline: boolean;
  browserStatus: BrowserStatus | null;
  toolCount: number;
  messageDelaySeconds: number;
  collapsed: boolean;
  onToggleCollapse: () => void;
  onSelectSession: (session: SessionSummary) => void;
  onNewSessionClick: () => void;
  onNewChatInProject: (projectPath: string, projectName: string) => void;
  onDeleteSession: (sessionId: string) => void;
  onOpenSettings: () => void;
  onSwitchProvider: (provider: ProviderId) => void;
}

function normalizeProjectKey(projectPath: string, projectName: string): string {
  const cleanName = (projectName || '').trim().toLowerCase();
  const cleanPath = (projectPath || '')
    .trim()
    .replace(/\\/g, '/')
    .replace(/\/+$/, '')
    .replace(/\/\.circle\/worktrees\/[^/]+$/i, '')
    .toLowerCase();

  // If two sessions share the exact same project folder name (e.g. one saved as relative
  // "dns-changer" and another as "C:/.../dns-changer"), group them cleanly under one folder!
  if (cleanName) return cleanName;
  const base = cleanPath.split('/').filter(Boolean).pop();
  return base || cleanPath;
}

function formatShortDate(iso?: string): string {
  if (!iso) return '';
  try {
    const d = new Date(iso);
    return d.toLocaleDateString('fa-IR', { month: 'short', day: 'numeric' });
  } catch {
    return '';
  }
}

export function Sidebar({
  sessions,
  activeSessionId,
  activeProvider,
  backendOnline,
  browserStatus,
  toolCount,
  messageDelaySeconds,
  collapsed,
  onToggleCollapse,
  onSelectSession,
  onNewSessionClick,
  onNewChatInProject,
  onDeleteSession,
  onOpenSettings,
  onSwitchProvider,
}: SidebarProps) {
  const [filter, setFilter] = useState('');
  // Track explicitly expanded project folders (all collapsed by default except the active project!)
  const [expandedProjects, setExpandedProjects] = useState<Record<string, boolean>>({});

  const { projectGroups, generalSessions, activeGroupKey } = useMemo(() => {
    const q = filter.trim().toLowerCase();
    const matched = sessions.filter((s) => {
      if (!q) return true;
      return (
        (s.project_name || '').toLowerCase().includes(q) ||
        (s.project_path || '').toLowerCase().includes(q) ||
        (s.title || '').toLowerCase().includes(q) ||
        s.session_id.toLowerCase().includes(q)
      );
    });

    const groupsMap = new Map<string, ProjectGroup>();
    const general: SessionSummary[] = [];
    let foundActiveKey: string | null = null;

    for (const s of matched) {
      const hasProject = Boolean((s.project_path || '').trim());
      if (!hasProject) {
        general.push(s);
        continue;
      }

      const key = normalizeProjectKey(s.project_path, s.project_name);
      if (s.session_id === activeSessionId) {
        foundActiveKey = key;
      }

      let group = groupsMap.get(key);
      if (!group) {
        const displayName =
          s.project_name || s.project_path.split(/[\\/]/).filter(Boolean).pop() || 'Project';
        group = {
          key,
          projectName: displayName,
          projectPath: s.project_path,
          sessions: [],
        };
        groupsMap.set(key, group);
      } else if (s.project_path.length > group.projectPath.length) {
        // Prefer full absolute path over relative folder name
        group.projectPath = s.project_path;
      }
      group.sessions.push(s);
    }

    return {
      projectGroups: Array.from(groupsMap.values()),
      generalSessions: general,
      activeGroupKey: foundActiveKey,
    };
  }, [sessions, filter, activeSessionId]);

  // Auto-expand only the active session's project folder when switching sessions
  useEffect(() => {
    if (activeGroupKey) {
      setExpandedProjects((prev) => (prev[activeGroupKey] ? prev : { ...prev, [activeGroupKey]: true }));
    }
  }, [activeGroupKey]);

  if (collapsed) return null;

  const isSearching = filter.trim().length > 0;

  const toggleProject = (key: string) => {
    setExpandedProjects((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  return (
    <aside className="w-[268px] shrink-0 flex flex-col border-r border-white/[0.06] bg-[#1f1e1d] select-none">
      {/* Top header */}
      <div className="h-11 px-3 flex items-center justify-between app-drag">
        <span className="font-claude-serif text-[17px] font-semibold tracking-tight text-[#eceae4] app-no-drag">
          Circle
        </span>
        <button
          type="button"
          onClick={onToggleCollapse}
          title="بستن سایدبار"
          className="app-no-drag p-1.5 rounded-lg text-[#8f8d85] hover:text-[#eceae4] hover:bg-white/[0.06] transition-colors cursor-pointer"
        >
          <PanelLeftClose className="w-4 h-4" />
        </button>
      </div>

      {/* Primary action & search */}
      <div dir="rtl" className="px-2.5 pt-1 pb-2.5 space-y-2 border-b border-white/[0.05]">
        <button
          type="button"
          onClick={onNewSessionClick}
          className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-xl text-[13px] font-medium text-[#eceae4] hover:bg-white/[0.06] transition-colors cursor-pointer"
        >
          <span className="w-6 h-6 rounded-full bg-[#d97757] text-white flex items-center justify-center shrink-0">
            <Plus className="w-3.5 h-3.5 stroke-[2.5]" />
          </span>
          <span className="flex-1 text-right">چت جدید</span>
        </button>

        <div className="relative">
          <Search className="w-3.5 h-3.5 text-[#7a7871] absolute right-2.5 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="جستجوی پروژه یا چت..."
            className="w-full pr-8 pl-3 py-1.5 rounded-lg bg-[#282725] border border-white/[0.06] text-xs text-[#eceae4] placeholder:text-[#7a7871] focus:outline-none focus:border-white/20"
          />
        </div>
      </div>

      {/* Scrollable categorized list */}
      <div dir="rtl" className="flex-1 overflow-y-auto px-2 py-2.5 space-y-4">
        {/* Section 1: Projects */}
        <div>
          <div className="px-2 pb-1.5 flex items-center justify-between text-[11px] font-medium text-[#7a7871]">
            <span>پروژه‌ها</span>
            <span className="font-mono text-[10px] opacity-75">{projectGroups.length}</span>
          </div>

          {projectGroups.length === 0 ? (
            <div className="px-3 py-3 text-center text-[11.5px] text-[#6d6b64]">
              پروژه‌ای ثبت نشده است.
            </div>
          ) : (
            <div className="space-y-0.5">
              {projectGroups.map((group) => {
                const isOpen = isSearching || Boolean(expandedProjects[group.key]);
                const hasActive = group.sessions.some((s) => s.session_id === activeSessionId);

                return (
                  <div key={group.key}>
                    {/* Project folder row — tight, consistent right alignment with <bdi> */}
                    <div
                      onClick={() => toggleProject(group.key)}
                      className={`group flex items-center gap-2 px-2 py-1.5 rounded-lg cursor-pointer transition-colors ${
                        hasActive
                          ? 'bg-white/[0.05] text-[#faf9f5]'
                          : 'text-[#c8c5bc] hover:text-[#eceae4] hover:bg-white/[0.04]'
                      }`}
                    >
                      <span className="text-[#7a7871] shrink-0">
                        {isOpen ? (
                          <ChevronDown className="w-3.5 h-3.5" />
                        ) : (
                          <ChevronLeft className="w-3.5 h-3.5" />
                        )}
                      </span>
                      {isOpen ? (
                        <FolderOpen className="w-3.5 h-3.5 text-[#d97757] shrink-0" />
                      ) : (
                        <Folder className="w-3.5 h-3.5 text-[#9a9890] shrink-0" />
                      )}

                      <span className="text-[12.5px] font-medium truncate flex-1 text-right">
                        <bdi>{group.projectName}</bdi>
                      </span>

                      <button
                        type="button"
                        title={`چت جدید در ${group.projectName}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          onNewChatInProject(group.projectPath, group.projectName);
                        }}
                        className="opacity-0 group-hover:opacity-100 p-0.5 rounded hover:bg-white/10 text-[#a8a69e] hover:text-[#d97757] transition-opacity cursor-pointer shrink-0"
                      >
                        <Plus className="w-3.5 h-3.5" />
                      </button>

                      <span className="text-[10px] font-mono px-1.5 py-0.5 rounded-md bg-white/[0.05] text-[#8f8d85] shrink-0">
                        {group.sessions.length}
                      </span>
                    </div>

                    {/* Child chats with clean subtle tree border */}
                    {isOpen && (
                      <div className="mr-3.5 pr-2.5 pl-0.5 mt-0.5 mb-1.5 border-r border-white/[0.08] space-y-0.5">
                        {group.sessions.map((s) => {
                          const isActive = s.session_id === activeSessionId;
                          const fallbackLabel = s.updated_at
                            ? `چت ${formatShortDate(s.updated_at)}`
                            : 'گفتگوی جدید';

                          return (
                            <div
                              key={s.session_id}
                              onClick={() => onSelectSession(s)}
                              className={`group flex items-center gap-2 rounded-lg px-2 py-1.5 cursor-pointer transition-colors ${
                                isActive
                                  ? 'bg-white/[0.10] text-[#faf9f5] font-medium'
                                  : 'text-[#a8a69e] hover:bg-white/[0.05] hover:text-[#eceae4]'
                              }`}
                            >
                              <MessageSquare className="w-3 h-3 shrink-0 opacity-55" />
                              <span className="text-[12px] truncate flex-1 text-right">
                                <bdi>{s.title || fallbackLabel}</bdi>
                              </span>
                              {s.provider === 'qwen' && (
                                <span className="text-[9px] font-mono px-1 py-0.2 rounded bg-violet-500/15 text-violet-300 shrink-0">
                                  QW
                                </span>
                              )}
                              {s.is_worktree_enabled && (
                                <GitBranch className="w-3 h-3 text-emerald-400/80 shrink-0" />
                              )}
                              <button
                                type="button"
                                title="حذف چت"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  onDeleteSession(s.session_id);
                                }}
                                className="opacity-0 group-hover:opacity-100 p-0.5 rounded hover:bg-white/10 text-[#7a7871] hover:text-rose-400 transition-opacity cursor-pointer shrink-0"
                              >
                                <Trash2 className="w-3 h-3" />
                              </button>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Section 2: General (Project-Free) Chats */}
        <div>
          <div className="px-2 pb-1.5 flex items-center justify-between text-[11px] font-medium text-[#7a7871]">
            <span>چت‌های آزاد</span>
            <span className="font-mono text-[10px] opacity-75">{generalSessions.length}</span>
          </div>

          {generalSessions.length === 0 ? (
            <div className="px-2 py-1.5 text-[11px] text-[#65635d]">
              چت بدون پروژه‌ای وجود ندارد.
            </div>
          ) : (
            <div className="space-y-0.5">
              {generalSessions.map((s) => {
                const isActive = s.session_id === activeSessionId;
                return (
                  <div
                    key={s.session_id}
                    onClick={() => onSelectSession(s)}
                    className={`group flex items-center gap-2 rounded-lg px-2 py-1.5 cursor-pointer transition-colors ${
                      isActive
                        ? 'bg-white/[0.10] text-[#faf9f5] font-medium'
                        : 'text-[#a8a69e] hover:bg-white/[0.05] hover:text-[#eceae4]'
                    }`}
                  >
                    <MessageSquare className="w-3.5 h-3.5 shrink-0 opacity-60" />
                    <span className="text-[12px] truncate flex-1 text-right">
                      <bdi>{s.title || 'چت آزاد جدید'}</bdi>
                    </span>
                    {s.provider === 'qwen' && (
                      <span className="text-[9px] font-mono px-1 py-0.2 rounded bg-violet-500/15 text-violet-300 shrink-0">
                        QW
                      </span>
                    )}
                    <button
                      type="button"
                      title="حذف چت"
                      onClick={(e) => {
                        e.stopPropagation();
                        onDeleteSession(s.session_id);
                      }}
                      className="opacity-0 group-hover:opacity-100 p-0.5 rounded hover:bg-white/10 text-[#7a7871] hover:text-rose-400 transition-opacity cursor-pointer shrink-0"
                    >
                      <Trash2 className="w-3 h-3" />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {/* Bottom Provider Switcher & Unified Profile / Settings Button */}
      <div className="p-2.5 border-t border-white/[0.06] space-y-1.5">
        <div
          role="group"
          aria-label="انتخاب سرویس هوش مصنوعی"
          className="grid grid-cols-2 gap-1 p-0.5 rounded-xl bg-[#191817] border border-white/[0.06]"
        >
          <button
            type="button"
            onClick={() => onSwitchProvider('qwen')}
            className={`inline-flex items-center justify-center gap-1.5 py-1 px-2 rounded-lg text-[11px] font-medium transition-colors cursor-pointer ${
              activeProvider === 'qwen'
                ? 'bg-[#30302e] text-[#faf9f5] shadow-sm'
                : 'text-[#8f8d85] hover:text-[#eceae4]'
            }`}
          >
            <ProviderAvatar provider="qwen" size="xs" />
            <span>Qwen</span>
          </button>
          <button
            type="button"
            onClick={() => onSwitchProvider('deepseek')}
            className={`inline-flex items-center justify-center gap-1.5 py-1 px-2 rounded-lg text-[11px] font-medium transition-colors cursor-pointer ${
              activeProvider === 'deepseek'
                ? 'bg-[#30302e] text-[#faf9f5] shadow-sm'
                : 'text-[#8f8d85] hover:text-[#eceae4]'
            }`}
          >
            <ProviderAvatar provider="deepseek" size="xs" />
            <span>DeepSeek</span>
          </button>
        </div>

        <button
          type="button"
          onClick={onOpenSettings}
          title="تنظیمات و پروفایل هوش مصنوعی"
          className="group w-full flex items-center gap-2.5 px-2.5 py-2 rounded-xl hover:bg-white/[0.06] border border-transparent hover:border-white/[0.06] transition-colors cursor-pointer text-left"
        >
          <div className="relative shrink-0">
            <ProviderAvatar provider={activeProvider} size="md" />
            <span
              className={`absolute -bottom-0.5 -right-0.5 w-2.5 h-2.5 rounded-full ring-2 ring-[#1f1e1d] ${
                !backendOnline
                  ? 'bg-rose-500'
                  : browserStatus?.running
                  ? browserStatus.needs_human_action
                    ? 'bg-amber-400'
                    : 'bg-emerald-400'
                  : 'bg-[#7a7871]'
              }`}
            />
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-1.5">
              <span className="text-xs font-semibold text-[#eceae4] truncate">
                {PROVIDER_META[activeProvider].name}
              </span>
              {messageDelaySeconds > 0 && (
                <span
                  dir="ltr"
                  className="text-[10px] font-mono px-1.5 py-0.2 rounded bg-[#d97757]/15 border border-[#d97757]/30 text-[#f0b097] shrink-0"
                >
                  {messageDelaySeconds}s
                </span>
              )}
            </div>
            <div className="text-[11px] text-[#8f8d85] truncate">
              {!backendOnline
                ? 'Backend offline'
                : browserStatus?.running
                ? browserStatus.headless
                  ? 'Headless · تنظیمات'
                  : 'Visible · تنظیمات'
                : `${toolCount} tools · تنظیمات`}
            </div>
          </div>
          <span className="w-7 h-7 rounded-lg bg-white/[0.04] group-hover:bg-white/[0.08] flex items-center justify-center text-[#8f8d85] group-hover:text-[#eceae4] transition-colors shrink-0">
            <Settings className="w-3.5 h-3.5" />
          </span>
        </button>
      </div>
    </aside>
  );
}
