import type { ToolEventItem } from '../types';

function isToolJsonSnippet(snippet: string): boolean {
  const trimmed = snippet.trim();
  if (!trimmed.startsWith('{')) return false;
  try {
    const parsed = JSON.parse(trimmed);
    if (parsed && typeof parsed === 'object') {
      if (typeof parsed.tool === 'string' && ('params' in parsed || Object.keys(parsed).length <= 2)) {
        return true;
      }
      if ('tool_result' in parsed && typeof parsed.tool_result === 'object') {
        return true;
      }
    }
  } catch {
    // Also detect partially-streamed tool JSON blocks so raw tool JSON never flashes while streaming
    if (/^\{\s*"tool"\s*:\s*"[a-zA-Z0-9_]+"/.test(trimmed)) {
      return true;
    }
  }
  return false;
}

/**
 * Removes raw tool-call JSON blocks and DeepSeek native DSML tags from assistant text
 * so the chat stays clean and human-readable while tools render as structured cards.
 */
export function stripToolCallBlocks(text: string): { cleanText: string; hasHiddenTools: boolean } {
  if (!text) return { cleanText: '', hasHiddenTools: false };

  let hasHiddenTools = false;
  let result = text;

  // 1. Remove DeepSeek DSML call blocks (<｜DSML｜calls>...</｜DSML｜calls> or individual invokes)
  const dsmlBlockRe = /<[|｜]+DSML[|｜]+\s*calls>[\s\S]*?(?:<\/[|｜]+DSML[|｜]+\s*calls>|$)/gi;
  if (dsmlBlockRe.test(result)) {
    hasHiddenTools = true;
    result = result.replace(dsmlBlockRe, '');
  }
  const dsmlInvokeRe = /<[|｜]+DSML[|｜]+\s*invoke[\s\S]*?(?:<\/[|｜]+DSML[|｜]+\s*invoke>|$)/gi;
  if (dsmlInvokeRe.test(result)) {
    hasHiddenTools = true;
    result = result.replace(dsmlInvokeRe, '');
  }

  // 2. Remove fenced ```json ... ``` blocks that represent tool calls or tool_result payloads
  const completeFenceRe = /```(?:json)?\s*\r?\n([\s\S]*?)\r?\n?```/gi;
  result = result.replace(completeFenceRe, (fullMatch, inner: string) => {
    if (isToolJsonSnippet(inner)) {
      hasHiddenTools = true;
      return '';
    }
    return fullMatch;
  });

  // 3. Hide an in-progress unclosed ```json tool block while streaming
  const unclosedToolFenceRe = /```(?:json)?\s*\r?\n\s*\{\s*"tool"\s*:[\s\S]*$/i;
  if (unclosedToolFenceRe.test(result)) {
    hasHiddenTools = true;
    result = result.replace(unclosedToolFenceRe, '');
  }

  // 4. Remove standalone unfenced tool JSON objects {"tool": "...", "params": {...}}
  const rawToolObjRe = /\{\s*"tool"\s*:\s*"[^"]+"\s*,\s*"params"\s*:\s*\{[\s\S]*?\}\s*\}/g;
  if (rawToolObjRe.test(result)) {
    hasHiddenTools = true;
    result = result.replace(rawToolObjRe, '');
  }

  const cleaned = result.replace(/\n{3,}/g, '\n\n').trim();
  return { cleanText: cleaned, hasHiddenTools };
}

/**
 * Extracts raw tool call objects (name + params) from a stored assistant message
 * so historical `role="tool"` results can be paired with their original file paths/commands!
 */
export function extractToolCallsFromText(text: string): Array<{ tool: string; params: Record<string, unknown> }> {
  if (!text) return [];
  const calls: Array<{ tool: string; params: Record<string, unknown> }> = [];
  const fenceRe = /```(?:json)?\s*([\s\S]*?)\s*```/gi;
  let match: RegExpExecArray | null;
  while ((match = fenceRe.exec(text)) !== null) {
    try {
      const parsed = JSON.parse(match[1].trim());
      if (parsed && typeof parsed === 'object' && typeof parsed.tool === 'string') {
        calls.push({
          tool: parsed.tool.trim(),
          params: parsed.params && typeof parsed.params === 'object' ? parsed.params : {},
        });
      }
    } catch {
      // ignore
    }
  }
  return calls;
}

/**
 * Parses stored `role="tool"` messages from SQLite back into ToolEventItem items,
 * pairing each result with its corresponding assistant tool-call params when available.
 */
export function parseStoredToolResults(
  text: string,
  idPrefix: string,
  pairedCalls?: Array<{ tool: string; params: Record<string, unknown> }>
): ToolEventItem[] {
  if (!text) return [];
  const items: ToolEventItem[] = [];
  const fenceRe = /```(?:json)?\s*([\s\S]*?)\s*```/gi;
  let match: RegExpExecArray | null;
  let idx = 0;

  while ((match = fenceRe.exec(text)) !== null) {
    try {
      const parsed = JSON.parse(match[1].trim());
      if (parsed && typeof parsed === 'object' && parsed.tool_result) {
        const tr = parsed.tool_result;
        const matchedCall = pairedCalls && pairedCalls[idx];
        items.push({
          id: `${idPrefix}_${idx}`,
          tool: String(tr.tool || matchedCall?.tool || 'tool'),
          params: matchedCall?.params || {},
          status: tr.success ? 'success' : 'error',
          output: tr.output,
          error: tr.error ? String(tr.error) : null,
        });
        idx++;
      }
    } catch {
      // Ignore non-JSON blocks
    }
  }
  return items;
}
