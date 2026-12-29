import difflib
import os
from typing import Optional


def compute_tool_diff_preview(tool_name: str, params: dict, max_chars: int = 12000) -> Optional[str]:
    """
    Generates a clean unified diff preview for file-modifying tools (`edit_file`, `write_file`)
    BEFORE execution so the desktop UI can display a real visual diff in approval cards & timelines.
    """
    if tool_name not in ("edit_file", "write_file") or not isinstance(params, dict):
        return None

    file_path = params.get("file_path")
    if not file_path or not isinstance(file_path, str):
        return None

    display_name = os.path.basename(file_path) or file_path

    if tool_name == "edit_file":
        old_str = params.get("old_string", "")
        new_str = params.get("new_string", "")
        replace_all = bool(params.get("replace_all", False))
        if not old_str or not os.path.isfile(file_path):
            return None
        try:
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                before = f.read()
        except OSError:
            return None
        if old_str not in before:
            return None
        after = before.replace(old_str, new_str) if replace_all else before.replace(old_str, new_str, 1)
    else:  # write_file
        after = str(params.get("content", ""))
        before = ""
        if os.path.isfile(file_path):
            try:
                with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                    before = f.read()
            except OSError:
                before = ""

    diff_lines = list(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile=f"a/{display_name}",
            tofile=f"b/{display_name}",
            n=3,
        )
    )
    if not diff_lines:
        return None

    diff_text = "".join(diff_lines)
    if len(diff_text) > max_chars:
        diff_text = diff_text[:max_chars] + "\n... (diff preview truncated)"
    return diff_text
