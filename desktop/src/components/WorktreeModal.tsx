import { useEffect, useRef, useState } from 'react';
import { GitBranch, GitMerge, RefreshCw, Trash2, X } from 'lucide-react';
import { sessionsApi } from '../api/client';
import type { SessionSummary, WorktreeStatus } from '../types';
import { CircleLoader } from './CircleLoader';
import { DiffViewer } from './DiffViewer';

interface WorktreeModalProps {
  open: boolean;
  session: SessionSummary | null;
  onClose: () => void;
  onUpdated: () => void;
}

export function WorktreeModal({ open, session, onClose, onUpdated }: WorktreeModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [loading, setLoading] = useState(false);
  const [wtStatus, setWtStatus] = useState<WorktreeStatus | null>(null);
  const [diffText, setDiffText] = useState('');
  const [statText, setStatText] = useState('');
  const [strategy, setStrategy] = useState<'squash' | 'ff' | 'merge'>('squash');
  const [commitMsg, setCommitMsg] = useState('');
  const [actionBusy, setActionBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ type: 'ok' | 'err'; text: string } | null>(null);

  const loadData = async () => {
    if (!session) return;
    setLoading(true);
    setFeedback(null);
    try {
      const [st, df] = await Promise.all([
        sessionsApi.worktreeStatus(session.session_id),
        sessionsApi.worktreeDiff(session.session_id).catch(() => ({ success: false, branch: '', stat: '', diff: '' })),
      ]);
      setWtStatus(st);
      setDiffText(df.diff || '');
      setStatText(df.stat || '');
    } catch (err) {
      setFeedback({ type: 'err', text: err instanceof Error ? err.message : 'Failed to load worktree' });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const el = dialogRef.current;
    if (!el) return;
    if (open && !el.open) {
      el.showModal();
      void loadData();
    } else if (!open && el.open) {
      el.close();
    }
  }, [open, session?.session_id]);

  const handleMerge = async () => {
    if (!session) return;
    setActionBusy(true);
    setFeedback(null);
    try {
      const res = await sessionsApi.worktreeMerge(session.session_id, strategy, commitMsg.trim() || undefined);
      if (res.success) {
        setFeedback({ type: 'ok', text: res.message || 'تغییرات با موفقیت ادغام شد.' });
        onUpdated();
      } else {
        setFeedback({ type: 'err', text: res.error || 'خطا در ادغام' });
      }
    } catch (err) {
      setFeedback({ type: 'err', text: err instanceof Error ? err.message : 'Merge failed' });
    } finally {
      setActionBusy(false);
    }
  };

  const handleDiscard = async () => {
    if (!session) return;
    setActionBusy(true);
    setFeedback(null);
    try {
      const res = await sessionsApi.worktreeDiscard(session.session_id);
      if (res.success) {
        onUpdated();
        onClose();
      }
    } catch (err) {
      setFeedback({ type: 'err', text: err instanceof Error ? err.message : 'Discard failed' });
    } finally {
      setActionBusy(false);
    }
  };

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="worktree-dialog-title"
      {...({ closedby: 'any' } as Record<string, string>)}
      onClose={onClose}
      className="w-full max-w-4xl rounded-2xl border border-tint/12 bg-canvas text-fg p-0 shadow-2xl"
    >
      <div dir="rtl" className="flex flex-col max-h-[85vh]">
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-tint/[0.08]">
          <div className="flex items-center gap-2">
            <GitBranch className="w-4 h-4 text-emerald-400" />
            <h1 id="worktree-dialog-title" className="text-sm font-semibold text-fg-strong">مدیریت محیط ایزوله Git Worktree</h1>
            {session?.worktree_branch && (
              <span dir="ltr" className="text-xs font-mono px-2 py-0.5 rounded bg-tint/[0.06] text-emerald-400">
                {session.worktree_branch}
              </span>
            )}
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={loadData}
              className="p-1.5 rounded-lg text-fg-muted hover:bg-tint/[0.07] hover:text-fg cursor-pointer"
              title="بروزرسانی"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            </button>
            <button
              type="button"
              aria-label="بستن"
              onClick={onClose}
              className="p-1.5 rounded-lg text-fg-muted hover:bg-tint/[0.07] hover:text-fg cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className="p-5 overflow-y-auto space-y-4">
          {feedback && (
            <div
              className={`rounded-xl px-3.5 py-2 text-xs border ${
                feedback.type === 'ok'
                  ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-400'
                  : 'border-rose-500/40 bg-rose-500/10 text-rose-400'
              }`}
            >
              {feedback.text}
            </div>
          )}

          {loading ? (
            <div className="py-12 flex items-center justify-center gap-2.5 text-xs text-fg-muted">
              <CircleLoader size="sm" satellite label="در حال دریافت وضعیت ورک‌تری" />
              در حال دریافت وضعیت و Diff ورک‌تری...
            </div>
          ) : (
            <>
              <div className="grid grid-cols-3 gap-3 text-xs">
                <div className="rounded-xl bg-sidebar border border-tint/[0.08] p-3">
                  <div className="text-fg-muted">فایل‌های تغییریافته</div>
                  <div className="text-lg font-semibold text-fg-strong mt-1">
                    {wtStatus?.uncommitted_files?.length ?? 0}
                  </div>
                </div>
                <div className="rounded-xl bg-sidebar border border-tint/[0.08] p-3">
                  <div className="text-fg-muted">کامیت‌های جلوتر از پایه</div>
                  <div className="text-lg font-semibold text-fg-strong mt-1">
                    {wtStatus?.commits_ahead ?? 0}
                  </div>
                </div>
                <div className="rounded-xl bg-sidebar border border-tint/[0.08] p-3">
                  <div className="text-fg-muted">مرجع پایه</div>
                  <div dir="ltr" className="text-sm font-mono text-emerald-400 mt-1.5">
                    {wtStatus?.base_ref || session?.base_ref || 'HEAD'}
                  </div>
                </div>
              </div>

              {statText && (
                <pre dir="ltr" className="rounded-xl bg-code border border-tint/[0.08] p-3 text-xs font-mono text-fg overflow-x-auto">
                  {statText}
                </pre>
              )}

              <div>
                <div className="text-xs font-medium text-fg-secondary mb-2">تغییرات کامل (Unified Diff)</div>
                {diffText ? (
                  <DiffViewer diff={diffText} maxHeight="340px" />
                ) : (
                  <div className="rounded-xl border border-tint/[0.08] bg-sidebar p-6 text-center text-xs text-fg-muted">
                    هنوز هیچ تغییری در این ورک‌تری ثبت نشده است.
                  </div>
                )}
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-2">
                <div className="space-y-1">
                  <label className="text-xs text-fg-muted">استراتژی ادغام</label>
                  <select
                    value={strategy}
                    onChange={(e) => setStrategy(e.target.value as 'squash' | 'ff' | 'merge')}
                    className="w-full px-3 py-2 rounded-xl bg-sidebar border border-tint/12 text-xs text-fg"
                  >
                    <option value="squash">Squash Merge (یک کامیت تمیز)</option>
                    <option value="merge">Standard Merge (--no-ff)</option>
                    <option value="ff">Fast-Forward Only</option>
                  </select>
                </div>
                <div className="space-y-1">
                  <label className="text-xs text-fg-muted">پیام کامیت (اختیاری)</label>
                  <input
                    type="text"
                    value={commitMsg}
                    onChange={(e) => setCommitMsg(e.target.value)}
                    placeholder="feat: apply agent changes"
                    className="w-full px-3 py-2 rounded-xl bg-sidebar border border-tint/12 text-xs text-fg"
                  />
                </div>
              </div>
            </>
          )}
        </div>

        <div className="flex items-center justify-between px-5 py-3.5 border-t border-tint/[0.08] bg-sidebar">
          <button
            type="button"
            disabled={actionBusy}
            onClick={handleDiscard}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-medium border border-rose-500/30 bg-rose-500/10 text-rose-400 hover:bg-rose-500/20 disabled:opacity-50 cursor-pointer"
          >
            <Trash2 className="w-3.5 h-3.5" />
            لغو و حذف ورک‌تری
          </button>

          <button
            type="button"
            disabled={actionBusy}
            onClick={handleMerge}
            className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-xs font-semibold bg-accent hover:bg-accent-hover text-accent-fg disabled:opacity-50 cursor-pointer"
          >
            <GitMerge className="w-3.5 h-3.5" />
            ادغام در پروژه اصلی
          </button>
        </div>
      </div>
    </dialog>
  );
}
