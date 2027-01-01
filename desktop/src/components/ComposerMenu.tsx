import { FileCode2, Folder, Sparkles, Terminal, Wand2 } from 'lucide-react';
import type { SlashCommandItem, WorkspaceFileEntry } from '../types';

interface ComposerMenuProps {
  mode: 'slash' | 'mention' | null;
  commands: SlashCommandItem[];
  files: WorkspaceFileEntry[];
  selectedIndex: number;
  onSelectCommand: (cmd: SlashCommandItem) => void;
  onSelectFile: (file: WorkspaceFileEntry) => void;
}

export function ComposerMenu({
  mode,
  commands,
  files,
  selectedIndex,
  onSelectCommand,
  onSelectFile,
}: ComposerMenuProps) {
  if (!mode) return null;

  if (mode === 'slash') {
    if (commands.length === 0) return null;
    return (
      <div className="mx-auto w-full max-w-3xl mb-1.5 rounded-2xl border border-tint/[0.11] bg-sidebar shadow-2xl shadow-black/40 overflow-hidden">
        <div className="flex items-center justify-between px-3.5 py-1.5 bg-tint/[0.03] border-b border-tint/[0.07] text-[11px] text-fg-muted">
          <span className="inline-flex items-center gap-1.5">
            <Terminal className="w-3 h-3 text-accent" />
            Slash Commands &amp; Skills
          </span>
          <span className="font-mono text-[10px]">↑↓ • Enter / Tab • Esc</span>
        </div>
        <div className="max-h-60 overflow-y-auto py-1">
          {commands.map((cmd, idx) => {
            const active = idx === selectedIndex;
            return (
              <button
                key={`${cmd.kind}:${cmd.name}`}
                type="button"
                onMouseDown={(e) => {
                  e.preventDefault();
                  onSelectCommand(cmd);
                }}
                className={`w-full flex items-center justify-between gap-3 px-3.5 py-2 text-left transition-colors cursor-pointer ${
                  active ? 'bg-accent/18 text-fg-strong' : 'text-fg-secondary hover:bg-tint/[0.05]'
                }`}
              >
                <div className="flex items-center gap-2 min-w-0">
                  {cmd.kind === 'skill' ? (
                    <Sparkles className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                  ) : cmd.kind === 'command' ? (
                    <Wand2 className="w-3.5 h-3.5 text-sky-400 shrink-0" />
                  ) : (
                    <Terminal className="w-3.5 h-3.5 text-accent shrink-0" />
                  )}
                  <span dir="ltr" className="font-mono text-xs font-semibold text-fg-strong shrink-0">
                    /{cmd.name}
                  </span>
                  {cmd.argument_hint && (
                    <span className="text-[11px] text-fg-muted shrink-0">{cmd.argument_hint}</span>
                  )}
                  <span dir="auto" className="text-xs text-fg-secondary truncate">
                    {cmd.description}
                  </span>
                </div>
                <span className="px-1.5 py-0.5 rounded bg-tint/[0.06] text-[10px] font-mono text-fg-muted shrink-0">
                  {cmd.kind === 'skill' ? `skill:${cmd.source}` : cmd.source}
                </span>
              </button>
            );
          })}
        </div>
      </div>
    );
  }

  // @file mention menu
  if (files.length === 0) return null;
  return (
    <div className="mx-auto w-full max-w-3xl mb-1.5 rounded-2xl border border-tint/[0.11] bg-sidebar shadow-2xl shadow-black/40 overflow-hidden">
      <div className="flex items-center justify-between px-3.5 py-1.5 bg-tint/[0.03] border-b border-tint/[0.07] text-[11px] text-fg-muted">
        <span>@ Mention Workspace Files</span>
        <span className="font-mono text-[10px]">↑↓ • Enter / Tab • Esc</span>
      </div>
      <div className="max-h-60 overflow-y-auto py-1">
        {files.map((f, idx) => {
          const active = idx === selectedIndex;
          return (
            <button
              key={f.path}
              type="button"
              onMouseDown={(e) => {
                e.preventDefault();
                onSelectFile(f);
              }}
              dir="ltr"
              className={`w-full flex items-center gap-2 px-3.5 py-1.5 text-left transition-colors cursor-pointer ${
                active ? 'bg-accent/18 text-fg-strong' : 'text-fg-secondary hover:bg-tint/[0.05]'
              }`}
            >
              {f.type === 'dir' ? (
                <Folder className="w-3.5 h-3.5 text-amber-400/80 shrink-0" />
              ) : (
                <FileCode2 className="w-3.5 h-3.5 text-fg-muted shrink-0" />
              )}
              <span className="font-mono text-xs text-fg truncate">{f.path}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
