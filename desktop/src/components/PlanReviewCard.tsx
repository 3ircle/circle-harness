import { useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Check, ClipboardList, MessageSquareWarning, ShieldCheck } from 'lucide-react';
import type { PendingPlanReview } from '../types';

interface PlanReviewCardProps {
  review: PendingPlanReview;
  disabled?: boolean;
  onDecision: (payload: {
    approved: boolean;
    target_mode: 'accept_edits' | 'manual' | 'bypass_permissions';
    feedback: string;
  }) => void;
}

export function PlanReviewCard({ review, disabled, onDecision }: PlanReviewCardProps) {
  const [feedback, setFeedback] = useState('');
  const [showRevision, setShowRevision] = useState(false);

  return (
    <div className="mx-auto w-full max-w-3xl mb-3 rounded-2xl border border-emerald-400/30 bg-sidebar shadow-xl shadow-black/35 overflow-hidden">
      <div className="flex items-center justify-between gap-2 px-4 py-2.5 bg-emerald-500/10 border-b border-tint/[0.07]">
        <div className="flex items-center gap-2 min-w-0">
          <ClipboardList className="w-4 h-4 text-emerald-400 shrink-0" />
          <span dir="auto" className="text-xs font-semibold text-fg-strong truncate">
            بررسی پلن اجرا: {review.title}
          </span>
        </div>
        {review.plan_file && (
          <span dir="ltr" className="text-[10.5px] font-mono text-fg-muted shrink-0">
            {review.plan_file}
          </span>
        )}
      </div>

      <div dir="auto" className="p-4 max-h-72 overflow-y-auto claude-prose text-xs border-b border-tint/[0.07]">
        <ReactMarkdown remarkPlugins={[remarkGfm]}>{review.plan}</ReactMarkdown>
      </div>

      {showRevision && (
        <div className="px-4 py-3 bg-code border-b border-tint/[0.07] space-y-2">
          <textarea
            dir="auto"
            rows={2}
            disabled={disabled}
            value={feedback}
            onChange={(e) => setFeedback(e.target.value)}
            placeholder="چه تغییراتی در پلن می‌خوای اعمال بشه؟"
            className="w-full rounded-xl bg-canvas border border-tint/12 px-3 py-2 text-xs text-fg placeholder:text-fg-muted focus:outline-none focus:border-accent/50"
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowRevision(false)}
              className="px-3 py-1.5 rounded-lg text-xs text-fg-secondary hover:bg-tint/[0.06] cursor-pointer"
            >
              انصراف
            </button>
            <button
              type="button"
              disabled={disabled || !feedback.trim()}
              onClick={() =>
                onDecision({
                  approved: false,
                  target_mode: 'accept_edits',
                  feedback: feedback.trim(),
                })
              }
              className="px-3.5 py-1.5 rounded-lg bg-amber-500/20 border border-amber-400/40 text-amber-400 hover:bg-amber-500/30 text-xs font-medium cursor-pointer disabled:opacity-50"
            >
              ارسال بازخورد برای اصلاح پلن
            </button>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 bg-code">
        <button
          type="button"
          disabled={disabled}
          onClick={() => setShowRevision((v) => !v)}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-tint/[0.05] hover:bg-tint/[0.1] text-fg-secondary text-xs transition-colors cursor-pointer"
        >
          <MessageSquareWarning className="w-3.5 h-3.5 text-amber-400" />
          درخواست اصلاح پلن
        </button>

        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            disabled={disabled}
            onClick={() =>
              onDecision({ approved: true, target_mode: 'manual', feedback: feedback.trim() })
            }
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-tint/[0.06] hover:bg-tint/[0.12] text-fg text-xs transition-colors cursor-pointer"
          >
            <ShieldCheck className="w-3.5 h-3.5 text-fg-secondary" />
            تایید (Manual)
          </button>

          <button
            type="button"
            disabled={disabled}
            onClick={() =>
              onDecision({ approved: true, target_mode: 'accept_edits', feedback: feedback.trim() })
            }
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium transition-colors cursor-pointer"
          >
            <Check className="w-3.5 h-3.5" />
            تایید و اجرا (Accept Edits)
          </button>

          <button
            type="button"
            disabled={disabled}
            onClick={() =>
              onDecision({ approved: true, target_mode: 'bypass_permissions', feedback: feedback.trim() })
            }
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-accent/18 border border-accent/40 hover:bg-accent/28 text-fg-strong text-xs transition-colors cursor-pointer"
          >
            تایید (Bypass)
          </button>
        </div>
      </div>
    </div>
  );
}
