from typing import Optional

from tools_module.base import BaseTool, ToolResult
from tools_module.permissions import ToolCategory
from tools_module.registry import register_tool
from utils_module.memory import (
    VALID_MEMORY_TYPES,
    delete_memory_entry,
    discover_project_instructions,
    list_memory_entries,
    read_memory_entry,
    write_memory_entry,
)


@register_tool
class MemoryReadTool(BaseTool):
    name = "memory_read"
    description = (
        "Reads persistent Auto-Memory entries (project or global) and project instruction files "
        "(CIRCLE.md / CLAUDE.md). Omit `key` to list all stored memories."
    )
    category = ToolCategory.READ

    parameters = {
        "type": "object",
        "properties": {
            "key": {
                "type": "string",
                "description": "Specific memory key to read. Omit to list all available memories.",
            },
            "scope": {
                "type": "string",
                "description": "Memory scope: 'all' (default), 'project', or 'global'.",
            },
            "include_instructions": {
                "type": "boolean",
                "description": "If true, also returns discovered CIRCLE.md / CLAUDE.md files.",
            },
        },
        "required": [],
    }

    example_call = {
        "tool": "memory_read",
        "params": {
            "scope": "all",
        },
    }

    def execute(
        self,
        key: Optional[str] = None,
        scope: str = "all",
        include_instructions: bool = False,
        _project_path: str = "",
        **kwargs,
    ) -> ToolResult:
        try:
            if key:
                entry = read_memory_entry(key=key, project_path=_project_path, scope=scope)
                if not entry:
                    return ToolResult(success=False, error=f"Memory entry '{key}' not found in scope '{scope}'.")
                return ToolResult(success=True, output=entry)

            entries = list_memory_entries(project_path=_project_path, scope=scope)
            payload = {
                "count": len(entries),
                "entries": [
                    {
                        "key": e["key"],
                        "scope": e["scope"],
                        "type": e["type"],
                        "title": e["title"],
                        "description": e["description"],
                        "content": e["content"],
                        "updated_at": e["updated_at"],
                    }
                    for e in entries
                ],
            }
            if include_instructions:
                payload["instructions"] = discover_project_instructions(_project_path)
            return ToolResult(success=True, output=payload)
        except Exception as exc:
            return ToolResult(success=False, error=f"Failed to read memory: {exc}")


@register_tool
class MemoryWriteTool(BaseTool):
    name = "memory_write"
    description = (
        "Saves, updates, or deletes a persistent Auto-Memory entry for future sessions. "
        "Use for durable user preferences, project conventions, build/test notes, or architectural decisions."
    )
    category = ToolCategory.READ  # Safe managed store under DATA_DIR/memories (never touches workspace source)

    parameters = {
        "type": "object",
        "properties": {
            "key": {
                "type": "string",
                "description": "Short slug identifier for the memory (e.g. 'test_commands', 'code_style').",
            },
            "content": {
                "type": "string",
                "description": "Markdown content to persist. Required unless action='delete'.",
            },
            "title": {
                "type": "string",
                "description": "Optional human-readable title.",
            },
            "memory_type": {
                "type": "string",
                "description": f"Category of memory: {', '.join(VALID_MEMORY_TYPES)} (default: 'project').",
            },
            "description": {
                "type": "string",
                "description": "One-line summary used in the memory index.",
            },
            "scope": {
                "type": "string",
                "description": "'project' (default) for this repository, or 'global' across all projects.",
            },
            "action": {
                "type": "string",
                "description": "'upsert' (default) or 'delete'.",
            },
        },
        "required": ["key"],
    }

    example_call = {
        "tool": "memory_write",
        "params": {
            "key": "test_commands",
            "title": "Project Test Commands",
            "memory_type": "project",
            "content": "Run backend tests with `python manage.py test` inside `backend/`.",
            "scope": "project",
        },
    }

    def execute(
        self,
        key: str = "",
        content: str = "",
        title: str = "",
        memory_type: str = "project",
        description: str = "",
        scope: str = "project",
        action: str = "upsert",
        _project_path: str = "",
        **kwargs,
    ) -> ToolResult:
        try:
            act = (action or "upsert").strip().lower()
            if act == "delete":
                deleted = delete_memory_entry(key=key, project_path=_project_path, scope=scope)
                if not deleted:
                    return ToolResult(success=False, error=f"Memory entry '{key}' not found.")
                return ToolResult(success=True, output={"deleted": True, "key": key, "scope": scope})

            saved = write_memory_entry(
                key=key,
                content=content,
                title=title,
                memory_type=memory_type,
                description=description,
                project_path=_project_path,
                scope=scope,
            )
            return ToolResult(
                success=True,
                output={
                    "saved": True,
                    "key": saved["key"],
                    "scope": saved["scope"],
                    "type": saved["type"],
                    "title": saved["title"],
                },
            )
        except Exception as exc:
            return ToolResult(success=False, error=f"Failed to write memory: {exc}")
