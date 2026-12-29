import { useState } from 'react';
import { Check, FileEdit, ShieldAlert, Terminal, X } from 'lucide-react';
import type { PendingApprovalBatch } from '../types';
import { DiffViewer } from './DiffViewer';

interface ApprovalBannerProps {
  batch: PendingApprovalBatch;
  worktreeBranch?: string;
  disabled?: boolean;
  onSubmitDecisions: (decisions: Array<{ approval_id: string; approved: boolean; tool: string }>) => void;
}

export function ApprovalBanner({ batch, worktreeBranch, disabled, onSubmitDecisions }: ApprovalBannerProps) {
  const [selectedMap, setSelectedMap] = useState<Record<string, boolean>>(() => {
    const initial: Record<string, boolean> = {};
    for (const item of batch.approval_items) {
      initial[item.approval_id] = true;
    }
    return initial;
  });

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
    <div className="mx-auto w-full max-w-3xl mb-3 rounded-2xl border border-[#d97757]/40 bg-[#1f1e1d] shadow-2xl shadow-black/40 overflow-hidden">
      <div className="flex items-center justify-between gap-3 px-4 py-2.5 bg-[#d97757]/10 border-b border-white/[0.07]">
        <div className="flex items-center gap-2">
          <ShieldAlert className="w-4 h-4 text-[#d97757]" />
          <span className="text-xs font-semibold text-[#f5e6df]">
            تایید اجرای ابزار ({batch.approval_items.length})
          </span>
          <span className="text-[11px] px-2 py-0.5 rounded-md bg-white/[0.07] text-[#b8b6ae] font-mono">
            {batch.mode}
          </span>
        </div>
        {worktreeBranch && (
          <span className="text-[11px] text-emerald-300 font-mono bg-emerald-500/10 border border-emerald-500/25 px-2 py-0.5 rounded-md">
            🌿 {worktreeBranch}
          </span>
        )}
      </div>

      <div className="p-3.5 space-y-3 max-h-96 overflow-y-auto">
        {batch.approval_items.map((item) => {
          const isBash = item.tool === 'bash';
          const checked = Boolean(selectedMap[item.approval_id]);
          return (
            <div
              key={item.approval_id}
              className="rounded-xl border border-white/[0.07] bg-[#262624] p-3 space-y-2"
            >
              <div className="flex items-center justify-between gap-2">
                <label className="flex items-center gap-2 cursor-pointer">
                  {batch.approval_items.length > 1 && (
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={(e) =>
                        setSelectedMap((prev) => ({ ...prev, [item.approval_id]: e.target.checked }))
                      }
                      className="accent-[#d97757] w-4 h-4 rounded"
                    />
                  )}
                  {isBash ? (
                    <Terminal className="w-3.5 h-3.5 text-[#d97757]" />
                  ) : (
                    <FileEdit className="w-3.5 h-3.5 text-[#d97757]" />
                  )}
                  <span className="font-mono text-xs font-semibold text-[#eceae4]">{item.tool}</span>
                </label>
                <span className="text-[11px] text-[#8f8d85]">{item.reason}</span>
              </div>

              {isBash ? (
                <div dir="ltr" className="rounded-lg bg-[#181716] border border-white/[0.06] px-3 py-2 font-mono text-xs text-emerald-300">
                  <span className="text-[#7a7871] mr-2">$</span>
                  {String(item.params?.command || '')}
                  {item.params?.cwd ? (
                    <div className="text-[11px] text-[#7a7871] mt-1">cwd: {String(item.params.cwd)}</div>
                  ) : null}
                </div>
              ) : item.diff_preview ? (
                <div className="space-y-1.5">
                  <div dir="ltr" className="font-mono text-xs text-[#e79d83]">
                    {String(item.params?.file_path || '')}
                  </div>
                  <DiffViewer diff={item.diff_preview} maxHeight="220px" />
                </div>
              ) : (
                <pre
                  dir="ltr"
                  className="rounded-lg bg-[#181716] border border-white/[0.06] p-2.5 font-mono text-xs text-[#cfcdc5] overflow-x-auto"
                >
                  {JSON.stringify(item.params, null, 2)}
                </pre>
              )}
            </div>
          );
        })}
      </div>

      <div className="flex items-center justify-end gap-2 px-4 py-2.5 bg-[#1b1a19] border-t border-white/[0.07]">
        <button
          type="button"
          disabled={disabled}
          onClick={handleDenyAll}
          className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-medium border border-white/10 bg-white/[0.04] text-[#d8d6ce] hover:bg-rose-500/15 hover:text-rose-300 transition-colors disabled:opacity-50 cursor-pointer"
        >
          <X className="w-3.5 h-3.5" />
          رد درخواست
        </button>
        <button
          type="button"
          disabled={disabled}
          onClick={handleApproveSelected}
          className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-xs font-semibold bg-[#d97757] text-white hover:bg-[#e48565] transition-colors disabled:opacity-50 cursor-pointer"
        >
          <Check className="w-3.5 h-3.5" />
          تایید و اجرا
        </button>
      </div>
    </div>
  );
}
