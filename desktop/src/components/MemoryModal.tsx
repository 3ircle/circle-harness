import { useEffect, useState } from 'react';
import { BookOpen, Brain, FileText, Plus, Save, Trash2, X } from 'lucide-react';
import { sessionsApi } from '../api/client';
import type { MemorySnapshot, SessionSummary } from '../types';

interface MemoryModalProps {
  open: boolean;
  session: SessionSummary | null;
  onClose: () => void;
  onTriggerInit?: () => void;
}

export function MemoryModal({ open, session, onClose, onTriggerInit }: MemoryModalProps) {
  const [tab, setTab] = useState<'memories' | 'instructions'>('memories');
  const [snapshot, setSnapshot] = useState<MemorySnapshot | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  // New memory form
  const [adding, setAdding] = useState(false);
  const [newKey, setNewKey] = useState('');
  const [newTitle, setNewTitle] = useState('');
  const [newType, setNewType] = useState('project');
  const [newScope, setNewScope] = useState<'project' | 'global'>('project');
  const [newContent, setNewContent] = useState('');

  // CIRCLE.md editor
  const [editingCircleMd, setEditingCircleMd] = useState(false);
  const [circleMdDraft, setCircleMdDraft] = useState('');
  const [saving, setSaving] = useState(false);

  const hasProject = Boolean(session?.project_path?.trim());

  const loadSnapshot = async () => {
    if (!session?.session_id) return;
    setLoading(true);
    setError('');
    try {
      const data = await sessionsApi.memory(session.session_id);
      setSnapshot(data);
      const projectCircle = data.instructions.find(
        (i) => i.source === 'project' && i.label.toUpperCase() === 'CIRCLE.MD'
      );
      setCircleMdDraft(projectCircle?.content || '');
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (open && session?.session_id) {
      void loadSnapshot();
      setAdding(false);
      setEditingCircleMd(false);
    }
  }, [open, session?.session_id]);

  if (!open) return null;

  const handleCreateMemory = async () => {
    if (!session?.session_id || !newKey.trim() || !newContent.trim()) return;
    setSaving(true);
    setError('');
    try {
      const res = await sessionsApi.saveMemory(session.session_id, {
        key: newKey.trim(),
        title: newTitle.trim() || newKey.trim(),
        content: newContent.trim(),
        memory_type: newType,
        scope: hasProject ? newScope : 'global',
      });
      setSnapshot(res.snapshot);
      setAdding(false);
      setNewKey('');
      setNewTitle('');
      setNewContent('');
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteMemory = async (key: string, scope: 'project' | 'global') => {
    if (!session?.session_id) return;
    try {
      const res = await sessionsApi.deleteMemory(session.session_id, key, scope);
      setSnapshot(res.snapshot);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleSaveCircleMd = async () => {
    if (!session?.session_id) return;
    setSaving(true);
    setError('');
    try {
      const res = await sessionsApi.saveCircleMd(session.session_id, circleMdDraft);
      setSnapshot(res.snapshot);
      setEditingCircleMd(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-xs p-4">
      <div className="w-full max-w-2xl rounded-2xl border border-tint/12 bg-sidebar shadow-2xl overflow-hidden flex flex-col max-h-[85vh]">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-tint/[0.08]">
          <div className="flex items-center gap-2.5">
            <Brain className="w-4.5 h-4.5 text-accent" />
            <div>
              <h2 className="text-sm font-semibold text-fg-strong">حافظه پروژه و Auto-Memory</h2>
              <p className="text-[11px] text-fg-muted">
                فایل‌های CIRCLE.md / CLAUDE.md و حافظه پایدار بین سشن‌ها
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-fg-muted hover:text-fg hover:bg-tint/[0.06] cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Tabs */}
        <div className="flex items-center justify-between px-5 pt-3 border-b border-tint/[0.07]">
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => setTab('memories')}
              className={`inline-flex items-center gap-1.5 px-3 py-2 text-xs border-b-2 transition-colors cursor-pointer ${
                tab === 'memories'
                  ? 'border-accent text-fg-strong font-medium'
                  : 'border-transparent text-fg-muted hover:text-fg'
              }`}
            >
              <Brain className="w-3.5 h-3.5" />
              Auto-Memory ({snapshot?.entries.length ?? 0})
            </button>
            <button
              type="button"
              onClick={() => setTab('instructions')}
              className={`inline-flex items-center gap-1.5 px-3 py-2 text-xs border-b-2 transition-colors cursor-pointer ${
                tab === 'instructions'
                  ? 'border-accent text-fg-strong font-medium'
                  : 'border-transparent text-fg-muted hover:text-fg'
              }`}
            >
              <BookOpen className="w-3.5 h-3.5" />
              CIRCLE.md / CLAUDE.md ({snapshot?.instructions.length ?? 0})
            </button>
          </div>

          {tab === 'memories' ? (
            <button
              type="button"
              onClick={() => setAdding((v) => !v)}
              className="mb-2 inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-accent/15 border border-accent/35 text-fg-strong hover:bg-accent/25 text-xs cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
              حافظه جدید
            </button>
          ) : hasProject ? (
            <div className="mb-2 flex items-center gap-1.5">
              {onTriggerInit && (
                <button
                  type="button"
                  onClick={() => {
                    onClose();
                    onTriggerInit();
                  }}
                  className="px-2.5 py-1 rounded-lg bg-tint/[0.06] hover:bg-tint/[0.11] text-fg-secondary text-xs cursor-pointer"
                >
                  ساخت خودکار با /init
                </button>
              )}
              <button
                type="button"
                onClick={() => setEditingCircleMd((v) => !v)}
                className="px-2.5 py-1 rounded-lg bg-accent/15 border border-accent/35 text-fg-strong hover:bg-accent/25 text-xs cursor-pointer"
              >
                {editingCircleMd ? 'انصراف' : 'ویرایش CIRCLE.md'}
              </button>
            </div>
          ) : null}
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-3">
          {error && (
            <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-400">
              {error}
            </div>
          )}

          {loading ? (
            <div className="text-center py-8 text-xs text-fg-muted">در حال بارگذاری...</div>
          ) : tab === 'memories' ? (
            <>
              {adding && (
                <div className="rounded-xl border border-accent/30 bg-canvas p-3.5 space-y-2.5">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    <input
                      dir="ltr"
                      value={newKey}
                      onChange={(e) => setNewKey(e.target.value)}
                      placeholder="key (e.g. build_commands)"
                      className="rounded-lg bg-code border border-tint/[0.09] px-3 py-1.5 text-xs font-mono text-fg focus:outline-none focus:border-accent/50"
                    />
                    <input
                      dir="auto"
                      value={newTitle}
                      onChange={(e) => setNewTitle(e.target.value)}
                      placeholder="عنوان حافظه"
                      className="rounded-lg bg-code border border-tint/[0.09] px-3 py-1.5 text-xs text-fg focus:outline-none focus:border-accent/50"
                    />
                  </div>
                  <div className="flex items-center gap-2">
                    <select
                      value={newType}
                      onChange={(e) => setNewType(e.target.value)}
                      className="rounded-lg bg-code border border-tint/[0.09] px-2.5 py-1.5 text-xs text-fg"
                    >
                      <option value="project">project</option>
                      <option value="user">user</option>
                      <option value="feedback">feedback</option>
                      <option value="reference">reference</option>
                    </select>
                    {hasProject && (
                      <select
                        value={newScope}
                        onChange={(e) => setNewScope(e.target.value as 'project' | 'global')}
                        className="rounded-lg bg-code border border-tint/[0.09] px-2.5 py-1.5 text-xs text-fg"
                      >
                        <option value="project">این پروژه</option>
                        <option value="global">گلوبال (همه پروژه‌ها)</option>
                      </select>
                    )}
                  </div>
                  <textarea
                    dir="auto"
                    rows={3}
                    value={newContent}
                    onChange={(e) => setNewContent(e.target.value)}
                    placeholder="نکته، قانون، یا ترجیحی که ایجنت باید در سشن‌های بعدی یادش بمونه..."
                    className="w-full rounded-lg bg-code border border-tint/[0.09] px-3 py-2 text-xs text-fg focus:outline-none focus:border-accent/50"
                  />
                  <div className="flex justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setAdding(false)}
                      className="px-3 py-1.5 rounded-lg text-xs text-fg-muted hover:bg-tint/[0.06] cursor-pointer"
                    >
                      انصراف
                    </button>
                    <button
                      type="button"
                      disabled={saving || !newKey.trim() || !newContent.trim()}
                      onClick={() => void handleCreateMemory()}
                      className="inline-flex items-center gap-1 px-3.5 py-1.5 rounded-lg bg-accent hover:bg-accent-hover disabled:opacity-50 text-accent-fg text-xs font-medium cursor-pointer"
                    >
                      <Save className="w-3.5 h-3.5" />
                      ذخیره
                    </button>
                  </div>
                </div>
              )}

              {!snapshot?.entries.length ? (
                <div className="text-center py-8 space-y-1.5">
                  <p className="text-xs text-fg-secondary">هنوز هیچ Auto-Memory ذخیره نشده است.</p>
                  <p className="text-[11px] text-fg-muted">
                    ایجنت می‌تونه با ابزار <code className="font-mono text-accent-soft">memory_write</code> نکات مهم رو خودکار ذخیره کنه یا خودت بالا اضافه کنی.
                  </p>
                </div>
              ) : (
                snapshot.entries.map((entry) => (
                  <div
                    key={`${entry.scope}:${entry.key}`}
                    className="rounded-xl border border-tint/[0.08] bg-canvas p-3.5 space-y-1.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="text-xs font-medium text-fg-strong truncate">{entry.title}</span>
                        <span className="px-1.5 py-0.5 rounded bg-tint/[0.06] font-mono text-[10px] text-accent-soft">
                          {entry.key}
                        </span>
                        <span className="px-1.5 py-0.5 rounded bg-tint/[0.05] text-[10px] text-fg-muted">
                          {entry.scope} / {entry.type}
                        </span>
                      </div>
                      <button
                        type="button"
                        title="حذف حافظه"
                        onClick={() => void handleDeleteMemory(entry.key, entry.scope)}
                        className="p-1 rounded-md text-fg-muted hover:text-rose-400 hover:bg-tint/[0.05] cursor-pointer"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                    <p dir="auto" className="text-xs text-fg-secondary whitespace-pre-wrap leading-relaxed">
                      {entry.content}
                    </p>
                  </div>
                ))
              )}
            </>
          ) : editingCircleMd ? (
            <div className="space-y-3">
              <p className="text-xs text-fg-secondary">
                محتوای <code className="font-mono text-accent-soft">CIRCLE.md</code> در ریشه پروژه ذخیره میشه و در ابتدای هر سشن خودکار وارد System Prompt میشه:
              </p>
              <textarea
                dir="auto"
                rows={12}
                value={circleMdDraft}
                onChange={(e) => setCircleMdDraft(e.target.value)}
                placeholder="# Project Rules & Architecture&#10;- Build command: ...&#10;- Test command: ..."
                className="w-full rounded-xl bg-code border border-tint/12 p-3 font-mono text-xs text-fg focus:outline-none focus:border-accent/50"
              />
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setEditingCircleMd(false)}
                  className="px-3 py-1.5 rounded-lg text-xs text-fg-muted hover:bg-tint/[0.06] cursor-pointer"
                >
                  انصراف
                </button>
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void handleSaveCircleMd()}
                  className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg bg-accent hover:bg-accent-hover text-accent-fg text-xs font-medium cursor-pointer"
                >
                  <Save className="w-3.5 h-3.5" />
                  ذخیره CIRCLE.md
                </button>
              </div>
            </div>
          ) : !snapshot?.instructions.length ? (
            <div className="text-center py-8 space-y-2">
              <p className="text-xs text-fg-secondary">
                هیچ فایل <code className="font-mono text-accent-soft">CIRCLE.md</code> یا{' '}
                <code className="font-mono text-accent-soft">CLAUDE.md</code> در این پروژه پیدا نشد.
              </p>
              <p className="text-[11px] text-fg-muted">
                می‌تونی دستور <code className="font-mono text-accent-soft">/init</code> رو اجرا کنی تا ایجنت خودکار پروژه رو تحلیل کنه و بسازدش.
              </p>
            </div>
          ) : (
            snapshot.instructions.map((inst) => (
              <div
                key={inst.path}
                className="rounded-xl border border-tint/[0.08] bg-canvas overflow-hidden"
              >
                <div className="flex items-center justify-between px-3.5 py-2 bg-tint/[0.03] border-b border-tint/[0.07]">
                  <div className="flex items-center gap-2 min-w-0">
                    <FileText className="w-3.5 h-3.5 text-accent shrink-0" />
                    <span dir="ltr" className="text-xs font-mono text-fg truncate">
                      {inst.label}
                    </span>
                  </div>
                  <span className="px-1.5 py-0.5 rounded bg-tint/[0.06] text-[10px] text-fg-muted">
                    {inst.source}
                  </span>
                </div>
                <pre
                  dir="auto"
                  className="p-3.5 text-xs font-mono text-fg-secondary whitespace-pre-wrap max-h-60 overflow-y-auto"
                >
                  {inst.content}
                </pre>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
