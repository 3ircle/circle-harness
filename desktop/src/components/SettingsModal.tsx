import { useEffect, useId, useRef, useState } from 'react';
import {
  Clock,
  ExternalLink,
  Globe,
  RotateCcw,
  Settings,
  Shield,
  Shuffle,
  Sliders,
  X,
} from 'lucide-react';
import type { AppSettings, BrowserStatus, PermissionMode, ProviderId } from '../types';
import { PROVIDER_META, ProviderAvatar } from './ProviderAvatar';

interface SettingsModalProps {
  open: boolean;
  settings: AppSettings;
  browserStatus: BrowserStatus | null;
  browserBusy: boolean;
  onClose: () => void;
  onSave: (next: AppSettings) => Promise<void>;
  onOpenVisibleBrowser: (provider: ProviderId) => void;
}

const DELAY_PRESETS = [
  { value: 0, label: 'بدون تاخیر' },
  { value: 3, label: '۳ ثانیه' },
  { value: 5, label: '۵ ثانیه' },
  { value: 10, label: '۱۰ ثانیه' },
  { value: 15, label: '۱۵ ثانیه' },
];

const JITTER_PRESETS = [
  { value: 0, label: 'خاموش' },
  { value: 2, label: '۰ تا ۲ ثانیه' },
  { value: 4, label: '۰ تا ۴ ثانیه' },
  { value: 8, label: '۰ تا ۸ ثانیه' },
];

const PERMISSION_OPTIONS: Array<{ value: PermissionMode; title: string; desc: string }> = [
  { value: 'manual', title: 'Manual', desc: 'پاپ‌آپ تایید قبل از تغییر فایل یا دستور' },
  { value: 'accept_edits', title: 'Accept Edits', desc: 'ویرایش خودکار؛ تایید فقط برای bash' },
  { value: 'plan', title: 'Plan', desc: 'طراحی و بررسی؛ تغییرات با تایید شما' },
  { value: 'bypass_permissions', title: 'Bypass', desc: 'اجرای خودکار همه ابزارها' },
];

const PROVIDERS: ProviderId[] = ['qwen', 'deepseek'];

const MIN_DELAY = 0;
const MAX_DELAY = 300;
const MIN_STEPS = 1;
const MAX_STEPS = 30;

function validateDelayInput(raw: string): { valid: boolean; value: number; error: string } {
  const trimmed = raw.trim();
  if (!trimmed) {
    return { valid: false, value: 0, error: 'لطفاً عدد تاخیر را وارد کنید (برای غیرفعال کردن، 0 بگذارید).' };
  }
  const normalized = trimmed.replace(/[۰-۹]/g, (d) => String(d.charCodeAt(0) - 0x06f0));
  const num = Number(normalized);
  if (!Number.isFinite(num)) {
    return { valid: false, value: 0, error: 'مقدار واردشده باید یک عدد معتبر باشد.' };
  }
  if (num < MIN_DELAY || num > MAX_DELAY) {
    return {
      valid: false,
      value: 0,
      error: `مقدار تاخیر باید بین ${MIN_DELAY} تا ${MAX_DELAY} ثانیه باشد.`,
    };
  }
  return { valid: true, value: Math.round(num * 100) / 100, error: '' };
}

export function SettingsModal({
  open,
  settings,
  browserStatus,
  browserBusy,
  onClose,
  onSave,
  onOpenVisibleBrowser,
}: SettingsModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const delayInputRef = useRef<HTMLInputElement>(null);
  const titleId = useId();
  const delayInputId = useId();
  const delayHelpId = useId();
  const delayErrorId = useId();
  const maxStepsId = useId();
  const providerGroupName = useId();
  const permGroupName = useId();

  const [provider, setProvider] = useState<ProviderId>(settings.active_provider || 'deepseek');
  const [delayRaw, setDelayRaw] = useState(String(settings.message_delay_seconds ?? 0));
  const [jitter, setJitter] = useState<number>(settings.random_jitter_seconds ?? 0);
  const [defaultMode, setDefaultMode] = useState<PermissionMode>(settings.default_permission_mode || 'manual');
  const [maxSteps, setMaxSteps] = useState<number>(settings.max_steps ?? 12);
  const [fieldError, setFieldError] = useState('');
  const [submitError, setSubmitError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    const el = dialogRef.current;
    if (!el) return;
    if (open && !el.open) {
      setProvider(settings.active_provider || 'deepseek');
      setDelayRaw(String(settings.message_delay_seconds ?? 0));
      setJitter(settings.random_jitter_seconds ?? 0);
      setDefaultMode(settings.default_permission_mode || 'manual');
      setMaxSteps(settings.max_steps ?? 12);
      setFieldError('');
      setSubmitError('');
      el.showModal();
    } else if (!open && el.open) {
      el.close();
    }
  }, [
    open,
    settings.active_provider,
    settings.message_delay_seconds,
    settings.random_jitter_seconds,
    settings.default_permission_mode,
    settings.max_steps,
  ]);

  // Fallback light-dismiss for runtimes without native `closedby="any"` support
  useEffect(() => {
    const el = dialogRef.current;
    if (!el || 'closedBy' in HTMLDialogElement.prototype) return;
    const isOutside = (e: PointerEvent) => {
      const r = el.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    let pressedOutside = false;
    const onDown = (e: PointerEvent) => {
      pressedOutside = isOutside(e);
    };
    const onUp = (e: PointerEvent) => {
      if (pressedOutside && isOutside(e)) el.close();
    };
    el.addEventListener('pointerdown', onDown);
    el.addEventListener('pointerup', onUp);
    return () => {
      el.removeEventListener('pointerdown', onDown);
      el.removeEventListener('pointerup', onUp);
    };
  }, []);

  const handleDelayChange = (val: string) => {
    setDelayRaw(val);
    if (fieldError) setFieldError('');
    if (submitError) setSubmitError('');
  };

  const handleDelayBlur = () => {
    const res = validateDelayInput(delayRaw);
    if (!res.valid) {
      setFieldError(res.error);
    }
  };

  const handlePresetClick = (seconds: number) => {
    setDelayRaw(String(seconds));
    setFieldError('');
    setSubmitError('');
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const res = validateDelayInput(delayRaw);
    if (!res.valid) {
      setFieldError(res.error);
      delayInputRef.current?.focus();
      return;
    }

    setSubmitting(true);
    setFieldError('');
    setSubmitError('');
    try {
      await onSave({
        message_delay_seconds: res.value,
        random_jitter_seconds: jitter,
        active_provider: provider,
        default_permission_mode: defaultMode,
        max_steps: Math.max(MIN_STEPS, Math.min(MAX_STEPS, Math.round(maxSteps))),
      });
      onClose();
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : 'ذخیره تنظیمات با خطا مواجه شد.');
    } finally {
      setSubmitting(false);
    }
  };

  const parsedCurrent = validateDelayInput(delayRaw);
  const sliderDelayValue = parsedCurrent.valid ? Math.min(60, parsedCurrent.value) : 0;
  const describedBy = fieldError ? `${delayHelpId} ${delayErrorId}` : delayHelpId;
  const isBrowserForSelected = browserStatus?.running && browserStatus.provider === provider;

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      {...({ closedby: 'any' } as Record<string, string>)}
      onClose={onClose}
      className="w-full max-w-xl rounded-2xl border border-white/10 bg-[#262624] text-[#eceae4] p-0 shadow-2xl shadow-black/60"
    >
      <form onSubmit={handleSubmit} dir="rtl" noValidate className="flex flex-col max-h-[88vh]">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-white/[0.07] shrink-0">
          <div className="flex items-center gap-2.5">
            <ProviderAvatar provider={provider} size="sm" />
            <div>
              <h1 id={titleId} className="text-sm font-semibold flex items-center gap-1.5">
                <Settings className="w-3.5 h-3.5 text-[#d97757]" />
                <span>تنظیمات و پروفایل هوش مصنوعی</span>
              </h1>
              <p className="text-[11px] text-[#8f8d85] mt-0.5">
                پرووایدر فعال: {PROVIDER_META[provider].name} ({PROVIDER_META[provider].host})
              </p>
            </div>
          </div>
          <button
            type="button"
            aria-label="بستن"
            onClick={onClose}
            className="p-1.5 rounded-lg text-[#8f8d85] hover:bg-white/[0.07] hover:text-[#eceae4] cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Scrollable Content */}
        <div className="p-5 space-y-5 overflow-y-auto">
          {submitError && (
            <div
              role="alert"
              className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-300"
            >
              {submitError}
            </div>
          )}

          {/* Section 1: AI Provider & Browser Profile */}
          <fieldset className="space-y-2.5 border-0 p-0 m-0">
            <div className="flex items-center justify-between gap-2">
              <legend className="flex items-center gap-1.5 text-xs font-semibold text-[#eceae4]">
                <Globe className="w-3.5 h-3.5 text-[#d97757]" />
                <span>سرویس هوش مصنوعی فعال</span>
              </legend>

              <button
                type="button"
                disabled={browserBusy}
                onClick={() => onOpenVisibleBrowser(provider)}
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[#1f1e1d] hover:bg-white/[0.07] border border-white/[0.09] text-[11px] text-[#d8d6ce] hover:text-white transition-colors cursor-pointer disabled:opacity-50"
              >
                <ExternalLink className="w-3 h-3 text-[#d97757]" />
                <span>
                  {isBrowserForSelected
                    ? 'پنجره مرورگر باز است'
                    : `باز کردن مرورگر ${PROVIDER_META[provider].name} (لاگین)`}
                </span>
              </button>
            </div>

            <div className="grid grid-cols-2 gap-2.5">
              {PROVIDERS.map((pid) => {
                const meta = PROVIDER_META[pid];
                const selected = provider === pid;
                const liveForThis = browserStatus?.running && browserStatus.provider === pid;
                return (
                  <label
                    key={pid}
                    className={`flex items-start gap-3 p-3 rounded-xl border cursor-pointer transition-all ${
                      selected
                        ? 'border-[#d97757] bg-[#d97757]/12 text-[#faf9f5]'
                        : 'border-white/[0.08] bg-[#1f1e1d] text-[#b8b6ae] hover:border-white/20 hover:text-[#eceae4]'
                    }`}
                  >
                    <input
                      type="radio"
                      name={providerGroupName}
                      value={pid}
                      checked={selected}
                      onChange={() => setProvider(pid)}
                      className="sr-only"
                    />
                    <ProviderAvatar provider={pid} size="md" />
                    <span className="min-w-0 flex-1 space-y-0.5">
                      <span className="flex items-center justify-between gap-1">
                        <span className="text-xs font-semibold">{meta.name}</span>
                        {liveForThis && (
                          <span className="inline-flex items-center gap-1 text-[10px] text-emerald-300">
                            <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
                            فعال
                          </span>
                        )}
                      </span>
                      <span dir="ltr" className="block text-[10.5px] font-mono text-[#8f8d85] text-right">
                        {meta.host}
                      </span>
                      <span className="block text-[10.5px] text-[#8f8d85] leading-snug pt-0.5">
                        {meta.subtitle}
                      </span>
                    </span>
                  </label>
                );
              })}
            </div>
          </fieldset>

          {/* Section 2: Message Delay & Anti-Ban Pacing */}
          <div className="rounded-xl border border-white/[0.07] bg-[#1f1e1d] p-4 space-y-4">
            <div className="space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <label
                  htmlFor={delayInputId}
                  className="flex items-center gap-1.5 text-xs font-semibold text-[#eceae4]"
                >
                  <Clock className="w-3.5 h-3.5 text-[#d97757]" />
                  <span>تاخیر ارسال پیام (ثانیه)</span>
                </label>
                <span dir="ltr" className="text-xs font-mono text-[#f0b097]">
                  {parsedCurrent.valid ? `${parsedCurrent.value}s` : '--'}
                  {jitter > 0 ? ` (+0..${jitter}s)` : ''}
                </span>
              </div>

              <div className="flex items-center gap-2.5">
                <input
                  type="range"
                  aria-label="اسلایدر تاخیر ارسال پیام"
                  min={0}
                  max={60}
                  step={1}
                  value={sliderDelayValue}
                  onChange={(e) => handleDelayChange(e.target.value)}
                  className="flex-1 accent-[#d97757] cursor-pointer"
                />
                <div className="flex items-center gap-1.5 shrink-0">
                  <input
                    ref={delayInputRef}
                    id={delayInputId}
                    name="message_delay_seconds"
                    type="number"
                    inputMode="decimal"
                    dir="ltr"
                    min={MIN_DELAY}
                    max={MAX_DELAY}
                    step="1"
                    autoFocus
                    enterKeyHint="done"
                    value={delayRaw}
                    aria-invalid={fieldError ? 'true' : undefined}
                    aria-describedby={describedBy}
                    onChange={(e) => handleDelayChange(e.target.value)}
                    onBlur={handleDelayBlur}
                    className={`w-20 px-2.5 py-1.5 rounded-lg bg-[#262624] border text-xs font-mono text-center text-[#eceae4] focus:outline-none transition-colors ${
                      fieldError
                        ? 'border-rose-400/70 focus:border-rose-400'
                        : 'border-white/10 focus:border-[#d97757]'
                    }`}
                  />
                  <button
                    type="button"
                    title="بازنشانی به ۰"
                    onClick={() => handlePresetClick(0)}
                    className="p-1.5 rounded-lg bg-[#262624] border border-white/[0.08] text-[#8f8d85] hover:text-[#eceae4] hover:border-white/20 transition-colors cursor-pointer"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>

              {fieldError && (
                <p id={delayErrorId} role="alert" className="text-[11.5px] text-rose-300 leading-relaxed">
                  {fieldError}
                </p>
              )}

              <div className="flex flex-wrap gap-1.5">
                {DELAY_PRESETS.map((preset) => {
                  const isSelected = parsedCurrent.valid && parsedCurrent.value === preset.value;
                  return (
                    <button
                      key={preset.value}
                      type="button"
                      onClick={() => handlePresetClick(preset.value)}
                      className={`px-2.5 py-1 rounded-lg text-[11px] border transition-colors cursor-pointer ${
                        isSelected
                          ? 'border-[#d97757] bg-[#d97757]/15 text-[#f0b097] font-medium'
                          : 'border-white/[0.08] bg-[#262624] text-[#a8a69e] hover:border-white/20 hover:text-[#eceae4]'
                      }`}
                    >
                      {preset.label}
                    </button>
                  );
                })}
              </div>

              <p id={delayHelpId} className="text-[11px] text-[#8f8d85] leading-relaxed">
                این مکث پیش از ارسال هر پیام (از جمله مراحل خودکار ابزارهای ایجنت) اعمال می‌شود. پیشنهاد برای جلوگیری از محدودیت اکانت: ۵ تا ۱۵ ثانیه.
              </p>
            </div>

            {/* Random Jitter */}
            <div className="pt-3 border-t border-white/[0.06] space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 text-xs font-medium text-[#d8d6ce]">
                  <Shuffle className="w-3.5 h-3.5 text-[#d97757]" />
                  <span>تاخیر تصادفی انسانی (Jitter)</span>
                </span>
                <span className="text-[11px] text-[#8f8d85]">برای غیررباتیک شدن فاصله پیام‌ها</span>
              </div>
              <div className="grid grid-cols-4 gap-1.5">
                {JITTER_PRESETS.map((jp) => (
                  <button
                    key={jp.value}
                    type="button"
                    onClick={() => setJitter(jp.value)}
                    className={`px-2 py-1.5 rounded-lg text-[11px] border transition-colors cursor-pointer ${
                      jitter === jp.value
                        ? 'border-[#d97757] bg-[#d97757]/15 text-[#f0b097] font-medium'
                        : 'border-white/[0.08] bg-[#262624] text-[#a8a69e] hover:border-white/20 hover:text-[#eceae4]'
                    }`}
                  >
                    {jp.label}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Section 3: Agent Defaults */}
          <div className="rounded-xl border border-white/[0.07] bg-[#1f1e1d] p-4 space-y-4">
            <fieldset className="space-y-2 border-0 p-0 m-0">
              <legend className="flex items-center gap-1.5 text-xs font-semibold text-[#eceae4] mb-2">
                <Shield className="w-3.5 h-3.5 text-[#d97757]" />
                <span>سطح دسترسی پیش‌فرض پروژه‌های جدید</span>
              </legend>
              <div className="grid grid-cols-2 gap-2">
                {PERMISSION_OPTIONS.map((opt) => {
                  const selected = defaultMode === opt.value;
                  return (
                    <label
                      key={opt.value}
                      className={`p-2.5 rounded-xl border cursor-pointer transition-colors ${
                        selected
                          ? 'border-[#d97757] bg-[#d97757]/12 text-[#faf9f5]'
                          : 'border-white/[0.08] bg-[#262624] text-[#b8b6ae] hover:border-white/20'
                      }`}
                    >
                      <input
                        type="radio"
                        name={permGroupName}
                        value={opt.value}
                        checked={selected}
                        onChange={() => setDefaultMode(opt.value)}
                        className="sr-only"
                      />
                      <span className="block text-xs font-semibold">{opt.title}</span>
                      <span className="block text-[10.5px] text-[#8f8d85] mt-0.5 leading-snug">
                        {opt.desc}
                      </span>
                    </label>
                  );
                })}
              </div>
            </fieldset>

            <div className="pt-3 border-t border-white/[0.06] space-y-2">
              <div className="flex items-center justify-between gap-2">
                <label
                  htmlFor={maxStepsId}
                  className="flex items-center gap-1.5 text-xs font-medium text-[#d8d6ce]"
                >
                  <Sliders className="w-3.5 h-3.5 text-[#d97757]" />
                  <span>حداکثر مراحل خودکار در هر نوبت</span>
                </label>
                <span dir="ltr" className="text-xs font-mono px-2 py-0.5 rounded bg-[#262624] text-[#eceae4]">
                  {maxSteps} steps
                </span>
              </div>
              <input
                id={maxStepsId}
                type="range"
                min={MIN_STEPS}
                max={MAX_STEPS}
                step={1}
                value={maxSteps}
                onChange={(e) => setMaxSteps(Number(e.target.value))}
                className="w-full accent-[#d97757] cursor-pointer"
              />
            </div>
          </div>
        </div>

        {/* Footer */}
        <div className="flex items-center justify-end gap-2 px-5 py-3.5 border-t border-white/[0.07] bg-[#1f1e1d] shrink-0">
          <button
            type="button"
            onClick={onClose}
            className="px-3.5 py-1.5 rounded-lg text-xs text-[#b8b6ae] hover:bg-white/[0.06] cursor-pointer"
          >
            انصراف
          </button>
          <button
            type="submit"
            disabled={submitting}
            className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-[#d97757] hover:bg-[#e48565] text-white disabled:opacity-50 cursor-pointer"
          >
            {submitting ? 'در حال ذخیره...' : 'ذخیره تنظیمات'}
          </button>
        </div>
      </form>
    </dialog>
  );
}
