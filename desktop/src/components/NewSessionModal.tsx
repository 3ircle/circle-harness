import { useEffect, useRef, useState } from 'react';
import { FolderOpen, FolderPlus, GitBranch, MessageSquare, X } from 'lucide-react';
import type { PermissionMode } from '../types';

interface NewSessionModalProps {
  open: boolean;
  defaultPath?: string;
  defaultMode?: PermissionMode;
  onClose: () => void;
  onCreate: (data: {
    project_path: string;
    project_name: string;
    permission_mode: PermissionMode;
    is_worktree_enabled: boolean;
  }) => Promise<void>;
}

const MODES: Array<{ value: PermissionMode; title: string; desc: string }> = [
  { value: 'manual', title: 'Manual', desc: 'تایید دستی قبل از هر تغییر یا دستور' },
  { value: 'accept_edits', title: 'Accept Edits', desc: 'ویرایش فایل خودکار؛ تایید برای bash' },
  { value: 'plan', title: 'Plan', desc: 'ابتدا طرح ارائه می‌دهد؛ تغییرات با تایید' },
  { value: 'bypass_permissions', title: 'Bypass', desc: 'اجرای خودکار همه ابزارها' },
];

export function NewSessionModal({
  open,
  defaultPath = '',
  defaultMode = 'manual',
  onClose,
  onCreate,
}: NewSessionModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [chatKind, setChatKind] = useState<'project' | 'general'>('project');
  const [projectPath, setProjectPath] = useState(defaultPath);
  const [projectName, setProjectName] = useState('');
  const [mode, setMode] = useState<PermissionMode>(defaultMode);
  const [worktreeEnabled, setWorktreeEnabled] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const el = dialogRef.current;
    if (!el) return;
    if (open && !el.open) {
      setError('');
      setChatKind('general');
      setProjectPath(defaultPath);
      setMode(defaultMode);
      const inferred = defaultPath ? defaultPath.split(/[\\/]/).filter(Boolean).pop() || '' : '';
      setProjectName(inferred);
      el.showModal();
    } else if (!open && el.open) {
      el.close();
    }
  }, [open, defaultPath, defaultMode]);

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

  const handlePickFolder = async () => {
    if (!window.circleDesktop?.pickFolder) return;
    const picked = await window.circleDesktop.pickFolder();
    if (picked) {
      setProjectPath(picked);
      const base = picked.split(/[\\/]/).filter(Boolean).pop() || '';
      if (base) setProjectName(base);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (chatKind === 'general') {
      setSubmitting(true);
      setError('');
      try {
        await onCreate({
          project_path: '',
          project_name: '',
          permission_mode: 'manual',
          is_worktree_enabled: false,
        });
        onClose();
      } catch (err) {
        setError(err instanceof Error ? err.message : 'خطا در ایجاد چت آزاد');
      } finally {
        setSubmitting(false);
      }
      return;
    }

    const trimmedPath = projectPath.trim();
    if (!trimmedPath) {
      setError('لطفاً مسیر پوشه پروژه را انتخاب یا وارد کنید.');
      return;
    }
    const inferredName =
      projectName.trim() || trimmedPath.split(/[\\/]/).filter(Boolean).pop() || 'project';

    setSubmitting(true);
    setError('');
    try {
      await onCreate({
        project_path: trimmedPath,
        project_name: inferredName,
        permission_mode: mode,
        is_worktree_enabled: worktreeEnabled,
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'خطا در ایجاد سشن');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="new-session-dialog-title"
      {...({ closedby: 'any' } as Record<string, string>)}
      onClose={onClose}
      className="w-full max-w-lg rounded-2xl border border-white/10 bg-[#262624] text-[#eceae4] p-0 shadow-2xl"
    >
      <form onSubmit={handleSubmit} dir="rtl">
        <div className="flex items-center justify-between px-5 py-4 border-b border-white/[0.07]">
          <h1 id="new-session-dialog-title" className="text-sm font-semibold">شروع گفتگوی جدید</h1>
          <button
            type="button"
            aria-label="بستن"
            onClick={onClose}
            className="p-1 rounded-lg text-[#8f8d85] hover:bg-white/[0.07] hover:text-[#eceae4] cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 space-y-4">
          {/* Mode Switch: Project-Free General Chat vs Add/Attach Project */}
          <div className="grid grid-cols-2 gap-2.5">
            <button
              type="button"
              autoFocus
              onClick={() => {
                setChatKind('general');
                setError('');
              }}
              className={`flex items-start gap-2.5 p-3 rounded-xl border text-right transition-colors cursor-pointer ${
                chatKind === 'general'
                  ? 'border-[#d97757] bg-[#d97757]/12 text-[#faf9f5]'
                  : 'border-white/[0.08] bg-[#1f1e1d] text-[#b8b6ae] hover:border-white/20 hover:text-[#eceae4]'
              }`}
            >
              <span className="w-7 h-7 rounded-full bg-white/[0.07] text-[#d97757] flex items-center justify-center shrink-0 mt-0.5">
                <MessageSquare className="w-3.5 h-3.5" />
              </span>
              <span className="min-w-0">
                <span className="block text-xs font-semibold">چت آزاد (بدون پروژه)</span>
                <span className="block text-[11px] text-[#8f8d85] mt-0.5 leading-snug">
                  گفتگوی عادی بدون اتصال پوشه
                </span>
              </span>
            </button>

            <button
              type="button"
              onClick={() => {
                setChatKind('project');
                setError('');
              }}
              className={`flex items-start gap-2.5 p-3 rounded-xl border text-right transition-colors cursor-pointer ${
                chatKind === 'project'
                  ? 'border-[#d97757] bg-[#d97757]/12 text-[#faf9f5]'
                  : 'border-white/[0.08] bg-[#1f1e1d] text-[#b8b6ae] hover:border-white/20 hover:text-[#eceae4]'
              }`}
            >
              <span className="w-7 h-7 rounded-full bg-white/[0.07] text-[#d97757] flex items-center justify-center shrink-0 mt-0.5">
                <FolderPlus className="w-3.5 h-3.5" />
              </span>
              <span className="min-w-0">
                <span className="block text-xs font-semibold">افزودن پروژه جدید</span>
                <span className="block text-[11px] text-[#8f8d85] mt-0.5 leading-snug">
                  اتصال پوشه و ابزارهای کدنویسی
                </span>
              </span>
            </button>
          </div>

          {error && (
            <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
              {error}
            </div>
          )}

          {chatKind === 'general' ? (
            <div className="rounded-xl border border-white/[0.08] bg-[#1f1e1d] p-4 text-xs text-[#b8b6ae] leading-relaxed">
              در حالت <strong>چت آزاد</strong> هیچ پوشه‌ای متصل نمی‌شود و فایل سیستم‌پرامپت کدنویسی ارسال نمی‌گردد — دقیقاً مثل چت معمولی با هوش مصنوعی.
            </div>
          ) : (
            <>
              <div className="space-y-1.5">
                <label className="block text-xs font-medium text-[#b8b6ae]">مسیر پوشه پروژه</label>
                <div className="flex gap-2">
                  <input
                    type="text"
                    dir="ltr"
                    value={projectPath}
                    onChange={(e) => setProjectPath(e.target.value)}
                    placeholder="C:\Users\...\my-project"
                    className="flex-1 px-3 py-2 rounded-xl bg-[#1f1e1d] border border-white/10 text-xs font-mono text-[#eceae4] focus:outline-none focus:border-[#d97757]"
                  />
                  {window.circleDesktop?.pickFolder && (
                    <button
                      type="button"
                      onClick={handlePickFolder}
                      className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-[#30302e] hover:bg-[#3a3a37] border border-white/10 text-xs font-medium text-[#eceae4] cursor-pointer shrink-0"
                    >
                      <FolderOpen className="w-4 h-4 text-[#d97757]" />
                      انتخاب پوشه
                    </button>
                  )}
                </div>
              </div>

              <div className="space-y-1.5">
                <label className="block text-xs font-medium text-[#b8b6ae]">نام پروژه (اختیاری)</label>
                <input
                  type="text"
                  value={projectName}
                  onChange={(e) => setProjectName(e.target.value)}
                  placeholder="مثال: circle-harness"
                  className="w-full px-3 py-2 rounded-xl bg-[#1f1e1d] border border-white/10 text-xs text-[#eceae4] focus:outline-none focus:border-[#d97757]"
                />
              </div>

              <div className="space-y-1.5">
                <label className="block text-xs font-medium text-[#b8b6ae]">سطح دسترسی ابزارها</label>
                <div className="grid grid-cols-2 gap-2">
                  {MODES.map((m) => (
                    <button
                      key={m.value}
                      type="button"
                      onClick={() => setMode(m.value)}
                      className={`text-right p-2.5 rounded-xl border transition-colors cursor-pointer ${
                        mode === m.value
                          ? 'border-[#d97757] bg-[#d97757]/12'
                          : 'border-white/[0.08] bg-[#1f1e1d] hover:border-white/20'
                      }`}
                    >
                      <div className="text-xs font-semibold text-[#eceae4]">{m.title}</div>
                      <div className="text-[11px] text-[#8f8d85] mt-0.5 leading-snug">{m.desc}</div>
                    </button>
                  ))}
                </div>
              </div>

              <label className="flex items-start gap-3 p-3 rounded-xl border border-white/[0.08] bg-[#1f1e1d] cursor-pointer">
                <input
                  type="checkbox"
                  checked={worktreeEnabled}
                  onChange={(e) => setWorktreeEnabled(e.target.checked)}
                  className="mt-0.5 accent-[#d97757] w-4 h-4 rounded"
                />
                <div className="space-y-0.5">
                  <div className="flex items-center gap-1.5 text-xs font-medium text-[#eceae4]">
                    <GitBranch className="w-3.5 h-3.5 text-emerald-400" />
                    ایجاد محیط ایزوله Git Worktree
                  </div>
                  <p className="text-[11px] text-[#8f8d85] leading-relaxed">
                    تغییرات روی شاخه موقت اجرا می‌شوند تا پیش از تایید و Merge پروژه اصلی دست‌نخورده بماند.
                  </p>
                </div>
              </label>
            </>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 px-5 py-3.5 border-t border-white/[0.07] bg-[#1f1e1d]">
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
            {submitting ? 'در حال ساخت...' : 'شروع گفتگو'}
          </button>
        </div>
      </form>
    </dialog>
  );
}
