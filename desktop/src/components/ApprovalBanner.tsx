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
    <div className="mx-auto w-full max-w-3xl mb-3 rounded-2xl border border-accent/40 bg-sidebar shadow-2xl shadow-black/40 overflow-hidden">
      <div className="flex items-center justify-between gap-3 px-4 py-2.5 bg-accent/10 border-b border-tint/[0.08]">
        <div className="flex items-center gap-2">
          <ShieldAlert className="w-4 h-4 text-accent" />
          <span className="text-xs font-semibold text-fg-strong">
            تایید اجرای ابزار ({batch.approval_items.length})
          </span>
          <span className="text-[11px] px-2 py-0.5 rounded-md bg-tint/[0.07] text-fg-secondary font-mono">
            {batch.mode}
          </span>
        </div>
        {worktreeBranch && (
          <span className="text-[11px] text-emerald-400 font-mono bg-emerald-500/10 border border-emerald-500/25 px-2 py-0.5 rounded-md">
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
              className="rounded-xl border border-tint/[0.08] bg-canvas p-3 space-y-2"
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
                      className="accent-accent w-4 h-4 rounded"
                    />
                  )}
                  {isBash ? (
                    <Terminal className="w-3.5 h-3.5 text-accent" />
                  ) : (
                    <FileEdit className="w-3.5 h-3.5 text-accent" />
                  )}
                  <span className="font-mono text-xs font-semibold text-fg-strong">{item.tool}</span>
                </label>
                <span className="text-[11px] text-fg-muted">{item.reason}</span>
              </div>

              {isBash ? (
                <div dir="ltr" className="rounded-lg bg-code border border-tint/[0.07] px-3 py-2 font-mono text-xs text-emerald-400">
                  <span className="text-fg-muted mr-2">$</span>
                  {String(item.params?.command || '')}
                  {item.params?.cwd ? (
                    <div className="text-[11px] text-fg-muted mt-1">cwd: {String(item.params.cwd)}</div>
                  ) : null}
                </div>
              ) : item.diff_preview ? (
                <div className="space-y-1.5">
                  <div dir="ltr" className="font-mono text-xs text-accent-soft">
                    {String(item.params?.file_path || '')}
                  </div>
                  <DiffViewer diff={item.diff_preview} maxHeight="220px" />
                </div>
              ) : (
                <pre
                  dir="ltr"
                  className="rounded-lg bg-code border border-tint/[0.07] p-2.5 font-mono text-xs text-fg overflow-x-auto"
                >
                  {JSON.stringify(item.params, null, 2)}
                </pre>
              )}
            </div>
          );
        })}
      </div>

      <div className="flex items-center justify-end gap-2 px-4 py-2.5 bg-inset border-t border-tint/[0.08]">
        <button
          type="button"
          disabled={disabled}
          onClick={handleDenyAll}
          className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-medium border border-tint/12 bg-tint/[0.04] text-fg hover:bg-rose-500/15 hover:text-rose-400 transition-colors disabled:opacity-50 cursor-pointer"
        >
          <X className="w-3.5 h-3.5" />
          رد درخواست
        </button>
        <button
          type="button"
          disabled={disabled}
          onClick={handleApproveSelected}
          className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-xs font-semibold bg-accent text-accent-fg hover:bg-accent-hover transition-colors disabled:opacity-50 cursor-pointer"
        >
          <Check className="w-3.5 h-3.5" />
          تایید و اجرا
        </button>
      </div>
    </div>
  );
}
