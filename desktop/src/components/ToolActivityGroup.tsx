import { useMemo, useState } from 'react';
import {
  ChevronDown,
  ChevronRight,
  FileCode2,
  FileJson,
  FileText,
  Folder,
  Search,
  Terminal,
  XCircle,
} from 'lucide-react';
import type { ToolEventItem } from '../types';
import { CircleLoader } from './CircleLoader';
import { DiffViewer } from './DiffViewer';

function getBasename(rawPath: string): string {
  const cleaned = (rawPath || '').replace(/\\/g, '/').replace(/\/+$/, '');
  if (!cleaned || cleaned === '.') return '.';
  return cleaned.split('/').pop() || cleaned;
}

function getFileTypeBadge(filename: string) {
  const lower = filename.toLowerCase();
  if (lower.endsWith('.py')) {
    return (
      <span className="inline-flex items-center justify-center w-4 h-4 rounded text-[9px] font-bold bg-sky-500/20 text-sky-300 font-mono shrink-0">
        py
      </span>
    );
  }
  if (lower.endsWith('.ts') || lower.endsWith('.tsx')) {
    return (
      <span className="inline-flex items-center justify-center w-4 h-4 rounded text-[9px] font-bold bg-blue-500/20 text-blue-300 font-mono shrink-0">
        TS
      </span>
    );
  }
  if (lower.endsWith('.js') || lower.endsWith('.jsx') || lower.endsWith('.cjs') || lower.endsWith('.mjs')) {
    return (
      <span className="inline-flex items-center justify-center w-4 h-4 rounded text-[9px] font-bold bg-amber-500/20 text-amber-300 font-mono shrink-0">
        JS
      </span>
    );
  }
  if (lower.endsWith('.json')) {
    return <FileJson className="w-3.5 h-3.5 text-amber-300/80 shrink-0" />;
  }
  if (lower.endsWith('.md')) {
    return <FileText className="w-3.5 h-3.5 text-slate-300/80 shrink-0" />;
  }
  return <FileCode2 className="w-3.5 h-3.5 text-[#9a9890] shrink-0" />;
}

function computeDiffStats(diff?: string | null): { added: number; removed: number } | null {
  if (!diff) return null;
  let added = 0;
  let removed = 0;
  for (const line of diff.split(/\r?\n/)) {
    if (line.startsWith('+++') || line.startsWith('---')) continue;
    if (line.startsWith('+')) added++;
    else if (line.startsWith('-')) removed++;
  }
  if (added === 0 && removed === 0) return null;
  return { added, removed };
}

function buildGroupHeadline(items: ToolEventItem[]): string {
  const anyRunning = items.some((i) => i.status === 'running');
  const hasExplore = items.some((i) => ['read_file', 'list_dir', 'glob_files', 'grep_search'].includes(i.tool));
  const hasBash = items.some((i) => i.tool === 'bash');
  const editedCount = items.filter((i) => i.tool === 'edit_file' || i.tool === 'write_file').length;

  const parts: string[] = [];
  if (hasExplore) parts.push(anyRunning ? 'Exploring files' : 'Explored files');
  if (hasBash) parts.push(anyRunning ? 'running commands' : 'ran commands');
  if (editedCount === 1) parts.push(anyRunning ? 'editing file' : 'edited file');
  else if (editedCount > 1) parts.push(anyRunning ? `editing ${editedCount} files` : `edited ${editedCount} files`);

  if (parts.length === 0) {
    return anyRunning ? 'Running tools...' : `Ran ${items.length} tool${items.length > 1 ? 's' : ''}`;
  }
  const joined = parts.join(', ');
  return joined.charAt(0).toUpperCase() + joined.slice(1);
}

function ToolActivityRow({ item }: { item: ToolEventItem }) {
  const [expanded, setExpanded] = useState(item.status === 'error');
  const params = item.params || {};
  const diffStats = useMemo(() => computeDiffStats(item.diff_preview), [item.diff_preview]);

  const hasDetails = Boolean(
    item.diff_preview ||
      item.error ||
      (item.output !== undefined && item.output !== null && String(item.output).length > 0)
  );

  const renderLabel = () => {
    if (item.tool === 'read_file') {
      const fp = String(params.file_path || '');
      const name = getBasename(fp) || 'file';
      const offset = params.offset ? Number(params.offset) : null;
      const limit = params.limit ? Number(params.limit) : null;
      const range =
        offset && limit
          ? `#L${offset}-${offset + limit - 1}`
          : offset
          ? `#L${offset}`
          : '';

      return (
        <div dir="ltr" className="flex items-center gap-1.5 min-w-0 flex-1 text-left" title={fp}>
          <span className="text-[#9e9c94] shrink-0">Analyzed</span>
          {getFileTypeBadge(name)}
          <span className="font-medium text-[#eceae4] truncate">{name}</span>
          {range && <span className="text-[#7a7871] font-mono text-[11.5px] shrink-0">{range}</span>}
        </div>
      );
    }

    if (item.tool === 'edit_file' || item.tool === 'write_file') {
      const fp = String(params.file_path || '');
      const name = getBasename(fp) || 'file';
      const verb = item.tool === 'write_file' ? 'Created' : 'Edited';

      return (
        <div dir="ltr" className="flex items-center gap-1.5 min-w-0 flex-1 text-left" title={fp}>
          <span className="text-[#9e9c94] shrink-0">{verb}</span>
          {getFileTypeBadge(name)}
          <span className="font-medium text-[#eceae4] truncate">{name}</span>
          {diffStats && (
            <span className="inline-flex items-center gap-1 font-mono text-[11.5px] ml-1 shrink-0">
              {diffStats.added > 0 && <span className="text-emerald-400">+{diffStats.added}</span>}
              {diffStats.removed > 0 && <span className="text-rose-400">-{diffStats.removed}</span>}
            </span>
          )}
        </div>
      );
    }

    if (item.tool === 'grep_search') {
      const query = String(params.query || '');
      const target = getBasename(String(params.path || '.'));
      return (
        <div dir="ltr" className="flex items-center gap-1.5 min-w-0 flex-1 text-left" title={String(params.path || '')}>
          <span className="text-[#9e9c94] shrink-0">Searched</span>
          <Search className="w-3.5 h-3.5 text-[#8f8d85] shrink-0" />
          <span className="font-medium text-[#eceae4] truncate">&ldquo;{query}&rdquo;</span>
          {target && target !== '.' && (
            <span className="text-[#7a7871] truncate text-[12px]">in {target}</span>
          )}
        </div>
      );
    }

    if (item.tool === 'list_dir' || item.tool === 'glob_files') {
      const target =
        item.tool === 'glob_files'
          ? String(params.pattern || '*')
          : getBasename(String(params.path || '.'));
      return (
        <div dir="ltr" className="flex items-center gap-1.5 min-w-0 flex-1 text-left" title={String(params.path || '')}>
          <span className="text-[#9e9c94] shrink-0">Explored</span>
          <Folder className="w-3.5 h-3.5 text-[#8f8d85] shrink-0" />
          <span className="font-medium text-[#eceae4] truncate">{target === '.' ? 'workspace' : target}</span>
        </div>
      );
    }

    if (item.tool === 'bash') {
      const cmd = String(params.command || 'command');
      return (
        <div dir="ltr" className="flex items-center gap-1.5 min-w-0 flex-1 text-left" title={cmd}>
          <span className="text-[#9e9c94] shrink-0">Ran</span>
          <Terminal className="w-3.5 h-3.5 text-[#8f8d85] shrink-0" />
          <span className="font-mono text-[12.5px] text-[#e2dfd7] truncate">{cmd}</span>
        </div>
      );
    }

    return (
      <div dir="ltr" className="flex items-center gap-1.5 min-w-0 flex-1 text-left">
        <span className="text-[#9e9c94] shrink-0">Ran</span>
        <span className="font-medium text-[#eceae4] truncate">{item.tool}</span>
      </div>
    );
  };

  return (
    <div className="pl-3">
      <button
        type="button"
        onClick={() => hasDetails && setExpanded((v) => !v)}
        className={`w-full flex items-center gap-2 py-1 px-2 -mx-2 rounded-lg text-[13px] transition-colors ${
          hasDetails ? 'hover:bg-white/[0.04] cursor-pointer' : 'cursor-default'
        }`}
      >
        {renderLabel()}

        {item.status === 'running' && (
          <CircleLoader size="xs" label={`Running ${item.tool}`} />
        )}
        {item.status === 'error' && (
          <XCircle className="w-3.5 h-3.5 text-rose-400 shrink-0" />
        )}
        {hasDetails && item.status !== 'running' && (
          <span className="text-[#6f6d66] shrink-0">
            {expanded ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
          </span>
        )}
      </button>

      {expanded && hasDetails && (
        <div className="mt-1.5 mb-2.5 ml-2 pl-3 border-l border-white/[0.08] space-y-2">
          {item.diff_preview && <DiffViewer diff={item.diff_preview} maxHeight="220px" />}

          {item.output !== undefined && item.output !== null && String(item.output).length > 0 && (
            <pre
              dir="ltr"
              className="max-h-48 overflow-auto rounded-lg border border-white/[0.06] bg-[#1a1918] p-2.5 font-mono text-[11.5px] text-[#c8c5bc] whitespace-pre-wrap"
            >
              {typeof item.output === 'string' ? item.output : JSON.stringify(item.output, null, 2)}
            </pre>
          )}

          {item.error && (
            <div dir="ltr" className="rounded-lg border border-rose-500/25 bg-rose-500/10 px-2.5 py-1.5 text-xs text-rose-300 font-mono">
              {item.error}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function ToolActivityGroup({ items }: { items: ToolEventItem[] }) {
  const anyRunning = items.some((i) => i.status === 'running');
  const [open, setOpen] = useState(true);
  const headline = useMemo(() => buildGroupHeadline(items), [items]);

  return (
    <div dir="ltr" className="my-1.5 pl-8">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="inline-flex items-center gap-1.5 py-1 text-[13px] text-[#9e9c94] hover:text-[#eceae4] transition-colors cursor-pointer"
      >
        {anyRunning && <CircleLoader size="xs" label="Running tools" />}
        <span>{headline}</span>
        {open ? (
          <ChevronDown className="w-3.5 h-3.5 text-[#7a7871]" />
        ) : (
          <ChevronRight className="w-3.5 h-3.5 text-[#7a7871]" />
        )}
      </button>

      {open && (
        <div className="mt-0.5 space-y-0.5">
          {items.map((item) => (
            <ToolActivityRow key={item.id} item={item} />
          ))}
        </div>
      )}
    </div>
  );
}
