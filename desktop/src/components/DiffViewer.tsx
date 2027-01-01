interface DiffViewerProps {
  diff: string;
  maxHeight?: string;
}

export function DiffViewer({ diff, maxHeight = '260px' }: DiffViewerProps) {
  const lines = diff.split(/\r?\n/);

  return (
    <div
      dir="ltr"
      className="overflow-auto rounded-xl border border-tint/10 bg-code font-mono text-xs leading-5"
      style={{ maxHeight }}
    >
      {lines.map((line, i) => {
        let rowClass = 'text-fg';
        if (line.startsWith('+++') || line.startsWith('---')) {
          rowClass = 'bg-tint/[0.04] text-fg-muted font-semibold';
        } else if (line.startsWith('@@')) {
          rowClass = 'bg-accent/10 text-accent-soft';
        } else if (line.startsWith('+')) {
          rowClass = 'bg-emerald-500/15 text-emerald-400';
        } else if (line.startsWith('-')) {
          rowClass = 'bg-rose-500/15 text-rose-400';
        }

        return (
          <div key={i} className={`flex px-3 py-0.5 whitespace-pre ${rowClass}`}>
            <span className="select-none w-8 shrink-0 text-right pr-3 text-fg-muted">{i + 1}</span>
            <span className="flex-1">{line || ' '}</span>
          </div>
        );
      })}
    </div>
  );
}
