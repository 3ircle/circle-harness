import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from tools_module.path_utils import resolve_within_workspace


IGNORED_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".mypy_cache",
    ".pytest_cache",
    ".next",
    ".nuxt",
    ".cache",
    "dist",
    "build",
    "release",
    "target",
    ".idea",
    ".vscode",
    ".circle_browser",
}

MAX_MENTION_FILE_CHARS = 12_000
MAX_TOTAL_MENTIONS_CHARS = 36_000
MAX_SCAN_FILES = 4000

# Matches @path/to/file or @"path with spaces" preceded by start-of-string or whitespace/bracket (avoids emails!)
_MENTION_RE = re.compile(r'(?:^|(?<=[\s(\[{]))@(?:"([^"\n]+)"|([A-Za-z0-9_.\-/\\]+))')


BUILTIN_COMMANDS: List[Dict[str, Any]] = [
    {
        "name": "compact",
        "kind": "builtin",
        "action": "compact",
        "source": "built-in",
        "description": "فشرده‌سازی مکالمه و شروع چت تازه با حفظ خلاصه مهندسی کامل",
        "argument_hint": "[تمرکز اختیاری]",
    },
    {
        "name": "init",
        "kind": "builtin",
        "action": "prompt",
        "source": "built-in",
        "description": "تحلیل ریپازیتوری و ساخت خودکار فایل حافظه پروژه CIRCLE.md",
        "argument_hint": "",
        "template": (
            "Analyze this repository thoroughly (project structure, tech stack, build/test commands, "
            "coding conventions, architecture, and key entry points) using read-only tools, and then "
            "create a concise, high-signal `CIRCLE.md` file in the project root so future sessions "
            "immediately understand how to work effectively in this codebase."
            "{extra_args}"
        ),
    },
    {
        "name": "plan",
        "kind": "builtin",
        "action": "plan",
        "source": "built-in",
        "description": "تغییر به Plan Mode (بررسی کد و ارائه پلن تاییدپذیر قبل از ادیت)",
        "argument_hint": "[توضیح تسک]",
    },
    {
        "name": "review",
        "kind": "builtin",
        "action": "prompt",
        "source": "built-in",
        "description": "بررسی تغییرات فعلی Git (diff) برای کشف باگ، ریسک امنیتی و بهبودها",
        "argument_hint": "[مسیر یا محدوده اختیاری]",
        "template": (
            "Perform a thorough, senior-level code review of the current workspace changes. "
            "Run `git status` and `git diff` (or inspect the requested scope), check for bugs, "
            "regressions, security issues, missing edge cases, and test coverage, and report "
            "actionable findings prioritized by severity."
            "{extra_args}"
        ),
    },
    {
        "name": "memory",
        "kind": "builtin",
        "action": "memory",
        "source": "built-in",
        "description": "باز کردن پنجره مدیریت حافظه پروژه (CIRCLE.md و Auto-Memory)",
        "argument_hint": "",
    },
    {
        "name": "todos",
        "kind": "builtin",
        "action": "todos",
        "source": "built-in",
        "description": "نمایش یا مخفی کردن چک‌لیست تسک‌های زنده این سشن",
        "argument_hint": "",
    },
    {
        "name": "clear",
        "kind": "builtin",
        "action": "clear",
        "source": "built-in",
        "description": "پاک کردن تاریخچه فعلی و شروع یک چت تازه در همین پروژه",
        "argument_hint": "",
    },
]


def _parse_frontmatter(raw: str) -> Tuple[Dict[str, str], str]:
    text = raw or ""
    if not text.startswith("---"):
        return {}, text.strip()
    lines = text.splitlines()
    end_idx = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end_idx = i
            break
    if end_idx is None:
        return {}, text.strip()

    meta: Dict[str, str] = {}
    for line in lines[1:end_idx]:
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    body = "\n".join(lines[end_idx + 1 :]).strip()
    return meta, body


def _discover_markdown_commands(project_path: str = "") -> List[Dict[str, Any]]:
    """
    Discovers custom slash commands from:
      - <project>/.circle/commands/*.md
      - <project>/.claude/commands/*.md
      - ~/.circle/commands/*.md
      - ~/.claude/commands/*.md
    """
    search_roots: List[Tuple[str, Path]] = []
    if project_path and os.path.isdir(project_path):
        root = Path(project_path).resolve()
        search_roots.append(("project", root / ".circle" / "commands"))
        search_roots.append(("project", root / ".claude" / "commands"))
    home = Path.home()
    search_roots.append(("global", home / ".circle" / "commands"))
    search_roots.append(("global", home / ".claude" / "commands"))

    seen_names = set()
    items: List[Dict[str, Any]] = []

    for source, folder in search_roots:
        if not folder.is_dir():
            continue
        for md in sorted(folder.rglob("*.md")):
            try:
                rel = md.relative_to(folder).with_suffix("")
                default_name = ":".join(rel.parts).lower()
                raw = md.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            meta, body = _parse_frontmatter(raw)
            name = (meta.get("name") or default_name).strip().lstrip("/").lower()
            if not name or name in seen_names:
                continue
            seen_names.add(name)
            first_line = body.splitlines()[0].lstrip("# ").strip()[:120] if body else ""
            items.append(
                {
                    "name": name,
                    "kind": "command",
                    "action": "prompt",
                    "source": source,
                    "description": meta.get("description") or first_line or f"Custom command from {md.name}",
                    "argument_hint": meta.get("argument-hint") or meta.get("argument_hint") or "",
                    "file_path": str(md),
                    "template": body,
                }
            )
    return items


def discover_skills(project_path: str = "") -> List[Dict[str, Any]]:
    """
    Discovers reusable Skills (`SKILL.md`) from:
      - <project>/.circle/skills/*/SKILL.md
      - <project>/.claude/skills/*/SKILL.md
      - ~/.circle/skills/*/SKILL.md
      - ~/.claude/skills/*/SKILL.md
    """
    search_roots: List[Tuple[str, Path]] = []
    if project_path and os.path.isdir(project_path):
        root = Path(project_path).resolve()
        search_roots.append(("project", root / ".circle" / "skills"))
        search_roots.append(("project", root / ".claude" / "skills"))
    home = Path.home()
    search_roots.append(("global", home / ".circle" / "skills"))
    search_roots.append(("global", home / ".claude" / "skills"))

    seen_names = set()
    skills: List[Dict[str, Any]] = []

    for source, folder in search_roots:
        if not folder.is_dir():
            continue
        for skill_file in sorted(folder.glob("*/SKILL.md")):
            try:
                raw = skill_file.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            meta, body = _parse_frontmatter(raw)
            name = (meta.get("name") or skill_file.parent.name).strip().lstrip("/").lower()
            if not name or name in seen_names:
                continue
            seen_names.add(name)
            first_line = body.splitlines()[0].lstrip("# ").strip()[:120] if body else ""
            skills.append(
                {
                    "name": name,
                    "kind": "skill",
                    "action": "prompt",
                    "source": source,
                    "description": meta.get("description") or first_line or f"Skill: {name}",
                    "argument_hint": meta.get("argument-hint") or meta.get("argument_hint") or "",
                    "file_path": str(skill_file),
                    "template": body,
                }
            )
    return skills


def list_all_commands(project_path: str = "", include_template: bool = False) -> List[Dict[str, Any]]:
    """
    Returns unified list of built-in commands, custom markdown commands, and skills.
    """
    combined: List[Dict[str, Any]] = []
    seen = set()

    for cmd in BUILTIN_COMMANDS:
        entry = dict(cmd)
        if not include_template:
            entry.pop("template", None)
        combined.append(entry)
        seen.add(entry["name"])

    for cmd in _discover_markdown_commands(project_path):
        if cmd["name"] in seen:
            continue
        seen.add(cmd["name"])
        entry = dict(cmd)
        if not include_template:
            entry.pop("template", None)
        combined.append(entry)

    for skill in discover_skills(project_path):
        if skill["name"] in seen:
            continue
        seen.add(skill["name"])
        entry = dict(skill)
        if not include_template:
            entry.pop("template", None)
        combined.append(entry)

    return combined


def expand_slash_command(
    command_name: str,
    arguments: str = "",
    project_path: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Resolves a slash command or skill by name and expands its prompt template with user arguments.
    Supports `$ARGUMENTS` placeholder substitution.
    """
    clean_name = (command_name or "").strip().lstrip("/").lower()
    if not clean_name:
        return None

    all_cmds = list_all_commands(project_path=project_path, include_template=True)
    match = next((c for c in all_cmds if c["name"] == clean_name), None)
    if not match:
        return None

    args_clean = (arguments or "").strip()
    template = match.get("template") or ""

    if match["action"] != "prompt" or not template:
        return {
            "name": match["name"],
            "kind": match["kind"],
            "action": match["action"],
            "source": match["source"],
            "arguments": args_clean,
            "expanded_prompt": args_clean,
        }

    if "{extra_args}" in template:
        extra = f"\n\nAdditional user focus:\n{args_clean}" if args_clean else ""
        expanded = template.replace("{extra_args}", extra)
    elif "$ARGUMENTS" in template:
        expanded = template.replace("$ARGUMENTS", args_clean)
    elif args_clean:
        if match["kind"] == "skill":
            expanded = (
                f"Apply the `{match['name']}` skill instructions below to fulfill the user's request.\n\n"
                f"## Skill Instructions (`{match['name']}`)\n{template}\n\n"
                f"## User Request\n{args_clean}"
            )
        else:
            expanded = f"{template}\n\nUser arguments:\n{args_clean}"
    else:
        if match["kind"] == "skill":
            expanded = (
                f"Apply the `{match['name']}` skill instructions below.\n\n"
                f"## Skill Instructions (`{match['name']}`)\n{template}"
            )
        else:
            expanded = template

    return {
        "name": match["name"],
        "kind": match["kind"],
        "action": match["action"],
        "source": match["source"],
        "arguments": args_clean,
        "expanded_prompt": expanded.strip(),
    }


def build_skills_prompt_section(project_path: str = "") -> str:
    """
    Summarizes discovered project & global Skills for the system prompt so the agent
    knows what reusable skills exist and can read them with `read_file` when relevant.
    """
    skills = discover_skills(project_path)
    if not skills:
        return ""
    lines = [
        "## AVAILABLE SKILLS",
        "The following reusable skills are available. When a user task matches a skill, inspect its `SKILL.md` (or follow its instructions if invoked via `/<skill>`):",
    ]
    for sk in skills[:30]:
        lines.append(f"- `/{sk['name']}` ({sk['source']}): {sk['description']} — `{sk['file_path']}`")
    return "\n".join(lines)


def list_workspace_files(project_path: str, query: str = "", limit: int = 50) -> List[Dict[str, Any]]:
    """
    Lists workspace files and directories matching an optional query for `@file` autocomplete.
    """
    if not project_path or not os.path.isdir(project_path):
        return []

    root = os.path.realpath(os.path.abspath(project_path))
    q = (query or "").strip().lower().replace("\\", "/")
    safe_limit = max(1, min(int(limit or 50), 200))

    collected: List[Tuple[int, str, str]] = []  # (score, rel_path, entry_type)
    scanned = 0

    for dirpath, dirnames, filenames in os.walk(root):
        # Prune ignored directories in-place
        dirnames[:] = [
            d
            for d in sorted(dirnames)
            if d not in IGNORED_DIRS and not (d == "worktrees" and os.path.basename(dirpath) == ".circle")
        ]

        rel_dir = os.path.relpath(dirpath, root).replace("\\", "/")
        if rel_dir != ".":
            score = _match_score(rel_dir, os.path.basename(dirpath), q)
            if score is not None:
                collected.append((score + 1, rel_dir + "/", "dir"))
            scanned += 1
            if scanned >= MAX_SCAN_FILES:
                break

        for fname in sorted(filenames):
            rel_file = fname if rel_dir == "." else f"{rel_dir}/{fname}"
            score = _match_score(rel_file, fname, q)
            if score is not None:
                collected.append((score, rel_file, "file"))
            scanned += 1
            if scanned >= MAX_SCAN_FILES:
                break

        if scanned >= MAX_SCAN_FILES:
            break

    collected.sort(key=lambda item: (item[0], len(item[1]), item[1].lower()))
    return [
        {
            "path": rel_path,
            "name": os.path.basename(rel_path.rstrip("/")) or rel_path,
            "type": etype,
        }
        for _, rel_path, etype in collected[:safe_limit]
    ]


def _match_score(rel_path: str, basename: str, query_lower: str) -> Optional[int]:
    if not query_lower:
        return 10
    p_low = rel_path.lower()
    b_low = basename.lower()
    if b_low == query_lower or p_low == query_lower:
        return 0
    if b_low.startswith(query_lower):
        return 1
    if p_low.startswith(query_lower):
        return 2
    if query_lower in b_low:
        return 3
    if query_lower in p_low:
        return 4
    # Subsequence fuzzy match on relative path
    it = iter(p_low)
    if all(ch in it for ch in query_lower):
        return 6
    return None


def resolve_file_mentions(text: str, project_path: str) -> Tuple[str, List[Dict[str, Any]]]:
    """
    Finds `@relative/path` mentions in a user message, validates each strictly inside `project_path`,
    reads concise file contents or directory listings, and appends structured context blocks.
    Returns `(augmented_text, resolved_mentions_list)`.
    """
    if not text or not project_path or not os.path.isdir(project_path):
        return text, []

    raw_matches = []
    for m in _MENTION_RE.finditer(text):
        candidate = (m.group(1) or m.group(2) or "").strip()
        # Strip trailing punctuation that commonly follows inline mentions
        candidate = candidate.rstrip(".,;:!?")
        if candidate:
            raw_matches.append(candidate)

    if not raw_matches:
        return text, []

    seen = set()
    resolved_items: List[Dict[str, Any]] = []
    blocks: List[str] = []
    total_chars = 0

    for rel_raw in raw_matches:
        norm_key = rel_raw.replace("\\", "/").rstrip("/")
        if not norm_key or norm_key in seen:
            continue

        try:
            abs_target = resolve_within_workspace(rel_raw, project_path)
        except ValueError:
            continue

        if not os.path.exists(abs_target):
            continue

        seen.add(norm_key)

        if os.path.isdir(abs_target):
            try:
                entries = sorted(
                    e for e in os.listdir(abs_target) if e not in IGNORED_DIRS
                )[:80]
                listing = "\n".join(
                    f"- {e}/" if os.path.isdir(os.path.join(abs_target, e)) else f"- {e}"
                    for e in entries
                )
            except OSError:
                continue
            block = f"### Referenced Directory: `{norm_key}/`\n```\n{listing or '(empty)'}\n```"
            if total_chars + len(block) <= MAX_TOTAL_MENTIONS_CHARS:
                blocks.append(block)
                total_chars += len(block)
            resolved_items.append({"path": norm_key + "/", "type": "dir", "chars": len(listing)})
        elif os.path.isfile(abs_target):
            try:
                with open(abs_target, "rb") as fb:
                    sample = fb.read(1024)
                if b"\x00" in sample:
                    blocks.append(f"### Referenced File: `{norm_key}`\n(Binary file — skipped inline text preview)")
                    resolved_items.append({"path": norm_key, "type": "binary", "chars": 0})
                    continue

                with open(abs_target, "r", encoding="utf-8", errors="replace") as f:
                    content = f.read(MAX_MENTION_FILE_CHARS + 1)
            except OSError:
                continue

            truncated = len(content) > MAX_MENTION_FILE_CHARS
            if truncated:
                content = content[:MAX_MENTION_FILE_CHARS] + "\n... (file truncated; use read_file with offset/limit for more)"

            remaining = MAX_TOTAL_MENTIONS_CHARS - total_chars
            if remaining <= 200:
                resolved_items.append({"path": norm_key, "type": "file", "chars": 0, "truncated": True})
                continue
            if len(content) > remaining:
                content = content[:remaining] + "\n... (total mention budget reached)"
                truncated = True

            ext = os.path.splitext(norm_key)[1].lstrip(".")
            block = f"### Referenced File: `{norm_key}`\n```{ext}\n{content}\n```"
            blocks.append(block)
            total_chars += len(block)
            resolved_items.append(
                {
                    "path": norm_key,
                    "type": "file",
                    "chars": len(content),
                    "truncated": truncated,
                }
            )

    if not blocks:
        return text, []

    augmented = (
        f"{text}\n\n"
        f"---\n"
        f"## ATTACHED @MENTION CONTEXT\n"
        + "\n\n".join(blocks)
    )
    return augmented, resolved_items
