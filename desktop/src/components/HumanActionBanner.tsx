import { ExternalLink, Eye, EyeOff, RefreshCw, ShieldQuestion } from 'lucide-react';
import type { HumanActionNotice } from '../types';

interface HumanActionBannerProps {
  notice: HumanActionNotice;
  busy?: boolean;
  onOpenVisibleBrowser: () => void;
  onVerifyAndResume: (switchBackToHeadless: boolean) => void;
  onDismiss: () => void;
}

export function HumanActionBanner({
  notice,
  busy,
  onOpenVisibleBrowser,
  onVerifyAndResume,
  onDismiss,
}: HumanActionBannerProps) {
  const isCaptcha = notice.reason === 'verification_required';

  return (
    <div
      dir="rtl"
      className="mx-auto w-full max-w-3xl mb-3 rounded-2xl border border-accent/40 bg-banner p-4 shadow-lg"
    >
      <div className="flex items-start gap-3">
        <div className="p-2 rounded-xl bg-accent/18 text-accent shrink-0">
          <ShieldQuestion className="w-4 h-4" />
        </div>

        <div className="flex-1 min-w-0">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-xs font-semibold text-fg-strong">
              {isCaptcha
                ? 'نیاز به حل کپچا / تایید انسانی در مرورگر'
                : 'نیاز به ورود (Login) در مرورگر'}
            </h3>
            <button
              type="button"
              onClick={onDismiss}
              className="text-xs text-fg-secondary hover:text-fg cursor-pointer"
            >
              بستن
            </button>
          </div>
          <p className="text-xs text-fg-secondary mt-1 leading-relaxed">
            {isCaptcha
              ? 'پنجره مرورگر را باز کن، کپچا را حل کن و بعد روی «حل شد — ادامه» بزن.'
              : 'پنجره مرورگر را باز کن، یک بار وارد حساب کاربری شو و بعد ادامه بده.'}
          </p>

          <div className="flex flex-wrap items-center gap-2 mt-3">
            <button
              type="button"
              disabled={busy}
              onClick={onOpenVisibleBrowser}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-accent text-accent-fg hover:bg-accent-hover transition-colors disabled:opacity-50 cursor-pointer"
            >
              <Eye className="w-3.5 h-3.5" />
              باز کردن مرورگر (Visible)
              <ExternalLink className="w-3 h-3" />
            </button>

            <button
              type="button"
              disabled={busy}
              onClick={() => onVerifyAndResume(false)}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-medium bg-tint/10 text-fg hover:bg-tint/15 transition-colors disabled:opacity-50 cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${busy ? 'animate-spin' : ''}`} />
              حل شد — ادامه
            </button>

            <button
              type="button"
              disabled={busy}
              onClick={() => onVerifyAndResume(true)}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-medium border border-tint/12 text-fg-secondary hover:bg-tint/[0.06] transition-colors disabled:opacity-50 cursor-pointer"
            >
              <EyeOff className="w-3.5 h-3.5" />
              حل شد — Headless
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
