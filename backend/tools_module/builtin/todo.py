from typing import Any, Dict, List

from tools_module.base import BaseTool, ToolResult
from tools_module.permissions import ToolCategory
from tools_module.registry import register_tool


VALID_TODO_STATUSES = ("pending", "in_progress", "completed")


def normalize_todos(raw_todos: Any) -> List[Dict[str, str]]:
    if not isinstance(raw_todos, list):
        raise ValueError("'todos' must be a list of task objects.")
    normalized: List[Dict[str, str]] = []
    for idx, item in enumerate(raw_todos):
        if isinstance(item, str):
            content = item.strip()
            if not content:
                continue
            normalized.append(
                {
                    "id": f"task_{idx + 1}",
                    "content": content,
                    "status": "pending",
                }
            )
            continue
        if not isinstance(item, dict):
            continue
        content = str(item.get("content") or item.get("title") or "").strip()
        if not content:
            continue
        raw_status = str(item.get("status") or "pending").strip().lower()
        if raw_status in ("done", "complete"):
            raw_status = "completed"
        elif raw_status in ("active", "running", "working"):
            raw_status = "in_progress"
        elif raw_status not in VALID_TODO_STATUSES:
            raw_status = "pending"
        tid = str(item.get("id") or f"task_{idx + 1}").strip()
        normalized.append(
            {
                "id": tid,
                "content": content,
                "status": raw_status,
            }
        )
    return normalized


@register_tool
class TodoWriteTool(BaseTool):
    name = "todo_write"
    description = (
        "Creates or updates the session's live structured task checklist shown to the user. "
        "Always send the complete ordered list of tasks with statuses ('pending', 'in_progress', 'completed')."
    )
    category = ToolCategory.READ

    parameters = {
        "type": "object",
        "properties": {
            "todos": {
                "type": "array",
                "description": "Full ordered list of tasks: [{id, content, status: 'pending'|'in_progress'|'completed'}].",
            }
        },
        "required": ["todos"],
    }

    example_call = {
        "tool": "todo_write",
        "params": {
            "todos": [
                {"id": "1", "content": "Inspect authentication middleware", "status": "completed"},
                {"id": "2", "content": "Implement token refresh endpoint", "status": "in_progress"},
                {"id": "3", "content": "Add unit tests and verify", "status": "pending"},
            ]
        },
    }

    def execute(self, todos: List[Dict[str, Any]] = None, **kwargs) -> ToolResult:
        try:
            normalized = normalize_todos(todos if todos is not None else [])
            completed = sum(1 for t in normalized if t["status"] == "completed")
            in_progress = sum(1 for t in normalized if t["status"] == "in_progress")
            return ToolResult(
                success=True,
                output={
                    "todos": normalized,
                    "total": len(normalized),
                    "completed": completed,
                    "in_progress": in_progress,
                },
                metadata={"todos": normalized},
            )
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))
