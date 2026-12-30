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
      className="w-full max-w-2xl rounded-2xl border border-[#d97757]/40 bg-[#232220] text-[#eceae4] p-0 shadow-2xl shadow-black/60"
    >
      <div dir="rtl" className="flex flex-col max-h-[85vh]">
        {/* Header */}
        <div className="flex items-center justify-between gap-3 px-5 py-4 bg-[#d97757]/12 border-b border-white/[0.08]">
          <div className="flex items-center gap-2.5 min-w-0">
            <span className="w-8 h-8 rounded-xl bg-[#d97757]/20 border border-[#d97757]/40 text-[#f0b097] flex items-center justify-center shrink-0">
              <ShieldAlert className="w-4 h-4" />
            </span>
            <div className="min-w-0">
              <h1 id={titleId} className="text-sm font-semibold text-[#faf9f5]">
                تایید اجرای ابزار ({batch.approval_items.length})
              </h1>
              <div className="flex items-center gap-2 mt-0.5 text-[11px] text-[#b8b6ae]">
                <span>حالت فعلی:</span>
                <span className="px-1.5 py-0.2 rounded bg-white/[0.08] text-[#eceae4] font-mono">
                  {batch.mode}
                </span>
                {worktreeBranch && (
                  <span dir="ltr" className="text-emerald-300 font-mono bg-emerald-500/10 border border-emerald-500/25 px-1.5 py-0.2 rounded">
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
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-[11.5px] text-[#b8b6ae] hover:text-[#eceae4] hover:bg-white/[0.07] transition-colors cursor-pointer shrink-0"
          >
            <Eye className="w-3.5 h-3.5" />
            <span>مشاهده چت</span>
          </button>
        </div>

        {/* Pending Tools Body */}
        <div className="p-5 space-y-3 overflow-y-auto">
          <p className="text-xs text-[#a8a69e] leading-relaxed">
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
                    ? 'border-[#d97757]/35 bg-[#1b1a19]'
                    : 'border-white/[0.07] bg-[#1a1918]/60 opacity-70'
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
                        className="accent-[#d97757] w-4 h-4 rounded shrink-0"
                      />
                    )}
                    <span className="w-6 h-6 rounded-lg bg-[#d97757]/15 text-[#d97757] flex items-center justify-center shrink-0">
                      {isBash ? <Terminal className="w-3.5 h-3.5" /> : <FileEdit className="w-3.5 h-3.5" />}
                    </span>
                    <span className="text-xs font-semibold text-[#faf9f5] truncate">{friendlyTitle}</span>
                    <span dir="ltr" className="font-mono text-[11px] px-1.5 py-0.5 rounded bg-white/[0.06] text-[#cfcdc5] shrink-0">
                      {item.tool}
                    </span>
                  </label>
                </div>

                {item.reason && (
                  <p className="text-[11px] text-[#8f8d85] leading-relaxed">{item.reason}</p>
                )}

                {isBash ? (
                  <div
                    dir="ltr"
                    className="rounded-xl bg-[#141312] border border-white/[0.07] px-3.5 py-2.5 font-mono text-xs text-emerald-300 overflow-x-auto"
                  >
                    <span className="text-[#7a7871] mr-2 select-none">$</span>
                    {String(item.params?.command || '')}
                    {item.params?.cwd ? (
                      <div className="text-[11px] text-[#7a7871] mt-1.5">cwd: {String(item.params.cwd)}</div>
                    ) : null}
                  </div>
                ) : item.diff_preview ? (
                  <div className="space-y-1.5">
                    <div dir="ltr" className="font-mono text-xs text-[#e79d83] truncate">
                      {String(item.params?.file_path || '')}
                    </div>
                    <DiffViewer diff={item.diff_preview} maxHeight="260px" />
                  </div>
                ) : (
                  <pre
                    dir="ltr"
                    className="rounded-xl bg-[#141312] border border-white/[0.07] p-3 font-mono text-xs text-[#cfcdc5] overflow-x-auto max-h-60"
                  >
                    {JSON.stringify(item.params, null, 2)}
                  </pre>
                )}
              </div>
            );
          })}
        </div>

        {/* Action Footer */}
        <div className="flex items-center justify-between gap-3 px-5 py-3.5 bg-[#1b1a19] border-t border-white/[0.08]">
          <span className="text-[11px] text-[#8f8d85]">
            {batch.approval_items.length > 1
              ? `${selectedCount} از ${batch.approval_items.length} ابزار انتخاب شده`
              : 'اجرا فقط پس از تایید شما انجام می‌شود'}
          </span>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={disabled}
              onClick={handleDenyAll}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-medium border border-white/10 bg-white/[0.04] text-[#d8d6ce] hover:bg-rose-500/15 hover:border-rose-500/30 hover:text-rose-300 transition-colors disabled:opacity-50 cursor-pointer"
            >
              <X className="w-3.5 h-3.5" />
              رد درخواست
            </button>
            <button
              type="button"
              autoFocus
              disabled={disabled}
              onClick={handleApproveSelected}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold bg-[#d97757] text-white hover:bg-[#e48565] transition-colors disabled:opacity-50 cursor-pointer shadow-lg shadow-[#d97757]/20"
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
      className="mx-auto w-full max-w-3xl mb-3 rounded-2xl border border-[#d97757]/45 bg-[#2a221f] px-4 py-2.5 flex items-center justify-between gap-3 shadow-xl shadow-black/30"
    >
      <div className="flex items-center gap-2.5 min-w-0">
        <ShieldAlert className="w-4 h-4 text-[#d97757] shrink-0" />
        <span className="text-xs font-medium text-[#f5e6df] truncate">
          {batch.approval_items.length} ابزار منتظر تایید شماست ({batch.approval_items.map((i) => i.tool).join('، ')})
        </span>
      </div>
      <button
        type="button"
        onClick={onExpand}
        className="px-3.5 py-1.5 rounded-xl bg-[#d97757] hover:bg-[#e48565] text-white text-xs font-semibold transition-colors cursor-pointer shrink-0"
      >
        باز کردن پنجره تایید
      </button>
    </div>
  );
}
