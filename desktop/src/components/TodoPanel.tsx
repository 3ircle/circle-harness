import { CheckCircle2, ChevronDown, ChevronRight, Circle, ListTodo, Loader2 } from 'lucide-react';
import type { TodoItem } from '../types';

interface TodoPanelProps {
  todos: TodoItem[];
  open: boolean;
  onToggle: () => void;
}

export function TodoPanel({ todos, open, onToggle }: TodoPanelProps) {
  if (!todos || todos.length === 0) return null;

  const completed = todos.filter((t) => t.status === 'completed').length;
  const activeTask = todos.find((t) => t.status === 'in_progress');
  const pct = Math.round((completed / todos.length) * 100);

  return (
    <div className="mx-auto w-full max-w-3xl mb-2 rounded-2xl border border-tint/[0.09] bg-sidebar overflow-hidden shadow-lg shadow-black/20">
      <button
        type="button"
        onClick={onToggle}
        className="w-full flex items-center justify-between gap-2 px-3.5 py-2 text-xs hover:bg-tint/[0.04] transition-colors cursor-pointer"
      >
        <div className="flex items-center gap-2 min-w-0">
          {open ? (
            <ChevronDown className="w-3.5 h-3.5 text-fg-muted shrink-0" />
          ) : (
            <ChevronRight className="w-3.5 h-3.5 text-fg-muted shrink-0" />
          )}
          <ListTodo className="w-3.5 h-3.5 text-accent shrink-0" />
          <span className="font-medium text-fg-strong shrink-0">تسک‌های زنده</span>
          <span className="px-1.5 py-0.5 rounded-md bg-tint/[0.06] font-mono text-[10.5px] text-fg-secondary shrink-0">
            {completed}/{todos.length}
          </span>
          {!open && activeTask && (
            <span dir="auto" className="text-fg-secondary truncate">
              — {activeTask.content}
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <div className="w-16 h-1.5 rounded-full bg-tint/[0.09] overflow-hidden">
            <div
              className="h-full bg-accent transition-all duration-300"
              style={{ width: `${pct}%` }}
            />
          </div>
          <span className="font-mono text-[10.5px] text-fg-muted">{pct}%</span>
        </div>
      </button>

      {open && (
        <div className="border-t border-tint/[0.07] px-3.5 py-2.5 space-y-1.5 max-h-44 overflow-y-auto">
          {todos.map((item) => (
            <div key={item.id} className="flex items-start gap-2 text-xs leading-relaxed">
              {item.status === 'completed' ? (
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 shrink-0 mt-0.5" />
              ) : item.status === 'in_progress' ? (
                <Loader2 className="w-3.5 h-3.5 text-accent animate-spin shrink-0 mt-0.5" />
              ) : (
                <Circle className="w-3.5 h-3.5 text-fg-muted shrink-0 mt-0.5" />
              )}
              <span
                dir="auto"
                className={
                  item.status === 'completed'
                    ? 'text-fg-muted line-through'
                    : item.status === 'in_progress'
                    ? 'text-fg-strong font-medium'
                    : 'text-fg-secondary'
                }
              >
                {item.content}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
