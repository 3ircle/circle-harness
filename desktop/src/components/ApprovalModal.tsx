import { useEffect, useId, useRef, useState } from 'react';
import { Check, Eye, FileEdit, ShieldAlert, Terminal, X } from 'lucide-react';
import type { PendingApprovalBatch } from '../types';
import { DiffViewer } from './DiffViewer';

interface ApprovalModalProps {
  batch: PendingApprovalBatch | null;
  worktreeBranch?: string;
  disabled?: boolean;
  minimized: boolean;
  onMinimize: () => void;
  onSubmitDecisions: (decisions: Array<{ approval_id: string; approved: boolean; tool: string }>) => void;
}

const TOOL_LABELS: Record<string, string> = {
  bash: 'اجرای دستور ترمینال',
  edit_file: 'ویرایش فایل',
  write_file: 'ساخت / بازنویسی فایل',
  read_file: 'خواندن فایل',
  list_dir: 'مشاهده پوشه',
  grep_search: 'جستجو در کد',
  glob_files: 'یافتن فایل‌ها',
};

export function ApprovalModal({
  batch,
  worktreeBranch,
  disabled,
  minimized,
  onMinimize,
  onSubmitDecisions,
}: ApprovalModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  const [selectedMap, setSelectedMap] = useState<Record<string, boolean>>({});

  // Sync checkbox selection whenever a new approval batch arrives
  useEffect(() => {
    if (!batch) {
      setSelectedMap({});
      return;
    }
    const initial: Record<string, boolean> = {};
    for (const item of batch.approval_items) {
      initial[item.approval_id] = true;
    }
    setSelectedMap(initial);
  }, [batch]);

  const shouldShowModal = Boolean(batch) && !minimized;

  useEffect(() => {
    const el = dialogRef.current;
    if (!el) return;
    if (shouldShowModal && !el.open) {
      el.showModal();
    } else if (!shouldShowModal && el.open) {
      el.close();
    }
  }, [shouldShowModal]);

  if (!batch) return null;

  const selectedCount = batch.approval_items.filter((it) => Boolean(selectedMap[it.approval_id])).length;

  const handleApproveSelected = () => {
    onSubmitDecisions(
      batch.approval_items.map((item) => ({
        approval_id: item.approval_id,
        approved: Boolean(selectedMap[item.approval_id]),
        tool: item.tool,
      }))
    );
  };

  const handleDenyAll = () => {
    onSubmitDecisions(
      batch.approval_items.map((item) => ({
        approval_id: item.approval_id,
        approved: false,
        tool: item.tool,
      }))
    );
  };

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      {...({ closedby: 'none' } as Record<string, string>)}
      onCancel={(e) => {
        // Esc minimizes to chat bar instead of silently dropping a pending approval
        e.preventDefault();
        onMinimize();
      }}
      className="w-full max-w-2xl rounded-2xl border border-accent/40 bg-canvas text-fg p-0 shadow-2xl shadow-black/60"
    >
      <div dir="rtl" className="flex flex-col max-h-[85vh]">
        {/* Header */}
        <div className="flex items-center justify-between gap-3 px-5 py-4 bg-accent/10 border-b border-tint/[0.08]">
          <div className="flex items-center gap-2.5 min-w-0">
            <span className="w-8 h-8 rounded-xl bg-accent/18 border border-accent/40 text-accent flex items-center justify-center shrink-0">
              <ShieldAlert className="w-4 h-4" />
            </span>
            <div className="min-w-0">
              <h1 id={titleId} className="text-sm font-semibold text-fg-strong">
                تایید اجرای ابزار ({batch.approval_items.length})
              </h1>
              <div className="flex items-center gap-2 mt-0.5 text-[11px] text-fg-secondary">
                <span>حالت فعلی:</span>
                <span className="px-1.5 py-0.2 rounded bg-tint/[0.08] text-fg font-mono">
                  {batch.mode}
                </span>
                {worktreeBranch && (
                  <span dir="ltr" className="text-emerald-400 font-mono bg-emerald-500/10 border border-emerald-500/25 px-1.5 py-0.2 rounded">
                    {worktreeBranch}
                  </span>
                )}
              </div>
            </div>
          </div>

          <button
            type="button"
            onClick={onMinimize}
            title="مشاهده موقت چت (پنجره تایید پایین صفحه می‌ماند)"
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-[11.5px] text-fg-secondary hover:text-fg hover:bg-tint/[0.07] transition-colors cursor-pointer shrink-0"
          >
            <Eye className="w-3.5 h-3.5" />
            <span>مشاهده چت</span>
          </button>
        </div>

        {/* Pending Tools Body */}
        <div className="p-5 space-y-3 overflow-y-auto">
          <p className="text-xs text-fg-secondary leading-relaxed">
            ایجنت درخواست اجرای ابزار زیر را دارد. پیش از اجرا جزئیات را بررسی و تایید یا رد کنید:
          </p>

          {batch.approval_items.map((item) => {
            const isBash = item.tool === 'bash';
            const checked = Boolean(selectedMap[item.approval_id]);
            const friendlyTitle = TOOL_LABELS[item.tool] || item.tool;

            return (
              <div
                key={item.approval_id}
                className={`rounded-xl border p-3.5 space-y-2.5 transition-colors ${
                  checked
                    ? 'border-accent/35 bg-sidebar'
                    : 'border-tint/[0.08] bg-code/60 opacity-70'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <label className="flex items-center gap-2.5 cursor-pointer min-w-0">
                    {batch.approval_items.length > 1 && (
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={(e) =>
                          setSelectedMap((prev) => ({ ...prev, [item.approval_id]: e.target.checked }))
                        }
                        className="accent-accent w-4 h-4 rounded shrink-0"
                      />
                    )}
                    <span className="w-6 h-6 rounded-lg bg-accent/15 text-accent flex items-center justify-center shrink-0">
                      {isBash ? <Terminal className="w-3.5 h-3.5" /> : <FileEdit className="w-3.5 h-3.5" />}
                    </span>
                    <span className="text-xs font-semibold text-fg-strong truncate">{friendlyTitle}</span>
                    <span dir="ltr" className="font-mono text-[11px] px-1.5 py-0.5 rounded bg-tint/[0.06] text-fg-secondary shrink-0">
                      {item.tool}
                    </span>
                  </label>
                </div>

                {item.reason && (
                  <p className="text-[11px] text-fg-muted leading-relaxed">{item.reason}</p>
                )}

                {isBash ? (
                  <div
                    dir="ltr"
                    className="rounded-xl bg-code border border-tint/[0.08] px-3.5 py-2.5 font-mono text-xs text-emerald-400 overflow-x-auto"
                  >
                    <span className="text-fg-muted mr-2 select-none">$</span>
                    {String(item.params?.command || '')}
                    {item.params?.cwd ? (
                      <div className="text-[11px] text-fg-muted mt-1.5">cwd: {String(item.params.cwd)}</div>
                    ) : null}
                  </div>
                ) : item.diff_preview ? (
                  <div className="space-y-1.5">
                    <div dir="ltr" className="font-mono text-xs text-accent-soft truncate">
                      {String(item.params?.file_path || '')}
                    </div>
                    <DiffViewer diff={item.diff_preview} maxHeight="260px" />
                  </div>
                ) : (
                  <pre
                    dir="ltr"
                    className="rounded-xl bg-code border border-tint/[0.08] p-3 font-mono text-xs text-fg overflow-x-auto max-h-60"
                  >
                    {JSON.stringify(item.params, null, 2)}
                  </pre>
                )}
              </div>
            );
          })}
        </div>

        {/* Action Footer */}
        <div className="flex items-center justify-between gap-3 px-5 py-3.5 bg-sidebar border-t border-tint/[0.08]">
          <span className="text-[11px] text-fg-muted">
            {batch.approval_items.length > 1
              ? `${selectedCount} از ${batch.approval_items.length} ابزار انتخاب شده`
              : 'اجرا فقط پس از تایید شما انجام می‌شود'}
          </span>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={disabled}
              onClick={handleDenyAll}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-medium border border-tint/12 bg-tint/[0.04] text-fg hover:bg-rose-500/15 hover:border-rose-500/30 hover:text-rose-400 transition-colors disabled:opacity-50 cursor-pointer"
            >
              <X className="w-3.5 h-3.5" />
              رد درخواست
            </button>
            <button
              type="button"
              autoFocus
              disabled={disabled}
              onClick={handleApproveSelected}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold bg-accent text-accent-fg hover:bg-accent-hover transition-colors disabled:opacity-50 cursor-pointer shadow-lg shadow-accent/20"
            >
              <Check className="w-3.5 h-3.5" />
              {selectedCount === 0 ? 'ادامه بدون اجرا' : 'تایید و اجرا'}
            </button>
          </div>
        </div>
      </div>
    </dialog>
  );
}

interface ApprovalMinimizedBarProps {
  batch: PendingApprovalBatch;
  onExpand: () => void;
}

export function ApprovalMinimizedBar({ batch, onExpand }: ApprovalMinimizedBarProps) {
  return (
    <div
      dir="rtl"
      className="mx-auto w-full max-w-3xl mb-3 rounded-2xl border border-accent/45 bg-banner px-4 py-2.5 flex items-center justify-between gap-3 shadow-xl shadow-black/30"
    >
      <div className="flex items-center gap-2.5 min-w-0">
        <ShieldAlert className="w-4 h-4 text-accent shrink-0" />
        <span className="text-xs font-medium text-fg-strong truncate">
          {batch.approval_items.length} ابزار منتظر تایید شماست ({batch.approval_items.map((i) => i.tool).join('، ')})
        </span>
      </div>
      <button
        type="button"
        onClick={onExpand}
        className="px-3.5 py-1.5 rounded-xl bg-accent hover:bg-accent-hover text-accent-fg text-xs font-semibold transition-colors cursor-pointer shrink-0"
      >
        باز کردن پنجره تایید
      </button>
    </div>
  );
}
