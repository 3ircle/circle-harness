import os
import re
from tools_module.base import BaseTool, ToolResult
from tools_module.permissions import ToolCategory
from tools_module.registry import register_tool


DEFAULT_IGNORES = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".circle",
    ".circle_browser",
    "dist",
    "build",
    ".mypy_cache",
    ".pytest_cache",
}


@register_tool
class GrepSearchTool(BaseTool):
    name = "grep_search"
    description = "Searches for a text or regular expression pattern across files in the workspace and returns matching file paths, line numbers, and lines."
    category = ToolCategory.READ

    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Text or regex pattern to search for.",
            },
            "path": {
                "type": "string",
                "description": "Directory or file path to search within (default: '.').",
            },
            "is_regex": {
                "type": "boolean",
                "description": "Treat query as a regular expression (default: false).",
            },
            "case_sensitive": {
                "type": "boolean",
                "description": "Whether matching is case-sensitive (default: false).",
            },
            "max_results": {
                "type": "integer",
                "description": "Maximum number of matching lines to return (default: 100).",
            },
        },
        "required": ["query"],
    }

    example_call = {
        "tool": "grep_search",
        "params": {
            "query": "WorktreeManager",
            "path": "backend",
        },
    }

    def execute(
        self,
        query: str,
        path: str = ".",
        is_regex: bool = False,
        case_sensitive: bool = False,
        max_results: int = 100,
    ) -> ToolResult:
        if not query:
            return ToolResult(success=False, error="`query` cannot be empty.")

        target = path or "."
        if not os.path.exists(target):
            return ToolResult(success=False, error=f"Search path not found: '{target}'")

        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            pattern = re.compile(query if is_regex else re.escape(query), flags)
        except re.error as err:
            return ToolResult(success=False, error=f"Invalid regex pattern: {err}")

        max_results = max(1, min(int(max_results or 100), 500))
        matches = []
        truncated = False
        base_dir = target if os.path.isdir(target) else os.path.dirname(target) or "."

        def _search_file(file_path: str):
            nonlocal truncated
            try:
                if os.path.getsize(file_path) > 2 * 1024 * 1024:
                    return
                with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                    for lineno, line in enumerate(f, start=1):
                        if "\x00" in line:
                            return  # Skip binary files
                        if pattern.search(line):
                            rel = os.path.relpath(file_path, base_dir).replace("\\", "/")
                            matches.append(f"{rel}:{lineno}: {line.rstrip()[:300]}")
                            if len(matches) >= max_results:
                                truncated = True
                                return
            except OSError:
                return

        if os.path.isfile(target):
            _search_file(target)
        else:
            for root, dirs, files in os.walk(target):
                dirs[:] = sorted(d for d in dirs if d not in DEFAULT_IGNORES)
                for fname in sorted(files):
                    _search_file(os.path.join(root, fname))
                    if truncated:
                        break
                if truncated:
                    break

        if not matches:
            return ToolResult(
                success=True,
                output=f"No matches found for '{query}' in '{target}'.",
                metadata={"count": 0, "truncated": False},
            )

        out = "\n".join(matches)
        if truncated:
            out += f"\n... (truncated at {max_results} matches)"

        return ToolResult(
            success=True,
            output=out,
            metadata={"count": len(matches), "truncated": truncated},
        )
