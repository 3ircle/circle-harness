import { useEffect, useState } from 'react';
import {
  FileCode2,
  GitBranch,
  GitCompareArrows,
  RefreshCw,
  X,
} from 'lucide-react';
import { sessionsApi } from '../api/client';
import type { SessionSummary, WorkspaceDiffResponse } from '../types';
import { CircleLoader } from './CircleLoader';
import { DiffViewer } from './DiffViewer';

interface ChangesDrawerProps {
  open: boolean;
  session: SessionSummary | null;
  refreshTrigger: number;
  onClose: () => void;
  onOpenWorktreeModal: () => void;
}

const STATUS_STYLE: Record<string, { label: string; cls: string }> = {
  M: { label: 'M', cls: 'text-amber-300 bg-amber-500/15' },
  A: { label: 'A', cls: 'text-emerald-300 bg-emerald-500/15' },
  D: { label: 'D', cls: 'text-rose-300 bg-rose-500/15' },
  '?': { label: 'U', cls: 'text-sky-300 bg-sky-500/15' },
};

export function ChangesDrawer({
  open,
  session,
  refreshTrigger,
  onClose,
  onOpenWorktreeModal,
}: ChangesDrawerProps) {
  const [loading, setLoading] = useState(false);
  const [diffData, setDiffData] = useState<WorkspaceDiffResponse | null>(null);
  const [selectedFile, setSelectedFile] = useState<string>('__ALL__');
  const [error, setError] = useState('');

  const loadDiff = async () => {
    if (!session?.session_id) return;
    setLoading(true);
    setError('');
    try {
      const res = await sessionsApi.workspaceDiff(session.session_id);
      setDiffData(res);
      if (selectedFile !== '__ALL__' && !res.files.some((f) => f.path === selectedFile)) {
        setSelectedFile(res.files.length > 0 ? res.files[0].path : '__ALL__');
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'خطا در دریافت تغییرات');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (open && session?.session_id) {
      void loadDiff();
    }
  }, [open, session?.session_id, refreshTrigger]);

  if (!open) return null;

  const activeDiffText =
    selectedFile === '__ALL__'
      ? diffData?.full_diff || ''
      : diffData?.files.find((f) => f.path === selectedFile)?.diff || '';

  return (
    <aside className="w-[480px] xl:w-[560px] shrink-0 flex flex-col border-l border-tint/[0.08] bg-sidebar overflow-hidden">
      {/* Header */}
      <div className="h-11 px-4 flex items-center justify-between border-b border-tint/[0.07]">
        <div className="flex items-center gap-2 min-w-0">
          <GitCompareArrows className="w-4 h-4 text-accent shrink-0" />
          <span className="text-xs font-semibold text-fg-strong">تغییرات پروژه (Diff)</span>
          {diffData?.branch && (
            <span dir="ltr" className="text-[11px] font-mono px-2 py-0.5 rounded bg-tint/[0.06] text-emerald-400 truncate">
              {diffData.branch}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1">
          {session?.is_worktree_enabled && (
            <button
              type="button"
              onClick={onOpenWorktreeModal}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] bg-accent/15 text-accent-soft hover:bg-accent/25 cursor-pointer"
            >
              <GitBranch className="w-3 h-3" />
              Merge / WT
            </button>
          )}
          <button
            type="button"
            onClick={() => void loadDiff()}
            title="بروزرسانی تغییرات"
            className="p-1.5 rounded-lg text-fg-muted hover:text-fg hover:bg-tint/[0.06] cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          </button>
          <button
            type="button"
            onClick={onClose}
            title="بستن پنل تغییرات"
            className="p-1.5 rounded-lg text-fg-muted hover:text-fg hover:bg-tint/[0.06] cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Body */}
      <div className="flex-1 flex flex-col min-h-0 overflow-hidden">
        {loading && !diffData ? (
          <div className="flex-1 flex items-center justify-center gap-2.5 text-xs text-fg-muted">
            <CircleLoader size="sm" satellite label="در حال بررسی تغییرات Git" />
            در حال بررسی تغییرات Git...
          </div>
        ) : error ? (
          <div dir="rtl" className="p-4 text-xs text-rose-400">{error}</div>
        ) : !diffData?.has_workspace ? (
          <div dir="rtl" className="flex-1 flex flex-col items-center justify-center p-6 text-center text-xs text-fg-muted">
            این یک چت آزاد بدون پوشه پروژه است.
          </div>
        ) : !diffData?.is_git ? (
          <div dir="rtl" className="flex-1 flex flex-col items-center justify-center p-6 text-center space-y-2">
            <GitCompareArrows className="w-7 h-7 text-fg-muted" />
            <div className="text-xs font-medium text-fg">این پوشه مخزن Git نیست</div>
            <p className="text-[11px] text-fg-muted max-w-xs leading-relaxed">
              برای مشاهده Diff تغییرات، پروژه باید با <code dir="ltr">git init</code> مقداردهی شده باشد.
            </p>
          </div>
        ) : diffData.files.length === 0 ? (
          <div dir="rtl" className="flex-1 flex flex-col items-center justify-center p-6 text-center space-y-2">
            <FileCode2 className="w-7 h-7 text-fg-muted" />
            <div className="text-xs font-medium text-fg">هیچ تغییر ثبت‌نشده‌ای وجود ندارد</div>
            <p className="text-[11px] text-fg-muted">
              به محض اینکه ایجنت فایلی را تغییر دهد، Diff آن اینجا نمایش داده می‌شود.
            </p>
          </div>
        ) : (
          <>
            {/* Changed Files List */}
            <div className="max-h-48 overflow-y-auto border-b border-tint/[0.07] p-2 space-y-0.5 bg-inset">
              <button
                type="button"
                onClick={() => setSelectedFile('__ALL__')}
                className={`w-full flex items-center justify-between px-2.5 py-1.5 rounded-lg text-xs transition-colors cursor-pointer ${
                  selectedFile === '__ALL__'
                    ? 'bg-tint/[0.09] text-fg-strong font-medium'
                    : 'text-fg-secondary hover:bg-tint/[0.05]'
                }`}
              >
                <span>همه تغییرات ({diffData.files.length} فایل)</span>
                <span className="text-[10px] font-mono text-fg-muted">ALL</span>
              </button>

              {diffData.files.map((f) => {
                const badge = STATUS_STYLE[f.status[0]] || { label: f.status, cls: 'text-fg-secondary bg-tint/10' };
                const active = selectedFile === f.path;
                return (
                  <button
                    key={f.path}
                    type="button"
                    onClick={() => setSelectedFile(f.path)}
                    className={`w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-xs transition-colors cursor-pointer ${
                      active
                        ? 'bg-tint/[0.09] text-fg-strong'
                        : 'text-fg-secondary hover:bg-tint/[0.05]'
                    }`}
                  >
                    <span className={`text-[10px] font-mono font-semibold px-1.5 py-0.5 rounded shrink-0 ${badge.cls}`}>
                      {badge.label}
                    </span>
                    <span dir="ltr" className="font-mono text-[11.5px] truncate flex-1 text-left">
                      {f.path}
                    </span>
                  </button>
                );
              })}
            </div>

            {/* Diff Viewer */}
            <div className="flex-1 overflow-auto p-3">
              {activeDiffText ? (
                <DiffViewer diff={activeDiffText} maxHeight="100%" />
              ) : (
                <div className="py-10 text-center text-xs text-fg-muted">
                  تغییر متنی برای این فایل ثبت نشده (ممکن است فایل باینری باشد).
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </aside>
  );
}
