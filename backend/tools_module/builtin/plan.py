from tools_module.base import BaseTool, ToolResult
from tools_module.permissions import ToolCategory
from tools_module.registry import register_tool


@register_tool
class ExitPlanModeTool(BaseTool):
    name = "exit_plan_mode"
    description = (
        "Presents your structured Markdown implementation plan to the user for review and approval. "
        "When approved, the harness switches out of Plan Mode into execution mode and resumes automatically."
    )
    category = ToolCategory.READ

    parameters = {
        "type": "object",
        "properties": {
            "title": {
                "type": "string",
                "description": "Concise title for the implementation plan.",
            },
            "plan": {
                "type": "string",
                "description": "Complete, clear Markdown implementation plan (files to change, approach, verification).",
            },
            "recommended_mode": {
                "type": "string",
                "description": "Suggested execution mode after approval: 'accept_edits' (default), 'manual', or 'bypass_permissions'.",
            },
        },
        "required": ["plan"],
    }

    example_call = {
        "tool": "exit_plan_mode",
        "params": {
            "title": "Add JWT Authentication",
            "plan": "## Approach\n1. Add token service in `auth.py`\n2. Protect routes\n## Verification\n- Run `pytest tests/test_auth.py`",
            "recommended_mode": "accept_edits",
        },
    }

    def execute(
        self,
        plan: str = "",
        title: str = "Implementation Plan",
        recommended_mode: str = "accept_edits",
        **kwargs,
    ) -> ToolResult:
        clean_plan = (plan or "").strip()
        if not clean_plan:
            return ToolResult(success=False, error="'plan' content cannot be empty.")

        clean_title = (title or "Implementation Plan").strip()[:160]
        rec_mode = (recommended_mode or "accept_edits").strip().lower()
        if rec_mode not in ("accept_edits", "manual", "bypass_permissions"):
            rec_mode = "accept_edits"

        return ToolResult(
            success=True,
            output={
                "title": clean_title,
                "plan": clean_plan,
                "recommended_mode": rec_mode,
                "awaiting_plan_approval": True,
            },
            metadata={
                "plan_review": True,
                "title": clean_title,
                "plan": clean_plan,
                "recommended_mode": rec_mode,
            },
        )
