import os
from typing import Optional
from tools_module.base import BaseTool, ToolResult
from tools_module.permissions import ToolCategory
from tools_module.registry import register_tool


def _parse_int(value, default: int, minimum: int, maximum: Optional[int] = None) -> int:
    if value is None or value == "":
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    parsed = max(minimum, parsed)
    if maximum is not None:
        parsed = min(maximum, parsed)
    return parsed


@register_tool
class ReadFileTool(BaseTool):
    name = "read_file"
    description = (
        "Reads the content of a file from the local filesystem with line numbers. "
        "To fit within web AI chat size limits, large files are automatically returned in chunks "
        "(default: 12000 characters per call). When a file exceeds the limit, only the first chunk "
        "is returned along with continuation parameters (`offset`, and `char_offset` for very long lines) "
        "so you can request the rest of the file if needed."
    )
    category = ToolCategory.READ

    parameters = {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "description": "Absolute or relative path to the file to read."
            },
            "offset": {
                "type": "integer",
                "description": "Line number to start reading from (1-indexed, default: 1)."
            },
            "limit": {
                "type": "integer",
                "description": "Maximum number of lines to read in this call (default: 2000)."
            },
            "max_chars": {
                "type": "integer",
                "description": (
                    "Maximum characters to return in this chunk (default: 12000, max: 24000). "
                    "If the file is larger, only this chunk is returned with continuation info."
                )
            },
            "char_offset": {
                "type": "integer",
                "description": (
                    "0-indexed character offset within the starting line (`offset`). "
                    "Only needed when continuing a single very long line (e.g. minified files)."
                )
            }
        },
        "required": ["file_path"]
    }

    example_call = {
        "tool": "read_file",
        "params": {
            "file_path": "backend/core/settings.py",
            "offset": 1,
            "limit": 200
        }
    }

    MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB safety cap
    DEFAULT_LINE_LIMIT = 2000
    DEFAULT_MAX_CHARS = 12_000         # Web AI chat-safe default chunk size
    MIN_OUTPUT_CHARS = 500
    MAX_OUTPUT_CHARS = 24_000          # Hard ceiling to prevent exceeding web chat limits

    def execute(
        self,
        file_path: str,
        offset: int = 1,
        limit: int = DEFAULT_LINE_LIMIT,
        max_chars: int = DEFAULT_MAX_CHARS,
        char_offset: int = 0,
    ) -> ToolResult:
        if not os.path.exists(file_path):
            return ToolResult(success=False, error=f"File not found: '{file_path}'")

        if os.path.isdir(file_path):
            return ToolResult(success=False, error=f"Path is a directory, not a file: '{file_path}'")

        try:
            file_size = os.path.getsize(file_path)
            if file_size > self.MAX_FILE_BYTES:
                return ToolResult(
                    success=False,
                    error=f"File '{file_path}' is too large to read ({file_size} bytes; limit is {self.MAX_FILE_BYTES} bytes)."
                )

            with open(file_path, "rb") as bf:
                raw_bytes = bf.read()

            # Detect encoding safely (handles UTF-16 LE from PowerShell, UTF-8 with BOM, etc.)
            encoding = "utf-8"
            if raw_bytes.startswith(b"\xff\xfe") or raw_bytes.startswith(b"\xfe\xff") or b"\x00" in raw_bytes[:100]:
                encoding = "utf-16"
            elif raw_bytes.startswith(b"\xef\xbb\xbf"):
                encoding = "utf-8-sig"

            try:
                text_content = raw_bytes.decode(encoding)
            except Exception:
                text_content = raw_bytes.decode("utf-8", errors="replace")

            lines = text_content.splitlines(keepends=True)
            total_lines = len(lines)
            total_chars = len(text_content)

            safe_offset = _parse_int(offset, default=1, minimum=1)
            safe_limit = _parse_int(limit, default=self.DEFAULT_LINE_LIMIT, minimum=1)
            safe_max_chars = _parse_int(
                max_chars,
                default=self.DEFAULT_MAX_CHARS,
                minimum=self.MIN_OUTPUT_CHARS,
                maximum=self.MAX_OUTPUT_CHARS,
            )
            safe_char_offset = _parse_int(char_offset, default=0, minimum=0)

            if total_lines == 0:
                return ToolResult(
                    success=True,
                    output="",
                    metadata={
                        "total_lines": 0,
                        "total_chars": 0,
                        "lines_returned": 0,
                        "chars_returned": 0,
                        "start_line": 1,
                        "end_line": 0,
                        "file_path": file_path,
                        "encoding": encoding,
                        "truncated": False,
                        "has_more": False,
                        "next_offset": None,
                        "next_char_offset": None,
                    }
                )

            if safe_offset > total_lines:
                return ToolResult(
                    success=True,
                    output=(
                        f"[End of file reached: requested offset {safe_offset} exceeds "
                        f"total line count ({total_lines}).]"
                    ),
                    metadata={
                        "total_lines": total_lines,
                        "total_chars": total_chars,
                        "lines_returned": 0,
                        "chars_returned": 0,
                        "start_line": safe_offset,
                        "end_line": total_lines,
                        "file_path": file_path,
                        "encoding": encoding,
                        "truncated": False,
                        "has_more": False,
                        "next_offset": None,
                        "next_char_offset": None,
                    }
                )

            start_idx = safe_offset - 1
            max_end_idx = min(total_lines, start_idx + safe_limit)

            chunks = []
            current_chars = 0
            line_idx = start_idx
            cur_char_offset = safe_char_offset
            lines_returned = 0
            first_line_returned: Optional[int] = None
            last_line_returned: Optional[int] = None
            stopped_due_to_size = False
            next_offset: Optional[int] = None
            next_char_offset: Optional[int] = None
            partial_line_info = None

            while line_idx < max_end_idx:
                line_no = line_idx + 1
                raw_line = lines[line_idx]

                if cur_char_offset > 0:
                    if cur_char_offset >= len(raw_line):
                        line_idx += 1
                        cur_char_offset = 0
                        continue
                    segment = raw_line[cur_char_offset:]
                    prefix = f"{line_no}[+{cur_char_offset}]\t"
                else:
                    segment = raw_line
                    prefix = f"{line_no}\t"

                formatted = prefix + segment

                if current_chars + len(formatted) <= safe_max_chars:
                    chunks.append(formatted)
                    current_chars += len(formatted)
                    lines_returned += 1
                    if first_line_returned is None:
                        first_line_returned = line_no
                    last_line_returned = line_no
                    line_idx += 1
                    cur_char_offset = 0
                elif chunks:
                    # Stop cleanly at line boundary so the next chunk starts at this line
                    stopped_due_to_size = True
                    next_offset = line_no
                    next_char_offset = 0
                    break
                else:
                    # Single line exceeds safe_max_chars (e.g. minified file): slice within this line
                    available = max(1, safe_max_chars - len(prefix))
                    piece = segment[:available]
                    chunks.append(prefix + piece)
                    current_chars += len(prefix) + len(piece)
                    lines_returned += 1
                    if first_line_returned is None:
                        first_line_returned = line_no
                    last_line_returned = line_no
                    new_char_offset = cur_char_offset + len(piece)

                    if new_char_offset < len(raw_line):
                        stopped_due_to_size = True
                        next_offset = line_no
                        next_char_offset = new_char_offset
                        partial_line_info = (line_no, cur_char_offset, new_char_offset, len(raw_line))
                    else:
                        line_idx += 1
                        cur_char_offset = 0
                        if line_idx < total_lines:
                            stopped_due_to_size = True
                            next_offset = line_idx + 1
                            next_char_offset = 0
                    break

            if not stopped_due_to_size and line_idx < total_lines:
                next_offset = line_idx + 1
                next_char_offset = 0

            has_more = next_offset is not None
            truncated = stopped_due_to_size or has_more
            content = "".join(chunks)

            start_line_out = first_line_returned if first_line_returned is not None else safe_offset
            end_line_out = last_line_returned if last_line_returned is not None else start_line_out

            # Append clear continuation notice when the response is a partial/chunked view
            footer = ""
            if has_more:
                if partial_line_info is not None:
                    lno, ch_start, ch_end, line_len = partial_line_info
                    footer = (
                        f"--- [TRUNCATED: Showing line {lno} (chars {ch_start}-{ch_end} of {line_len}) "
                        f"out of {total_lines} total lines. Output limited to {safe_max_chars} chars "
                        f"for web chat compatibility. To read the rest of this line, call `read_file` "
                        f'on the same `file_path` with `"offset": {next_offset}, "char_offset": {next_char_offset}`.] ---'
                    )
                else:
                    remaining_lines = max(0, total_lines - end_line_out)
                    reason = (
                        f"Output limited to {safe_max_chars} chars for web chat compatibility"
                        if stopped_due_to_size
                        else f"Line limit ({safe_limit}) reached"
                    )
                    footer = (
                        f"--- [TRUNCATED: Showing lines {start_line_out}-{end_line_out} of {total_lines} "
                        f"({remaining_lines} lines remaining). {reason}. To read the next chunk, "
                        f'call `read_file` on the same `file_path` with `"offset": {next_offset}`.] ---'
                    )
            elif safe_offset > 1 or safe_char_offset > 0:
                if lines_returned == 0:
                    footer = (
                        f"[End of file reached: requested offset {safe_offset} "
                        f"(char_offset {safe_char_offset}) is at end of file ({total_lines} lines).]"
                    )
                else:
                    footer = (
                        f"--- [END OF FILE: Showing lines {start_line_out}-{end_line_out} of {total_lines}.] ---"
                    )

            if footer:
                if content:
                    sep = "\n" if content.endswith("\n") else "\n\n"
                    output_text = content + sep + footer
                else:
                    output_text = footer
            else:
                output_text = content

            return ToolResult(
                success=True,
                output=output_text,
                metadata={
                    "total_lines": total_lines,
                    "total_chars": total_chars,
                    "lines_returned": lines_returned,
                    "chars_returned": current_chars,
                    "start_line": start_line_out,
                    "end_line": end_line_out,
                    "file_path": file_path,
                    "encoding": encoding,
                    "truncated": truncated,
                    "has_more": has_more,
                    "next_offset": next_offset,
                    "next_char_offset": next_char_offset,
                }
            )
        except Exception as e:
            return ToolResult(success=False, error=f"Failed to read file: {str(e)}")
