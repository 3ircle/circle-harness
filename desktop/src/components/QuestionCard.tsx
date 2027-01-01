import { useState } from 'react';
import { Check, HelpCircle, Send } from 'lucide-react';
import type { PendingQuestionBatch } from '../types';

interface QuestionCardProps {
  batch: PendingQuestionBatch;
  disabled?: boolean;
  onSubmit: (answers: Record<string, unknown>) => void;
}

export function QuestionCard({ batch, disabled, onSubmit }: QuestionCardProps) {
  const [selected, setSelected] = useState<Record<string, string[]>>({});
  const [customText, setCustomText] = useState<Record<string, string>>({});

  const toggleOption = (qId: string, label: string, multi: boolean) => {
    setSelected((prev) => {
      const current = prev[qId] || [];
      if (multi) {
        return {
          ...prev,
          [qId]: current.includes(label) ? current.filter((x) => x !== label) : [...current, label],
        };
      }
      return { ...prev, [qId]: [label] };
    });
  };

  const handleSubmit = () => {
    const formatted: Record<string, unknown> = {};
    for (const q of batch.questions) {
      const picks = [...(selected[q.id] || [])];
      const other = (customText[q.id] || '').trim();
      if (other) picks.push(other);
      formatted[q.question] = q.multi_select ? picks : picks[0] || '';
    }
    onSubmit(formatted);
  };

  const hasAnyAnswer = batch.questions.some(
    (q) => (selected[q.id] && selected[q.id].length > 0) || (customText[q.id] || '').trim().length > 0
  );

  return (
    <div className="mx-auto w-full max-w-3xl mb-3 rounded-2xl border border-accent/35 bg-sidebar shadow-xl shadow-black/30 overflow-hidden">
      <div className="flex items-center gap-2 px-4 py-2.5 bg-accent/10 border-b border-tint/[0.07]">
        <HelpCircle className="w-4 h-4 text-accent shrink-0" />
        <span className="text-xs font-medium text-fg-strong">سوال ایجنت قبل از ادامه</span>
      </div>

      <div className="p-4 space-y-4 max-h-80 overflow-y-auto">
        {batch.questions.map((q) => {
          const picks = selected[q.id] || [];
          return (
            <div key={q.id} className="space-y-2">
              <div className="flex items-center gap-2">
                {q.header && (
                  <span className="px-2 py-0.5 rounded-md bg-tint/[0.06] text-[10.5px] font-mono text-accent-soft">
                    {q.header}
                  </span>
                )}
                <p dir="auto" className="text-sm font-medium text-fg-strong">
                  {q.question}
                </p>
              </div>

              {q.options.length > 0 && (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  {q.options.map((opt) => {
                    const isActive = picks.includes(opt.label);
                    return (
                      <button
                        key={opt.label}
                        type="button"
                        disabled={disabled}
                        onClick={() => toggleOption(q.id, opt.label, Boolean(q.multi_select))}
                        className={`text-left px-3 py-2 rounded-xl border transition-colors cursor-pointer ${
                          isActive
                            ? 'bg-accent/15 border-accent/60 text-fg-strong'
                            : 'bg-canvas border-tint/[0.08] text-fg-secondary hover:border-tint/[0.18]'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span dir="auto" className="text-xs font-medium">
                            {opt.label}
                          </span>
                          {isActive && <Check className="w-3.5 h-3.5 text-accent shrink-0" />}
                        </div>
                        {opt.description && (
                          <p dir="auto" className="mt-0.5 text-[11px] text-fg-muted leading-snug">
                            {opt.description}
                          </p>
                        )}
                      </button>
                    );
                  })}
                </div>
              )}

              <input
                type="text"
                dir="auto"
                disabled={disabled}
                value={customText[q.id] || ''}
                onChange={(e) => setCustomText((prev) => ({ ...prev, [q.id]: e.target.value }))}
                placeholder="یا پاسخ دلخواه خودت را بنویس..."
                className="w-full rounded-xl bg-canvas border border-tint/[0.09] px-3 py-2 text-xs text-fg placeholder:text-fg-muted focus:outline-none focus:border-accent/50"
              />
            </div>
          );
        })}
      </div>

      <div className="flex items-center justify-end gap-2 px-4 py-2.5 border-t border-tint/[0.07] bg-code">
        <button
          type="button"
          disabled={disabled || !hasAnyAnswer}
          onClick={handleSubmit}
          className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-xl bg-accent hover:bg-accent-hover disabled:bg-tint/[0.08] disabled:text-fg-muted text-accent-fg text-xs font-medium transition-colors cursor-pointer"
        >
          <Send className="w-3.5 h-3.5" />
          ارسال پاسخ و ادامه
        </button>
      </div>
    </div>
  );
}
