import { useEffect, useId, useRef, useState } from 'react';
import {
  Check,
  Clock,
  ExternalLink,
  Globe,
  Info,
  Palette,
  RotateCcw,
  Settings,
  Shield,
  Shuffle,
  Sliders,
  X,
} from 'lucide-react';
import { THEME_LIST, THEME_META } from '../themes';
import type { AppSettings, BrowserStatus, PermissionMode, ProviderId, ThemeId } from '../types';
import { PROVIDER_META, ProviderAvatar } from './ProviderAvatar';

type SettingsSectionId = 'appearance' | 'provider' | 'pacing' | 'agent' | 'status';

interface SettingsModalProps {
  open: boolean;
  settings: AppSettings;
  browserStatus: BrowserStatus | null;
  browserBusy: boolean;
  onClose: () => void;
  onPreviewTheme: (theme: ThemeId) => void;
  onSave: (next: AppSettings) => Promise<void>;
  onOpenVisibleBrowser: (provider: ProviderId) => void;
}

const SECTIONS: Array<{
  id: SettingsSectionId;
  title: string;
  subtitle: string;
  icon: typeof Palette;
}> = [
  { id: 'appearance', title: 'ظاهر و تم', subtitle: 'رنگ‌بندی و حس بصری', icon: Palette },
  { id: 'provider', title: 'سرویس هوش مصنوعی', subtitle: 'پرووایدر و حساب کاربری', icon: Globe },
  { id: 'pacing', title: 'تاخیر و ارسال پیام', subtitle: 'کنترل سرعت و Jitter', icon: Clock },
  { id: 'agent', title: 'رفتار ایجنت', subtitle: 'دسترسی و مراحل خودکار', icon: Shield },
  { id: 'status', title: 'وضعیت سیستم', subtitle: 'مرورگر و خلاصه تنظیمات', icon: Info },
];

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

const STEP_PRESETS = [6, 12, 20, 30];

const PERMISSION_OPTIONS: Array<{ value: PermissionMode; title: string; desc: string }> = [
  { value: 'manual', title: 'Manual', desc: 'پاپ‌آپ تایید قبل از تغییر فایل یا دستور' },
  { value: 'accept_edits', title: 'Accept Edits', desc: 'ویرایش خودکار؛ تایید فقط برای bash' },
  { value: 'plan', title: 'Plan', desc: 'طراحی و بررسی؛ تغییرات با تایید شما' },
  { value: 'bypass_permissions', title: 'Bypass', desc: 'اجرای خودکار همه ابزارها' },
];

const PROVIDERS: ProviderId[] = ['qwen', 'zai', 'chatgpt', 'deepseek'];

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
  onPreviewTheme,
  onSave,
  onOpenVisibleBrowser,
}: SettingsModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const delayInputRef = useRef<HTMLInputElement>(null);
  const tabButtonRefs = useRef<Record<SettingsSectionId, HTMLButtonElement | null>>({
    appearance: null,
    provider: null,
    pacing: null,
    agent: null,
    status: null,
  });
  const savedOnCloseRef = useRef(false);

  const titleId = useId();
  const baseId = useId();
  const delayInputId = useId();
  const delayHelpId = useId();
  const delayErrorId = useId();
  const maxStepsId = useId();
  const providerGroupName = useId();
  const themeGroupName = useId();
  const permGroupName = useId();

  const [activeSection, setActiveSection] = useState<SettingsSectionId>('appearance');
  const [provider, setProvider] = useState<ProviderId>(settings.active_provider || 'deepseek');
  const [theme, setTheme] = useState<ThemeId>(settings.theme || 'claude');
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
      savedOnCloseRef.current = false;
      setProvider(settings.active_provider || 'deepseek');
      setTheme(settings.theme || 'claude');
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
    settings.theme,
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

  const handleClose = () => {
    if (!savedOnCloseRef.current && theme !== settings.theme) {
      onPreviewTheme(settings.theme || 'claude');
    }
    onClose();
  };

  const handleThemePick = (nextTheme: ThemeId) => {
    setTheme(nextTheme);
    onPreviewTheme(nextTheme);
  };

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

  const handleRevertDraft = () => {
    const origTheme = settings.theme || 'claude';
    setProvider(settings.active_provider || 'deepseek');
    setTheme(origTheme);
    onPreviewTheme(origTheme);
    setDelayRaw(String(settings.message_delay_seconds ?? 0));
    setJitter(settings.random_jitter_seconds ?? 0);
    setDefaultMode(settings.default_permission_mode || 'manual');
    setMaxSteps(settings.max_steps ?? 12);
    setFieldError('');
    setSubmitError('');
  };

  const handleTabKeyDown = (e: React.KeyboardEvent, idx: number) => {
    let nextIdx: number | null = null;
    if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') {
      nextIdx = (idx + 1) % SECTIONS.length;
    } else if (e.key === 'ArrowUp' || e.key === 'ArrowRight') {
      nextIdx = (idx - 1 + SECTIONS.length) % SECTIONS.length;
    } else if (e.key === 'Home') {
      nextIdx = 0;
    } else if (e.key === 'End') {
      nextIdx = SECTIONS.length - 1;
    }
    if (nextIdx !== null) {
      e.preventDefault();
      const target = SECTIONS[nextIdx].id;
      setActiveSection(target);
      tabButtonRefs.current[target]?.focus();
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const res = validateDelayInput(delayRaw);
    if (!res.valid) {
      setFieldError(res.error);
      setActiveSection('pacing');
      requestAnimationFrame(() => delayInputRef.current?.focus());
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
        theme,
      });
      savedOnCloseRef.current = true;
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
  const activeMeta = SECTIONS.find((s) => s.id === activeSection) || SECTIONS[0];
  const ActiveIcon = activeMeta.icon;

  const isDirty =
    provider !== (settings.active_provider || 'deepseek') ||
    theme !== (settings.theme || 'claude') ||
    jitter !== (settings.random_jitter_seconds ?? 0) ||
    defaultMode !== (settings.default_permission_mode || 'manual') ||
    Math.round(maxSteps) !== (settings.max_steps ?? 12) ||
    !parsedCurrent.valid ||
    parsedCurrent.value !== Number(settings.message_delay_seconds ?? 0);

  const sectionHasChanges: Record<SettingsSectionId, boolean> = {
    appearance: theme !== (settings.theme || 'claude'),
    provider: provider !== (settings.active_provider || 'deepseek'),
    pacing:
      jitter !== (settings.random_jitter_seconds ?? 0) ||
      !parsedCurrent.valid ||
      parsedCurrent.value !== Number(settings.message_delay_seconds ?? 0),
    agent:
      defaultMode !== (settings.default_permission_mode || 'manual') ||
      Math.round(maxSteps) !== (settings.max_steps ?? 12),
    status: false,
  };

  const minTotalDelay = parsedCurrent.valid ? parsedCurrent.value : 0;
  const maxTotalDelay = parsedCurrent.valid ? parsedCurrent.value + jitter : 0;
  const currentPermMeta =
    PERMISSION_OPTIONS.find((opt) => opt.value === defaultMode) || PERMISSION_OPTIONS[0];
  const currentThemeMeta = THEME_META[theme] || THEME_META.claude;

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      {...({ closedby: 'any' } as Record<string, string>)}
      onClose={handleClose}
      className="w-[calc(100vw-2rem)] max-w-4xl rounded-2xl border border-tint/10 bg-canvas text-fg p-0 shadow-2xl shadow-black/60"
    >
      <form
        onSubmit={handleSubmit}
        dir="rtl"
        noValidate
        className="flex flex-col h-[min(640px,88vh)]"
      >
        {/* Top Header */}
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-tint/[0.08] bg-sidebar/70 shrink-0">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-8 h-8 rounded-xl bg-accent/15 border border-accent/25 flex items-center justify-center shrink-0">
              <Settings className="w-4 h-4 text-accent" />
            </div>
            <div className="min-w-0">
              <h1 id={titleId} className="text-sm font-semibold text-fg-strong truncate">
                تنظیمات برنامه
              </h1>
              <p className="text-[11px] text-fg-muted mt-0.5 truncate">
                شخصی‌سازی ظاهر، سرویس هوش مصنوعی، سرعت ارسال و رفتار ایجنت
              </p>
            </div>
          </div>

          <button
            type="button"
            aria-label="بستن"
            onClick={handleClose}
            className="p-1.5 rounded-lg text-fg-muted hover:bg-tint/[0.07] hover:text-fg transition-colors cursor-pointer shrink-0"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Main Body: Side Nav + Active Section */}
        <div className="flex-1 min-h-0 flex flex-col sm:flex-row">
          {/* Navigation Rail */}
          <nav
            role="tablist"
            aria-label="بخش‌های تنظیمات"
            aria-orientation="vertical"
            className="shrink-0 sm:w-56 border-b sm:border-b-0 sm:border-l border-tint/[0.08] bg-sidebar/55 p-2.5 flex sm:flex-col gap-1 overflow-x-auto sm:overflow-y-auto"
          >
            {SECTIONS.map((sec, idx) => {
              const Icon = sec.icon;
              const isActive = activeSection === sec.id;
              const changed = sectionHasChanges[sec.id];
              const hasError = sec.id === 'pacing' && Boolean(fieldError);
              const tabId = `${baseId}-tab-${sec.id}`;
              const panelId = `${baseId}-panel-${sec.id}`;
              return (
                <button
                  key={sec.id}
                  ref={(el) => {
                    tabButtonRefs.current[sec.id] = el;
                  }}
                  id={tabId}
                  type="button"
                  role="tab"
                  aria-selected={isActive}
                  aria-controls={panelId}
                  tabIndex={isActive ? 0 : -1}
                  onClick={() => setActiveSection(sec.id)}
                  onKeyDown={(e) => handleTabKeyDown(e, idx)}
                  className={`relative flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-right transition-all cursor-pointer shrink-0 sm:w-full border ${
                    isActive
                      ? 'bg-surface border-tint/[0.12] text-fg-strong shadow-xs'
                      : 'border-transparent text-fg-secondary hover:bg-tint/[0.05] hover:text-fg'
                  }`}
                >
                  {isActive && (
                    <span
                      aria-hidden="true"
                      className="hidden sm:block absolute right-0 top-2.5 bottom-2.5 w-0.5 rounded-full bg-accent"
                    />
                  )}
                  <span
                    className={`w-7 h-7 rounded-lg flex items-center justify-center shrink-0 transition-colors ${
                      isActive
                        ? 'bg-accent/15 text-accent'
                        : 'bg-tint/[0.05] text-fg-muted'
                    }`}
                  >
                    <Icon className="w-3.5 h-3.5" />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="flex items-center justify-between gap-1.5">
                      <span className="text-xs font-medium truncate">{sec.title}</span>
                      {hasError ? (
                        <span
                          title="دارای خطای اعتبارسنجی"
                          className="w-1.5 h-1.5 rounded-full bg-rose-400 shrink-0"
                        />
                      ) : changed ? (
                        <span
                          title="تغییر ذخیره‌نشده"
                          className="w-1.5 h-1.5 rounded-full bg-accent shrink-0"
                        />
                      ) : null}
                    </span>
                    <span className="hidden sm:block text-[10.5px] text-fg-muted truncate mt-0.5">
                      {sec.subtitle}
                    </span>
                  </span>
                </button>
              );
            })}

            {/* Mini active provider card at bottom of sidebar */}
            <div className="hidden sm:flex mt-auto pt-3 border-t border-tint/[0.07]">
              <div className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-xl bg-canvas/70 border border-tint/[0.07]">
                <ProviderAvatar provider={provider} size="sm" />
                <div className="min-w-0 flex-1">
                  <div className="text-[11px] font-medium text-fg-strong truncate">
                    {PROVIDER_META[provider].name}
                  </div>
                  <div className="flex items-center gap-1 text-[10px] text-fg-muted">
                    <span
                      className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                        isBrowserForSelected
                          ? browserStatus?.logged_in
                            ? 'bg-emerald-400'
                            : 'bg-amber-400'
                          : 'bg-fg-muted/50'
                      }`}
                    />
                    <span className="truncate">
                      {isBrowserForSelected
                        ? browserStatus?.logged_in
                          ? 'مرورگر متصل و لاگین'
                          : 'نیاز به لاگین'
                        : 'مرورگر غیرفعال'}
                    </span>
                  </div>
                </div>
              </div>
            </div>
          </nav>

          {/* Active Panel Content */}
          <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
            {/* Section Header */}
            <div className="px-6 pt-5 pb-3 border-b border-tint/[0.06] shrink-0 flex items-center justify-between gap-3">
              <div className="flex items-center gap-2 min-w-0">
                <ActiveIcon className="w-4 h-4 text-accent shrink-0" />
                <div className="min-w-0">
                  <h2 className="text-sm font-semibold text-fg-strong">{activeMeta.title}</h2>
                  <p className="text-[11px] text-fg-muted mt-0.5">{activeMeta.subtitle}</p>
                </div>
              </div>
              {activeSection === 'appearance' && (
                <span className="text-[11px] text-fg-muted px-2.5 py-1 rounded-lg bg-sidebar border border-tint/[0.07] shrink-0">
                  پیش‌نمایش زنده با کلیک
                </span>
              )}
              {activeSection === 'provider' && (
                <button
                  type="button"
                  disabled={browserBusy}
                  onClick={() => onOpenVisibleBrowser(provider)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-sidebar hover:bg-tint/[0.07] border border-tint/[0.1] text-[11px] text-fg hover:text-fg-strong transition-colors cursor-pointer disabled:opacity-50 shrink-0"
                >
                  <ExternalLink className="w-3.5 h-3.5 text-accent" />
                  <span>
                    {isBrowserForSelected
                      ? 'پنجره مرورگر باز است'
                      : `باز کردن مرورگر ${PROVIDER_META[provider].name}`}
                  </span>
                </button>
              )}
            </div>

            {/* Scrollable Panel Body */}
            <div
              role="tabpanel"
              id={`${baseId}-panel-${activeSection}`}
              aria-labelledby={`${baseId}-tab-${activeSection}`}
              className="flex-1 overflow-y-auto p-6 space-y-5"
            >
              {submitError && (
                <div
                  role="alert"
                  className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-400"
                >
                  {submitError}
                </div>
              )}

              {/* ==================== 1. APPEARANCE ==================== */}
              {activeSection === 'appearance' && (
                <fieldset className="space-y-4 border-0 p-0 m-0">
                  <legend className="sr-only">تم و ظاهر برنامه</legend>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    {THEME_LIST.map((item) => {
                      const selected = theme === item.id;
                      const p = item.preview;
                      return (
                        <label
                          key={item.id}
                          className={`group flex flex-col gap-3 p-3 rounded-xl border cursor-pointer transition-all ${
                            selected
                              ? 'border-accent bg-accent/10 text-fg-strong shadow-xs'
                              : 'border-tint/[0.09] bg-sidebar text-fg-secondary hover:border-tint/25 hover:text-fg'
                          }`}
                        >
                          <input
                            type="radio"
                            name={themeGroupName}
                            value={item.id}
                            checked={selected}
                            onChange={() => handleThemePick(item.id)}
                            className="sr-only"
                          />

                          {/* Mini UI Preview Swatch */}
                          <div
                            dir="ltr"
                            aria-hidden="true"
                            style={{
                              backgroundColor: p.canvas,
                              borderColor:
                                item.colorScheme === 'light'
                                  ? 'rgba(0,0,0,0.12)'
                                  : 'rgba(255,255,255,0.12)',
                            }}
                            className="h-20 w-full rounded-lg border overflow-hidden flex shadow-inner"
                          >
                            {/* Mini Sidebar */}
                            <div
                              style={{
                                backgroundColor: p.sidebar,
                                borderColor:
                                  item.colorScheme === 'light'
                                    ? 'rgba(0,0,0,0.08)'
                                    : 'rgba(255,255,255,0.08)',
                              }}
                              className="w-[30%] h-full border-r p-1.5 flex flex-col justify-between"
                            >
                              <div className="space-y-1.5">
                                <div
                                  style={{ backgroundColor: p.surface }}
                                  className="h-2.5 w-full rounded-sm"
                                />
                                <div
                                  style={{ backgroundColor: p.text, opacity: 0.2 }}
                                  className="h-1.5 w-4/5 rounded-full"
                                />
                                <div
                                  style={{ backgroundColor: p.text, opacity: 0.14 }}
                                  className="h-1.5 w-3/5 rounded-full"
                                />
                              </div>
                              <div
                                style={{ backgroundColor: p.text, opacity: 0.25 }}
                                className="h-1.5 w-2/3 rounded-full"
                              />
                            </div>

                            {/* Mini Main Area */}
                            <div className="flex-1 flex flex-col">
                              <div
                                style={{
                                  backgroundColor: p.topbar,
                                  borderColor:
                                    item.colorScheme === 'light'
                                      ? 'rgba(0,0,0,0.08)'
                                      : 'rgba(255,255,255,0.08)',
                                }}
                                className="h-4 border-b px-2 flex items-center justify-between"
                              >
                                <span
                                  style={{ backgroundColor: p.text, opacity: 0.35 }}
                                  className="h-1 w-9 rounded-full"
                                />
                                <span
                                  style={{ backgroundColor: p.text, opacity: 0.2 }}
                                  className="h-1 w-3.5 rounded-full"
                                />
                              </div>

                              <div className="flex-1 p-2 flex flex-col justify-between">
                                <div className="flex justify-end">
                                  <div
                                    style={{
                                      backgroundColor: p.surface,
                                      borderColor:
                                        item.colorScheme === 'light'
                                          ? 'rgba(0,0,0,0.08)'
                                          : 'rgba(255,255,255,0.1)',
                                    }}
                                    className="h-4 w-16 rounded-md border px-1.5 flex items-center"
                                  >
                                    <span
                                      style={{ backgroundColor: p.text, opacity: 0.65 }}
                                      className="h-1 w-full rounded-full"
                                    />
                                  </div>
                                </div>

                                <div
                                  style={{
                                    backgroundColor: p.surface,
                                    borderColor:
                                      item.colorScheme === 'light'
                                        ? 'rgba(0,0,0,0.1)'
                                        : 'rgba(255,255,255,0.12)',
                                  }}
                                  className="h-4.5 w-full rounded-md border px-1.5 flex items-center justify-between"
                                >
                                  <span
                                    style={{ backgroundColor: p.text, opacity: 0.28 }}
                                    className="h-1 w-12 rounded-full"
                                  />
                                  <span
                                    style={{ backgroundColor: p.accent }}
                                    className="w-2.5 h-2.5 rounded-full shrink-0"
                                  />
                                </div>
                              </div>
                            </div>
                          </div>

                          {/* Label & Checkmark */}
                          <div className="flex items-start justify-between gap-2 px-0.5">
                            <div className="min-w-0">
                              <div className="flex items-center gap-1.5 flex-wrap">
                                <span className="text-xs font-semibold text-fg-strong">
                                  {item.name}
                                </span>
                                <span dir="ltr" className="text-[10px] font-mono text-fg-muted">
                                  {item.englishName}
                                </span>
                              </div>
                              <p className="text-[11px] text-fg-muted leading-snug mt-0.5">
                                {item.description}
                              </p>
                            </div>
                            {selected && (
                              <span className="w-5 h-5 rounded-full bg-accent text-accent-fg flex items-center justify-center shrink-0 mt-0.5">
                                <Check className="w-3 h-3 stroke-[2.75]" />
                              </span>
                            )}
                          </div>
                        </label>
                      );
                    })}
                  </div>

                  <p className="text-[11px] text-fg-muted bg-sidebar border border-tint/[0.07] rounded-xl px-3.5 py-2.5 leading-relaxed">
                    تغییر تم بلافاصله روی محیط برنامه نمایش داده می‌شود. اگر روی «انصراف» بزنید، تم قبلی بازگردانده خواهد شد.
                  </p>
                </fieldset>
              )}

              {/* ==================== 2. AI PROVIDER ==================== */}
              {activeSection === 'provider' && (
                <div className="space-y-4">
                  <fieldset className="border-0 p-0 m-0">
                    <legend className="sr-only">انتخاب سرویس هوش مصنوعی فعال</legend>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      {PROVIDERS.map((pid) => {
                        const meta = PROVIDER_META[pid];
                        const selected = provider === pid;
                        const liveForThis = browserStatus?.running && browserStatus.provider === pid;
                        return (
                          <label
                            key={pid}
                            className={`flex items-start gap-3 p-3.5 rounded-xl border cursor-pointer transition-all ${
                              selected
                                ? 'border-accent bg-accent/12 text-fg-strong shadow-xs'
                                : 'border-tint/[0.09] bg-sidebar text-fg-secondary hover:border-tint/20 hover:text-fg'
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
                            <span className="min-w-0 flex-1 space-y-1">
                              <span className="flex items-center justify-between gap-2">
                                <span className="text-xs font-semibold text-fg-strong">
                                  {meta.name}
                                </span>
                                {liveForThis ? (
                                  <span className="inline-flex items-center gap-1 text-[10px] text-emerald-400">
                                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
                                    فعال
                                  </span>
                                ) : selected ? (
                                  <span className="w-4 h-4 rounded-full bg-accent text-accent-fg flex items-center justify-center shrink-0">
                                    <Check className="w-2.5 h-2.5 stroke-[3]" />
                                  </span>
                                ) : null}
                              </span>
                              <span
                                dir="ltr"
                                className="block text-[10.5px] font-mono text-fg-muted text-right"
                              >
                                {meta.host}
                              </span>
                              <span className="block text-[11px] text-fg-muted leading-snug">
                                {meta.subtitle}
                              </span>
                            </span>
                          </label>
                        );
                      })}
                    </div>
                  </fieldset>

                  {/* Selected provider login helper */}
                  <div className="rounded-xl border border-tint/[0.08] bg-sidebar p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div className="space-y-1">
                      <div className="text-xs font-semibold text-fg-strong">
                        ورود به حساب {PROVIDER_META[provider].name}
                      </div>
                      <p className="text-[11px] text-fg-muted leading-relaxed">
                        {isBrowserForSelected
                          ? browserStatus?.logged_in
                            ? 'مرورگر این سرویس باز است و نشست کاربری شما فعال است.'
                            : 'مرورگر باز است اما هنوز لاگین انجام نشده یا نیاز به تایید انسانی دارد.'
                          : 'برای لاگین اولیه یا رفع کپچا، پنجره مرورگر این سرویس را به صورت قابل مشاهده باز کنید.'}
                      </p>
                    </div>
                    <button
                      type="button"
                      disabled={browserBusy}
                      onClick={() => onOpenVisibleBrowser(provider)}
                      className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-lg bg-canvas hover:bg-tint/[0.06] border border-tint/[0.12] text-xs text-fg-strong transition-colors cursor-pointer disabled:opacity-50 shrink-0"
                    >
                      <ExternalLink className="w-3.5 h-3.5 text-accent" />
                      <span>باز کردن مرورگر لاگین</span>
                    </button>
                  </div>
                </div>
              )}

              {/* ==================== 3. PACING & DELAY ==================== */}
              {activeSection === 'pacing' && (
                <div className="space-y-4">
                  {/* Delay Card */}
                  <div className="rounded-xl border border-tint/[0.08] bg-sidebar p-4 space-y-3.5">
                    <div className="flex items-center justify-between gap-2">
                      <label
                        htmlFor={delayInputId}
                        className="flex items-center gap-1.5 text-xs font-semibold text-fg-strong"
                      >
                        <Clock className="w-3.5 h-3.5 text-accent" />
                        <span>تاخیر پایه ارسال پیام (ثانیه)</span>
                      </label>
                      <span dir="ltr" className="text-xs font-mono text-accent-soft">
                        {parsedCurrent.valid ? `${parsedCurrent.value}s` : '--'}
                      </span>
                    </div>

                    <div className="flex items-center gap-3">
                      <input
                        type="range"
                        aria-label="اسلایدر تاخیر ارسال پیام"
                        min={0}
                        max={60}
                        step={1}
                        value={sliderDelayValue}
                        onChange={(e) => handleDelayChange(e.target.value)}
                        className="flex-1 accent-accent cursor-pointer"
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
                          enterKeyHint="done"
                          value={delayRaw}
                          aria-invalid={fieldError ? 'true' : undefined}
                          aria-describedby={describedBy}
                          onChange={(e) => handleDelayChange(e.target.value)}
                          onBlur={handleDelayBlur}
                          className={`w-20 px-2.5 py-1.5 rounded-lg bg-canvas border text-xs font-mono text-center text-fg focus:outline-none transition-colors ${
                            fieldError
                              ? 'border-rose-400/70 focus:border-rose-400'
                              : 'border-tint/12 focus:border-accent'
                          }`}
                        />
                        <button
                          type="button"
                          title="بازنشانی به ۰"
                          onClick={() => handlePresetClick(0)}
                          className="p-1.5 rounded-lg bg-canvas border border-tint/[0.09] text-fg-muted hover:text-fg hover:border-tint/20 transition-colors cursor-pointer"
                        >
                          <RotateCcw className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>

                    {fieldError && (
                      <p
                        id={delayErrorId}
                        role="alert"
                        className="text-[11.5px] text-rose-400 leading-relaxed"
                      >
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
                            className={`px-3 py-1.5 rounded-lg text-[11px] border transition-colors cursor-pointer ${
                              isSelected
                                ? 'border-accent bg-accent/15 text-fg-strong font-medium'
                                : 'border-tint/[0.09] bg-canvas text-fg-secondary hover:border-tint/20 hover:text-fg'
                            }`}
                          >
                            {preset.label}
                          </button>
                        );
                      })}
                    </div>

                    <p id={delayHelpId} className="text-[11px] text-fg-muted leading-relaxed">
                      این مکث پیش از ارسال هر پیام (از جمله مراحل خودکار ابزارهای ایجنت) اعمال می‌شود. پیشنهاد برای جلوگیری از محدودیت اکانت: ۵ تا ۱۵ ثانیه.
                    </p>
                  </div>

                  {/* Random Jitter Card */}
                  <div className="rounded-xl border border-tint/[0.08] bg-sidebar p-4 space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="flex items-center gap-1.5 text-xs font-semibold text-fg-strong">
                        <Shuffle className="w-3.5 h-3.5 text-accent" />
                        <span>تاخیر تصادفی انسانی (Jitter)</span>
                      </span>
                      <span className="text-[11px] text-fg-muted">
                        برای غیررباتیک شدن فاصله پیام‌ها
                      </span>
                    </div>
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                      {JITTER_PRESETS.map((jp) => (
                        <button
                          key={jp.value}
                          type="button"
                          onClick={() => setJitter(jp.value)}
                          className={`px-2.5 py-2 rounded-lg text-[11px] border transition-colors cursor-pointer ${
                            jitter === jp.value
                              ? 'border-accent bg-accent/15 text-fg-strong font-medium'
                              : 'border-tint/[0.09] bg-canvas text-fg-secondary hover:border-tint/20 hover:text-fg'
                          }`}
                        >
                          {jp.label}
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* Effective Timing Summary */}
                  <div className="rounded-xl border border-accent/20 bg-accent/[0.06] px-4 py-3 flex items-center justify-between gap-3">
                    <span className="text-xs text-fg-secondary">
                      بازه واقعی مکث قبل از هر پیام
                    </span>
                    <span dir="ltr" className="text-xs font-mono font-semibold text-fg-strong">
                      {!parsedCurrent.valid
                        ? '--'
                        : jitter > 0
                          ? `${minTotalDelay}s – ${maxTotalDelay}s`
                          : minTotalDelay === 0
                            ? '0s (فوری)'
                            : `${minTotalDelay}s`}
                    </span>
                  </div>
                </div>
              )}

              {/* ==================== 4. AGENT DEFAULTS ==================== */}
              {activeSection === 'agent' && (
                <div className="space-y-4">
                  {/* Default Permission Mode */}
                  <div className="rounded-xl border border-tint/[0.08] bg-sidebar p-4 space-y-3">
                    <fieldset className="space-y-2.5 border-0 p-0 m-0">
                      <legend className="flex items-center gap-1.5 text-xs font-semibold text-fg-strong mb-2">
                        <Shield className="w-3.5 h-3.5 text-accent" />
                        <span>سطح دسترسی پیش‌فرض پروژه‌های جدید</span>
                      </legend>
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                        {PERMISSION_OPTIONS.map((opt) => {
                          const selected = defaultMode === opt.value;
                          return (
                            <label
                              key={opt.value}
                              className={`flex items-start justify-between gap-2 p-3 rounded-xl border cursor-pointer transition-colors ${
                                selected
                                  ? 'border-accent bg-accent/12 text-fg-strong'
                                  : 'border-tint/[0.09] bg-canvas text-fg-secondary hover:border-tint/20'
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
                              <div>
                                <span className="block text-xs font-semibold text-fg-strong">
                                  {opt.title}
                                </span>
                                <span className="block text-[11px] text-fg-muted mt-0.5 leading-snug">
                                  {opt.desc}
                                </span>
                              </div>
                              {selected && (
                                <span className="w-4.5 h-4.5 rounded-full bg-accent text-accent-fg flex items-center justify-center shrink-0 mt-0.5">
                                  <Check className="w-3 h-3 stroke-[2.75]" />
                                </span>
                              )}
                            </label>
                          );
                        })}
                      </div>
                    </fieldset>
                  </div>

                  {/* Max Steps */}
                  <div className="rounded-xl border border-tint/[0.08] bg-sidebar p-4 space-y-3.5">
                    <div className="flex items-center justify-between gap-2">
                      <label
                        htmlFor={maxStepsId}
                        className="flex items-center gap-1.5 text-xs font-semibold text-fg-strong"
                      >
                        <Sliders className="w-3.5 h-3.5 text-accent" />
                        <span>حداکثر مراحل خودکار در هر نوبت</span>
                      </label>
                      <span
                        dir="ltr"
                        className="text-xs font-mono px-2.5 py-0.5 rounded-md bg-canvas border border-tint/[0.08] text-fg-strong"
                      >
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
                      className="w-full accent-accent cursor-pointer"
                    />

                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex gap-1.5">
                        {STEP_PRESETS.map((stepVal) => (
                          <button
                            key={stepVal}
                            type="button"
                            onClick={() => setMaxSteps(stepVal)}
                            className={`px-2.5 py-1 rounded-lg text-[11px] border font-mono transition-colors cursor-pointer ${
                              maxSteps === stepVal
                                ? 'border-accent bg-accent/15 text-fg-strong font-medium'
                                : 'border-tint/[0.09] bg-canvas text-fg-secondary hover:border-tint/20 hover:text-fg'
                            }`}
                          >
                            {stepVal}
                          </button>
                        ))}
                      </div>
                      <span className="text-[11px] text-fg-muted">
                        محدوده مجاز: {MIN_STEPS} تا {MAX_STEPS} مرحله
                      </span>
                    </div>

                    <p className="text-[11px] text-fg-muted leading-relaxed">
                      مشخص می‌کند ایجنت در یک پاسخ، حداکثر چند بار به‌صورت پیاپی ابزار اجرا کند پیش از آن‌که متوقف شود.
                    </p>
                  </div>
                </div>
              )}

              {/* ==================== 5. SYSTEM STATUS & SUMMARY ==================== */}
              {activeSection === 'status' && (
                <div className="space-y-4">
                  {/* Live Browser Status */}
                  <div className="rounded-xl border border-tint/[0.08] bg-sidebar p-4 space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="text-xs font-semibold text-fg-strong">وضعیت مرورگر ایجنت</h3>
                      <span
                        className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] border ${
                          browserStatus?.running
                            ? browserStatus.logged_in
                              ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-400'
                              : 'border-amber-500/30 bg-amber-500/10 text-amber-400'
                            : 'border-tint/10 bg-canvas text-fg-muted'
                        }`}
                      >
                        <span
                          className={`w-1.5 h-1.5 rounded-full ${
                            browserStatus?.running
                              ? browserStatus.logged_in
                                ? 'bg-emerald-400'
                                : 'bg-amber-400'
                              : 'bg-fg-muted/50'
                          }`}
                        />
                        {browserStatus?.running
                          ? browserStatus.logged_in
                            ? 'فعال و لاگین'
                            : 'فعال (نیاز به لاگین)'
                          : 'خاموش'}
                      </span>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-[11.5px]">
                      <div className="rounded-lg bg-canvas border border-tint/[0.07] p-2.5">
                        <div className="text-[10.5px] text-fg-muted">پرووایدر مرورگر</div>
                        <div dir="ltr" className="font-mono text-fg-strong mt-0.5 text-right">
                          {browserStatus?.provider || '—'}
                        </div>
                      </div>
                      <div className="rounded-lg bg-canvas border border-tint/[0.07] p-2.5">
                        <div className="text-[10.5px] text-fg-muted">حالت اجرا</div>
                        <div className="text-fg-strong mt-0.5">
                          {browserStatus?.running
                            ? browserStatus.headless
                              ? 'مخفی (Headless)'
                              : 'قابل مشاهده'
                            : 'متوقف'}
                        </div>
                      </div>
                      <div className="rounded-lg bg-canvas border border-tint/[0.07] p-2.5 sm:col-span-2">
                        <div className="text-[10.5px] text-fg-muted">مسیر پروفایل مرورگر</div>
                        <div
                          dir="ltr"
                          className="font-mono text-[11px] text-fg-secondary mt-0.5 truncate text-right"
                          title={browserStatus?.profile_dir || ''}
                        >
                          {browserStatus?.profile_dir || '—'}
                        </div>
                      </div>
                      {browserStatus?.current_url && (
                        <div className="rounded-lg bg-canvas border border-tint/[0.07] p-2.5 sm:col-span-2">
                          <div className="text-[10.5px] text-fg-muted">آدرس فعلی</div>
                          <div
                            dir="ltr"
                            className="font-mono text-[11px] text-fg-secondary mt-0.5 truncate text-right"
                            title={browserStatus.current_url}
                          >
                            {browserStatus.current_url}
                          </div>
                        </div>
                      )}
                    </div>

                    {browserStatus?.last_error && (
                      <div className="rounded-lg border border-rose-500/25 bg-rose-500/10 px-3 py-2 text-[11px] text-rose-400">
                        آخرین خطا: {browserStatus.last_error}
                      </div>
                    )}
                  </div>

                  {/* Current Settings Summary */}
                  <div className="rounded-xl border border-tint/[0.08] bg-sidebar p-4 space-y-3">
                    <h3 className="text-xs font-semibold text-fg-strong">خلاصه تنظیمات انتخاب‌شده</h3>
                    <div className="divide-y divide-tint/[0.06] text-xs">
                      <div className="flex items-center justify-between py-2">
                        <span className="text-fg-muted">تم</span>
                        <span className="text-fg-strong font-medium">{currentThemeMeta.name}</span>
                      </div>
                      <div className="flex items-center justify-between py-2">
                        <span className="text-fg-muted">پرووایدر فعال</span>
                        <span className="text-fg-strong font-medium">
                          {PROVIDER_META[provider].name}
                        </span>
                      </div>
                      <div className="flex items-center justify-between py-2">
                        <span className="text-fg-muted">تاخیر ارسال</span>
                        <span dir="ltr" className="font-mono text-fg-strong">
                          {!parsedCurrent.valid
                            ? 'نامعتبر'
                            : jitter > 0
                              ? `${minTotalDelay}s (+0..${jitter}s)`
                              : `${minTotalDelay}s`}
                        </span>
                      </div>
                      <div className="flex items-center justify-between py-2">
                        <span className="text-fg-muted">دسترسی پیش‌فرض</span>
                        <span className="text-fg-strong font-medium">{currentPermMeta.title}</span>
                      </div>
                      <div className="flex items-center justify-between py-2">
                        <span className="text-fg-muted">حداکثر مراحل خودکار</span>
                        <span dir="ltr" className="font-mono text-fg-strong">
                          {maxSteps} steps
                        </span>
                      </div>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between gap-3 px-5 py-3.5 border-t border-tint/[0.08] bg-sidebar shrink-0">
          <div className="flex items-center gap-2 min-w-0">
            {isDirty ? (
              <>
                <span className="inline-flex items-center gap-1.5 text-[11px] text-accent-soft">
                  <span className="w-1.5 h-1.5 rounded-full bg-accent shrink-0" />
                  <span>تغییرات ذخیره نشده</span>
                </span>
                <button
                  type="button"
                  onClick={handleRevertDraft}
                  className="text-[11px] text-fg-muted hover:text-fg underline underline-offset-2 cursor-pointer"
                >
                  بازگردانی
                </button>
              </>
            ) : (
              <span className="text-[11px] text-fg-muted">همه تنظیمات ذخیره شده‌اند</span>
            )}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={handleClose}
              className="px-3.5 py-1.5 rounded-lg text-xs text-fg-secondary hover:bg-tint/[0.06] cursor-pointer"
            >
              انصراف
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-accent hover:bg-accent-hover text-accent-fg disabled:opacity-50 cursor-pointer"
            >
              {submitting ? 'در حال ذخیره...' : 'ذخیره تنظیمات'}
            </button>
          </div>
        </div>
      </form>
    </dialog>
  );
}
