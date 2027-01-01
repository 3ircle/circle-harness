import {
  Brain,
  Eye,
  EyeOff,
  GitBranch,
  GitCompareArrows,
  MessageSquare,
  Minimize2,
  PanelLeftOpen,
  Power,
  ShieldAlert,
} from 'lucide-react';
import type { BrowserStatus, SessionSummary } from '../types';
import { CircleLoader } from './CircleLoader';

interface TopBarProps {
  activeSession: SessionSummary | null;
  browserStatus: BrowserStatus | null;
  browserBusy: boolean;
  sidebarCollapsed: boolean;
  diffOpen: boolean;
  diffFileCount: number;
  canCompact?: boolean;
  isRunning?: boolean;
  onToggleSidebar: () => void;
  onToggleDiff: () => void;
  onStartBrowser: (headless: boolean) => void;
  onStopBrowser: () => void;
  onOpenWorktreeModal: () => void;
  onOpenMemoryModal: () => void;
  onCompactSession: () => void;
}

export function TopBar({
  activeSession,
  browserStatus,
  browserBusy,
  sidebarCollapsed,
  diffOpen,
  diffFileCount,
  canCompact,
  isRunning,
  onToggleSidebar,
  onToggleDiff,
  onStartBrowser,
  onStopBrowser,
  onOpenWorktreeModal,
  onOpenMemoryModal,
  onCompactSession,
}: TopBarProps) {
  const running = Boolean(browserStatus?.running);
  const headless = Boolean(browserStatus?.headless);
  const needsHuman = Boolean(browserStatus?.needs_human_action);
  const hasProject = Boolean(activeSession?.project_path?.trim());

  return (
    <header className="h-11 shrink-0 flex items-center justify-between gap-3 px-4 pr-36 bg-topbar border-b border-[var(--topbar-border)] app-drag">
      {/* Left: Sidebar expand + active project/chat label + Diff toggle */}
      <div className="flex items-center gap-2 min-w-0 app-no-drag">
        {sidebarCollapsed && (
          <button
            type="button"
            onClick={onToggleSidebar}
            title="باز کردن سایدبار"
            className="p-1.5 rounded-lg text-fg-muted hover:text-fg hover:bg-tint/[0.06] transition-colors cursor-pointer"
          >
            <PanelLeftOpen className="w-4 h-4" />
          </button>
        )}

        {activeSession && (
          <div className="flex items-center gap-2 min-w-0">
            {hasProject ? (
              <>
                <span className="text-[13px] font-medium text-fg-strong truncate">
                  {activeSession.project_name}
                </span>

                <button
                  type="button"
                  onClick={onToggleDiff}
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11.5px] border transition-colors cursor-pointer ${
                    diffOpen
                      ? 'bg-accent/15 border-accent/40 text-fg-strong'
                      : 'bg-surface border-tint/[0.08] text-fg-secondary hover:text-fg hover:bg-tint/[0.06]'
                  }`}
                  title="مشاهده تغییرات فایل‌ها (Diff)"
                >
                  <GitCompareArrows className="w-3.5 h-3.5" />
                  <span>Diff</span>
                  {diffFileCount > 0 && (
                    <span className="px-1.5 py-0.2 rounded-full bg-accent text-accent-fg text-[10px] font-mono leading-tight">
                      {diffFileCount}
                    </span>
                  )}
                </button>

                {activeSession.is_worktree_enabled && (
                  <button
                    type="button"
                    onClick={onOpenWorktreeModal}
                    className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-mono bg-tint/[0.05] hover:bg-tint/[0.09] text-emerald-400 transition-colors cursor-pointer"
                    title="مدیریت Git Worktree (Merge / Discard)"
                  >
                    <GitBranch className="w-3 h-3" />
                    {activeSession.worktree_branch || 'worktree'}
                  </button>
                )}
              </>
            ) : (
              <span className="inline-flex items-center gap-1.5 text-[12.5px] text-fg-secondary">
                <MessageSquare className="w-3.5 h-3.5 text-accent" />
                <span>چت آزاد (بدون پروژه)</span>
              </span>
            )}

            <button
              type="button"
              onClick={onOpenMemoryModal}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11.5px] bg-surface border border-tint/[0.08] text-fg-secondary hover:text-fg hover:bg-tint/[0.06] transition-colors cursor-pointer"
              title="حافظه پروژه (CIRCLE.md و Auto-Memory) — /memory"
            >
              <Brain className="w-3.5 h-3.5 text-accent" />
              <span className="hidden md:inline">Memory</span>
            </button>

            {canCompact && (
              <button
                type="button"
                disabled={isRunning}
                onClick={onCompactSession}
                className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11.5px] bg-surface border border-tint/[0.08] text-fg-secondary hover:text-fg hover:bg-tint/[0.06] disabled:opacity-45 transition-colors cursor-pointer"
                title="فشرده‌سازی کانتکست و شروع چت تازه (/compact)"
              >
                <Minimize2 className="w-3.5 h-3.5 text-sky-400" />
                <span className="hidden md:inline">Compact</span>
              </button>
            )}
          </div>
        )}
      </div>

      {/* Right: Quiet minimal browser engine switcher */}
      <div className="flex items-center gap-1 app-no-drag">
        {needsHuman && running && (
          <button
            type="button"
            onClick={() => onStartBrowser(false)}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-medium bg-amber-500/15 border border-amber-400/30 text-amber-400 hover:bg-amber-500/25 cursor-pointer"
          >
            <ShieldAlert className="w-3.5 h-3.5" />
            حل کپچا / ورود
          </button>
        )}

        <div className="inline-flex items-center rounded-lg bg-inset border border-tint/[0.08] p-0.5">
          <button
            type="button"
            disabled={browserBusy}
            onClick={() => onStartBrowser(false)}
            title="باز کردن مرورگر (Visible — برای لاگین یا حل کپچا)"
            className={`inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] transition-colors cursor-pointer disabled:opacity-50 ${
              running && !headless
                ? 'bg-surface text-fg-strong font-medium'
                : 'text-fg-muted hover:text-fg'
            }`}
          >
            {browserBusy ? <CircleLoader size="xs" label="در حال راه‌اندازی مرورگر" /> : <Eye className="w-3 h-3" />}
            Visible
          </button>

          <button
            type="button"
            disabled={browserBusy}
            onClick={() => onStartBrowser(true)}
            title="اجرا در پس‌زمینه (Headless)"
            className={`inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] transition-colors cursor-pointer disabled:opacity-50 ${
              running && headless
                ? 'bg-surface text-emerald-400 font-medium'
                : 'text-fg-muted hover:text-fg'
            }`}
          >
            <EyeOff className="w-3 h-3" />
            Headless
          </button>
        </div>

        {running && (
          <button
            type="button"
            disabled={browserBusy}
            onClick={onStopBrowser}
            title="بستن مرورگر"
            className="p-1.5 rounded-lg text-fg-muted hover:text-rose-400 hover:bg-tint/[0.06] transition-colors cursor-pointer disabled:opacity-50"
          >
            <Power className="w-3.5 h-3.5" />
          </button>
        )}
      </div>
    </header>
  );
}
