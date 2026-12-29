interface DiffViewerProps {
  diff: string;
  maxHeight?: string;
}

export function DiffViewer({ diff, maxHeight = '260px' }: DiffViewerProps) {
  const lines = diff.split(/\r?\n/);

  return (
    <div
      dir="ltr"
      className="overflow-auto rounded-xl border border-white/10 bg-[#181716] font-mono text-xs leading-5"
      style={{ maxHeight }}
    >
      {lines.map((line, i) => {
        let rowClass = 'text-[#d4d1c9]';
        if (line.startsWith('+++') || line.startsWith('---')) {
          rowClass = 'bg-white/[0.04] text-[#9b9890] font-semibold';
        } else if (line.startsWith('@@')) {
          rowClass = 'bg-[#d97757]/10 text-[#e79d83]';
        } else if (line.startsWith('+')) {
          rowClass = 'bg-emerald-500/15 text-emerald-300';
        } else if (line.startsWith('-')) {
          rowClass = 'bg-rose-500/15 text-rose-300';
        }

        return (
          <div key={i} className={`flex px-3 py-0.5 whitespace-pre ${rowClass}`}>
            <span className="select-none w-8 shrink-0 text-right pr-3 text-[#65635d]">{i + 1}</span>
            <span className="flex-1">{line || ' '}</span>
          </div>
        );
      })}
    </div>
  );
}
