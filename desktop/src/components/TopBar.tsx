import {
  Eye,
  EyeOff,
  GitBranch,
  GitCompareArrows,
  MessageSquare,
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
  onToggleSidebar: () => void;
  onToggleDiff: () => void;
  onStartBrowser: (headless: boolean) => void;
  onStopBrowser: () => void;
  onOpenWorktreeModal: () => void;
}

export function TopBar({
  activeSession,
  browserStatus,
  browserBusy,
  sidebarCollapsed,
  diffOpen,
  diffFileCount,
  onToggleSidebar,
  onToggleDiff,
  onStartBrowser,
  onStopBrowser,
  onOpenWorktreeModal,
}: TopBarProps) {
  const running = Boolean(browserStatus?.running);
  const headless = Boolean(browserStatus?.headless);
  const needsHuman = Boolean(browserStatus?.needs_human_action);
  const hasProject = Boolean(activeSession?.project_path?.trim());

  return (
    <header className="h-11 shrink-0 flex items-center justify-between gap-3 px-4 pr-36 bg-[#262624] app-drag">
      {/* Left: Sidebar expand + active project/chat label + Diff toggle */}
      <div className="flex items-center gap-2 min-w-0 app-no-drag">
        {sidebarCollapsed && (
          <button
            type="button"
            onClick={onToggleSidebar}
            title="باز کردن سایدبار"
            className="p-1.5 rounded-lg text-[#8f8d85] hover:text-[#eceae4] hover:bg-white/[0.06] transition-colors cursor-pointer"
          >
            <PanelLeftOpen className="w-4 h-4" />
          </button>
        )}

        {activeSession && (
          <div className="flex items-center gap-2 min-w-0">
            {hasProject ? (
              <>
                <span className="text-[13px] font-medium text-[#e6e3da] truncate">
                  {activeSession.project_name}
                </span>

                <button
                  type="button"
                  onClick={onToggleDiff}
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11.5px] border transition-colors cursor-pointer ${
                    diffOpen
                      ? 'bg-[#d97757]/15 border-[#d97757]/40 text-[#f0b097]'
                      : 'bg-[#1f1e1d] border-white/[0.07] text-[#b8b6ae] hover:text-[#eceae4] hover:bg-white/[0.06]'
                  }`}
                  title="مشاهده تغییرات فایل‌ها (Diff)"
                >
                  <GitCompareArrows className="w-3.5 h-3.5" />
                  <span>Diff</span>
                  {diffFileCount > 0 && (
                    <span className="px-1.5 py-0.2 rounded-full bg-[#d97757] text-white text-[10px] font-mono leading-tight">
                      {diffFileCount}
                    </span>
                  )}
                </button>

                {activeSession.is_worktree_enabled && (
                  <button
                    type="button"
                    onClick={onOpenWorktreeModal}
                    className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-mono bg-white/[0.05] hover:bg-white/[0.09] text-emerald-300/90 transition-colors cursor-pointer"
                    title="مدیریت Git Worktree (Merge / Discard)"
                  >
                    <GitBranch className="w-3 h-3" />
                    {activeSession.worktree_branch || 'worktree'}
                  </button>
                )}
              </>
            ) : (
              <span className="inline-flex items-center gap-1.5 text-[12.5px] text-[#b8b6ae]">
                <MessageSquare className="w-3.5 h-3.5 text-[#d97757]" />
                <span>چت آزاد (بدون پروژه)</span>
              </span>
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
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-medium bg-amber-500/15 border border-amber-400/30 text-amber-300 hover:bg-amber-500/25 cursor-pointer"
          >
            <ShieldAlert className="w-3.5 h-3.5" />
            حل کپچا / ورود
          </button>
        )}

        <div className="inline-flex items-center rounded-lg bg-[#1f1e1d] border border-white/[0.07] p-0.5">
          <button
            type="button"
            disabled={browserBusy}
            onClick={() => onStartBrowser(false)}
            title="باز کردن مرورگر (Visible — برای لاگین یا حل کپچا)"
            className={`inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] transition-colors cursor-pointer disabled:opacity-50 ${
              running && !headless
                ? 'bg-[#30302e] text-[#eceae4] font-medium'
                : 'text-[#8f8d85] hover:text-[#eceae4]'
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
                ? 'bg-[#30302e] text-emerald-300 font-medium'
                : 'text-[#8f8d85] hover:text-[#eceae4]'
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
            className="p-1.5 rounded-lg text-[#8f8d85] hover:text-rose-400 hover:bg-white/[0.06] transition-colors cursor-pointer disabled:opacity-50"
          >
            <Power className="w-3.5 h-3.5" />
          </button>
        )}
      </div>
    </header>
  );
}
