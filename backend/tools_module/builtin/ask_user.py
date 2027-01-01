from typing import Any, Dict, List

from tools_module.base import BaseTool, ToolResult
from tools_module.permissions import ToolCategory
from tools_module.registry import register_tool


def normalize_questions(raw_questions: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw_questions, list) or not raw_questions:
        raise ValueError("'questions' must be a non-empty list of question objects.")

    normalized: List[Dict[str, Any]] = []
    for idx, q in enumerate(raw_questions[:6]):
        if not isinstance(q, dict):
            continue
        q_text = str(q.get("question") or "").strip()
        if not q_text:
            continue
        raw_opts = q.get("options") or []
        options: List[Dict[str, str]] = []
        if isinstance(raw_opts, list):
            for opt in raw_opts[:8]:
                if isinstance(opt, str):
                    lbl = opt.strip()
                    if lbl:
                        options.append({"label": lbl, "description": ""})
                elif isinstance(opt, dict):
                    lbl = str(opt.get("label") or opt.get("title") or "").strip()
                    if lbl:
                        options.append(
                            {
                                "label": lbl,
                                "description": str(opt.get("description") or "").strip(),
                            }
                        )
        normalized.append(
            {
                "id": str(q.get("id") or f"q_{idx + 1}"),
                "header": str(q.get("header") or "").strip()[:40],
                "question": q_text,
                "multi_select": bool(q.get("multi_select") or q.get("is_multi_select") or False),
                "options": options,
            }
        )

    if not normalized:
        raise ValueError("At least one valid question with non-empty 'question' text is required.")
    return normalized


@register_tool
class AskUserQuestionTool(BaseTool):
    name = "ask_user_question"
    description = (
        "Pauses execution to ask the user 1-4 concise structured multiple-choice questions in an interactive UI card "
        "(with an automatic free-text 'Other' option). Use when requirements or design choices are ambiguous."
    )
    category = ToolCategory.READ

    parameters = {
        "type": "object",
        "properties": {
            "questions": {
                "type": "array",
                "description": (
                    "List of questions: [{header, question, multi_select?, "
                    "options: [{label, description?}]}]."
                ),
            }
        },
        "required": ["questions"],
    }

    example_call = {
        "tool": "ask_user_question",
        "params": {
            "questions": [
                {
                    "header": "Database",
                    "question": "Which storage engine should be used for session caching?",
                    "multi_select": False,
                    "options": [
                        {"label": "SQLite (Recommended)", "description": "Zero external services required"},
                        {"label": "Redis", "description": "Best for multi-worker deployments"},
                    ],
                }
            ]
        },
    }

    def execute(self, questions: List[Dict[str, Any]] = None, **kwargs) -> ToolResult:
        try:
            normalized = normalize_questions(questions)
            return ToolResult(
                success=True,
                output={"questions": normalized, "awaiting_user_response": True},
                metadata={"interactive_question": True, "questions": normalized},
            )
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))
