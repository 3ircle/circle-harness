import { useState } from 'react';
import {
  Ban,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  FileCode2,
  FileEdit,
  FolderSearch,
  Search,
  Terminal,
  XCircle,
} from 'lucide-react';
import type { ToolEventItem } from '../types';
import { CircleLoader } from './CircleLoader';
import { DiffViewer } from './DiffViewer';

function getToolIcon(tool: string) {
  switch (tool) {
    case 'bash':
      return <Terminal className="w-3.5 h-3.5 text-[#d97757]" />;
    case 'edit_file':
    case 'write_file':
      return <FileEdit className="w-3.5 h-3.5 text-[#d97757]" />;
    case 'grep_search':
      return <Search className="w-3.5 h-3.5 text-[#a8a69e]" />;
    case 'glob_files':
    case 'list_dir':
      return <FolderSearch className="w-3.5 h-3.5 text-[#a8a69e]" />;
    default:
      return <FileCode2 className="w-3.5 h-3.5 text-[#a8a69e]" />;
  }
}

function summarizeParams(tool: string, params: Record<string, unknown>): string {
  if (tool === 'bash' && typeof params.command === 'string') return params.command;
  if (typeof params.file_path === 'string') return params.file_path;
  if (typeof params.query === 'string') return `"${params.query}" in ${String(params.path || '.')}`;
  if (typeof params.pattern === 'string') return `${params.pattern} in ${String(params.path || '.')}`;
  if (typeof params.path === 'string') return params.path;
  return JSON.stringify(params);
}

export function ToolTimelineCard({ item }: { item: ToolEventItem }) {
  const [expanded, setExpanded] = useState(Boolean(item.diff_preview) || item.status === 'error');
  const summary = summarizeParams(item.tool, item.params || {});

  return (
    <div className="my-2 rounded-xl border border-white/[0.08] bg-[#1f1e1d] overflow-hidden">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="w-full flex items-center gap-2.5 px-3.5 py-2.5 text-left hover:bg-white/[0.03] transition-colors cursor-pointer"
      >
        <span className="text-[#7a7871]">
          {expanded ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
        </span>
        {getToolIcon(item.tool)}
        <span className="font-mono text-xs font-medium text-[#eceae4]">{item.tool}</span>
        <span dir="ltr" className="font-mono text-xs text-[#8f8d85] truncate flex-1">
          {summary}
        </span>

        {item.status === 'running' && (
          <span className="inline-flex items-center gap-1.5 text-[11px] text-[#d97757]">
            <CircleLoader size="xs" label="Running" />
            Running
          </span>
        )}
        {item.status === 'success' && (
          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400/90 shrink-0" />
        )}
        {item.status === 'error' && (
          <XCircle className="w-3.5 h-3.5 text-rose-400 shrink-0" />
        )}
        {item.status === 'denied' && (
          <Ban className="w-3.5 h-3.5 text-amber-400 shrink-0" />
        )}
      </button>

      {expanded && (
        <div className="border-t border-white/[0.07] px-3.5 py-3 space-y-2.5 bg-[#1a1918]">
          {item.diff_preview && (
            <div>
              <div className="text-[11px] text-[#7a7871] mb-1">Changes</div>
              <DiffViewer diff={item.diff_preview} maxHeight="220px" />
            </div>
          )}

          {item.output !== undefined && item.output !== null && String(item.output).length > 0 && (
            <div>
              <div className="text-[11px] text-[#7a7871] mb-1">Result</div>
              <pre
                dir="ltr"
                className="max-h-52 overflow-auto rounded-lg border border-white/[0.06] bg-[#141312] p-2.5 font-mono text-xs text-[#cfcdc5] whitespace-pre-wrap"
              >
                {typeof item.output === 'string' ? item.output : JSON.stringify(item.output, null, 2)}
              </pre>
            </div>
          )}

          {item.error && (
            <div className="rounded-lg border border-rose-500/25 bg-rose-500/10 px-3 py-2 text-xs text-rose-300 font-mono">
              {item.error}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
