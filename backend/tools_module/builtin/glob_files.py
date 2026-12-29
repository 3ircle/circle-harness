import fnmatch
import os
from tools_module.base import BaseTool, ToolResult
from tools_module.permissions import ToolCategory
from tools_module.registry import register_tool
from .grep_search import DEFAULT_IGNORES


@register_tool
class GlobFilesTool(BaseTool):
    name = "glob_files"
    description = "Finds files in the workspace matching a glob pattern (e.g., '*.py', 'src/**/*.tsx')."
    category = ToolCategory.READ

    parameters = {
        "type": "object",
        "properties": {
            "pattern": {
                "type": "string",
                "description": "Glob pattern to match file paths or names (e.g. '*.py' or '**/views.py').",
            },
            "path": {
                "type": "string",
                "description": "Root directory to search within (default: '.').",
            },
            "max_results": {
                "type": "integer",
                "description": "Maximum number of matching file paths to return (default: 200).",
            },
        },
        "required": ["pattern"],
    }

    example_call = {
        "tool": "glob_files",
        "params": {
            "pattern": "*.py",
            "path": "backend",
        },
    }

    def execute(self, pattern: str, path: str = ".", max_results: int = 200) -> ToolResult:
        if not pattern:
            return ToolResult(success=False, error="`pattern` cannot be empty.")

        target = path or "."
        if not os.path.exists(target):
            return ToolResult(success=False, error=f"Search directory not found: '{target}'")

        if not os.path.isdir(target):
            return ToolResult(success=False, error=f"Path is not a directory: '{target}'")

        norm_pattern = pattern.replace("\\", "/")
        max_results = max(1, min(int(max_results or 200), 1000))
        matches = []
        truncated = False

        for root, dirs, files in os.walk(target):
            dirs[:] = sorted(d for d in dirs if d not in DEFAULT_IGNORES)
            for fname in sorted(files):
                full_path = os.path.join(root, fname)
                rel_path = os.path.relpath(full_path, target).replace("\\", "/")
                matched = (
                    fnmatch.fnmatch(rel_path, norm_pattern)
                    or fnmatch.fnmatch(fname, norm_pattern)
                    or (norm_pattern.startswith("**/") and fnmatch.fnmatch(rel_path, norm_pattern[3:]))
                )
                if matched:
                    matches.append(rel_path)
                    if len(matches) >= max_results:
                        truncated = True
                        break
            if truncated:
                break

        if not matches:
            return ToolResult(
                success=True,
                output=f"No files matched pattern '{pattern}' in '{target}'.",
                metadata={"count": 0, "truncated": False},
            )

        out = "\n".join(matches)
        if truncated:
            out += f"\n... (truncated at {max_results} files)"

        return ToolResult(
            success=True,
            output=out,
            metadata={"count": len(matches), "truncated": truncated},
        )
