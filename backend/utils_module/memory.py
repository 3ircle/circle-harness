import hashlib
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from django.conf import settings


MAX_INSTRUCTION_FILE_CHARS = 12_000
MAX_TOTAL_INSTRUCTIONS_CHARS = 24_000
MAX_MEMORY_ENTRY_CHARS = 8_000
MAX_MEMORY_PROMPT_CHARS = 8_000

VALID_MEMORY_TYPES = ("user", "feedback", "project", "reference", "general")

_SAFE_KEY_RE = re.compile(r"[^a-zA-Z0-9_\-]+")


def _memories_root() -> Path:
    data_dir = Path(getattr(settings, "DATA_DIR", settings.BASE_DIR)).resolve()
    root = data_dir / "memories"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _project_memory_slug(project_path: str) -> str:
    if not project_path:
        return "_global"
    norm = os.path.normcase(os.path.realpath(os.path.abspath(os.path.normpath(project_path))))
    base = os.path.basename(norm.rstrip("\\/")) or "project"
    safe_base = _SAFE_KEY_RE.sub("_", base).strip("_")[:32] or "project"
    digest = hashlib.sha256(norm.encode("utf-8")).hexdigest()[:12]
    return f"{safe_base}_{digest}"


def get_memory_dir(project_path: str = "", scope: str = "project") -> Path:
    """
    Returns the managed Auto-Memory directory for either the given project or global scope.
    Always stays strictly under `<DATA_DIR>/memories/`.
    """
    root = _memories_root()
    slug = "_global" if (scope == "global" or not project_path) else _project_memory_slug(project_path)
    target = (root / slug).resolve()
    target.mkdir(parents=True, exist_ok=True)
    return target


def sanitize_memory_key(key: str) -> str:
    cleaned = str(key or "").strip().lower()
    cleaned = cleaned[:-3] if cleaned.endswith(".md") else cleaned
    cleaned = _SAFE_KEY_RE.sub("_", cleaned).strip("_-")
    if not cleaned:
        raise ValueError("Memory key must contain alphanumeric characters.")
    if cleaned.lower() == "memory":
        cleaned = "general_notes"
    return cleaned[:64]


def _parse_frontmatter(raw: str) -> tuple[Dict[str, str], str]:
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


def _rebuild_memory_index(mem_dir: Path) -> None:
    entries = []
    for f in sorted(mem_dir.glob("*.md")):
        if f.name.upper() == "MEMORY.MD":
            continue
        try:
            raw = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        meta, body = _parse_frontmatter(raw)
        title = meta.get("title") or f.stem.replace("_", " ")
        mtype = meta.get("type") or "general"
        desc = meta.get("description") or (body.splitlines()[0][:120] if body else "")
        entries.append((f.name, title, mtype, desc))

    index_path = mem_dir / "MEMORY.md"
    if not entries:
        if index_path.exists():
            try:
                index_path.unlink()
            except OSError:
                pass
        return

    lines = ["# Auto-Memory Index", ""]
    for fname, title, mtype, desc in entries:
        suffix = f" — {desc}" if desc else ""
        lines.append(f"- [{title}]({fname}) (`{mtype}`){suffix}")
    index_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def list_memory_entries(project_path: str = "", scope: str = "all") -> List[Dict[str, Any]]:
    """
    Lists stored Auto-Memory entries.
    scope: 'project' | 'global' | 'all'
    """
    scopes: List[str] = []
    if scope == "global":
        scopes = ["global"]
    elif scope == "project":
        scopes = ["project"] if project_path else ["global"]
    else:
        scopes = ["project", "global"] if project_path else ["global"]

    results: List[Dict[str, Any]] = []
    for sc in scopes:
        mem_dir = get_memory_dir(project_path if sc == "project" else "", scope=sc)
        for f in sorted(mem_dir.glob("*.md")):
            if f.name.upper() == "MEMORY.MD":
                continue
            try:
                raw = f.read_text(encoding="utf-8", errors="replace")
                stat = f.stat()
            except OSError:
                continue
            meta, body = _parse_frontmatter(raw)
            results.append(
                {
                    "key": f.stem,
                    "scope": sc,
                    "title": meta.get("title") or f.stem.replace("_", " "),
                    "type": meta.get("type") or "general",
                    "description": meta.get("description") or "",
                    "content": body,
                    "updated_at": meta.get("updated_at")
                    or datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                    "file_path": str(f),
                }
            )
    return results


def read_memory_entry(key: str, project_path: str = "", scope: str = "project") -> Optional[Dict[str, Any]]:
    safe_key = sanitize_memory_key(key)
    scopes = [scope] if scope in ("project", "global") else (["project", "global"] if project_path else ["global"])
    for sc in scopes:
        if sc == "project" and not project_path:
            continue
        mem_dir = get_memory_dir(project_path if sc == "project" else "", scope=sc)
        target = mem_dir / f"{safe_key}.md"
        if target.is_file():
            raw = target.read_text(encoding="utf-8", errors="replace")
            meta, body = _parse_frontmatter(raw)
            return {
                "key": safe_key,
                "scope": sc,
                "title": meta.get("title") or safe_key.replace("_", " "),
                "type": meta.get("type") or "general",
                "description": meta.get("description") or "",
                "content": body,
                "updated_at": meta.get("updated_at") or "",
                "file_path": str(target),
            }
    return None


def write_memory_entry(
    *,
    key: str,
    content: str,
    title: str = "",
    memory_type: str = "project",
    description: str = "",
    project_path: str = "",
    scope: str = "project",
) -> Dict[str, Any]:
    safe_key = sanitize_memory_key(key)
    norm_scope = "global" if (scope == "global" or not project_path) else "project"
    norm_type = memory_type if memory_type in VALID_MEMORY_TYPES else "general"
    clean_content = (content or "").strip()
    if not clean_content:
        raise ValueError("Memory content cannot be empty.")
    if len(clean_content) > MAX_MEMORY_ENTRY_CHARS:
        clean_content = clean_content[:MAX_MEMORY_ENTRY_CHARS] + "\n... (truncated)"

    clean_title = (title or safe_key.replace("_", " ")).strip().replace("\n", " ")[:120]
    clean_desc = (description or clean_content.splitlines()[0][:140]).strip().replace("\n", " ")
    now_iso = datetime.now(timezone.utc).isoformat()

    mem_dir = get_memory_dir(project_path if norm_scope == "project" else "", scope=norm_scope)
    target = mem_dir / f"{safe_key}.md"

    frontmatter = (
        "---\n"
        f"title: {clean_title}\n"
        f"type: {norm_type}\n"
        f"description: {clean_desc}\n"
        f"updated_at: {now_iso}\n"
        "---\n\n"
    )
    target.write_text(frontmatter + clean_content + "\n", encoding="utf-8")
    _rebuild_memory_index(mem_dir)

    return {
        "key": safe_key,
        "scope": norm_scope,
        "title": clean_title,
        "type": norm_type,
        "description": clean_desc,
        "content": clean_content,
        "updated_at": now_iso,
        "file_path": str(target),
    }


def delete_memory_entry(key: str, project_path: str = "", scope: str = "project") -> bool:
    safe_key = sanitize_memory_key(key)
    norm_scope = "global" if (scope == "global" or not project_path) else "project"
    mem_dir = get_memory_dir(project_path if norm_scope == "project" else "", scope=norm_scope)
    target = mem_dir / f"{safe_key}.md"
    if target.is_file():
        target.unlink()
        _rebuild_memory_index(mem_dir)
        return True
    return False


def discover_project_instructions(project_path: str = "") -> List[Dict[str, str]]:
    """
    Discovers global and project-level instruction files (equivalent to CLAUDE.md):
      1. Global: ~/.circle/CIRCLE.md, ~/.claude/CLAUDE.md
      2. Project root: CIRCLE.md, CLAUDE.md, .circle/CIRCLE.md, .claude/CLAUDE.md
      3. Project rules: .circle/rules/*.md, .claude/rules/*.md
    """
    candidates: List[tuple[str, Path]] = []

    home = Path.home()
    candidates.append(("global", home / ".circle" / "CIRCLE.md"))
    candidates.append(("global", home / ".claude" / "CLAUDE.md"))

    if project_path and os.path.isdir(project_path):
        root = Path(project_path).resolve()
        candidates.append(("project", root / "CIRCLE.md"))
        candidates.append(("project", root / "CLAUDE.md"))
        candidates.append(("project", root / ".circle" / "CIRCLE.md"))
        candidates.append(("project", root / ".claude" / "CLAUDE.md"))

        for rules_dir in (root / ".circle" / "rules", root / ".claude" / "rules"):
            if rules_dir.is_dir():
                for rf in sorted(rules_dir.glob("*.md")):
                    candidates.append(("rule", rf))

    seen_real = set()
    found: List[Dict[str, str]] = []
    total_chars = 0

    for source_kind, path in candidates:
        if not path.is_file():
            continue
        try:
            real_key = os.path.normcase(str(path.resolve()))
        except OSError:
            real_key = str(path)
        if real_key in seen_real:
            continue
        seen_real.add(real_key)

        try:
            raw = path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue
        if not raw:
            continue

        if len(raw) > MAX_INSTRUCTION_FILE_CHARS:
            raw = raw[:MAX_INSTRUCTION_FILE_CHARS] + "\n... (instruction file truncated)"

        if total_chars + len(raw) > MAX_TOTAL_INSTRUCTIONS_CHARS:
            remaining = MAX_TOTAL_INSTRUCTIONS_CHARS - total_chars
            if remaining <= 200:
                break
            raw = raw[:remaining] + "\n... (total instructions truncated)"

        total_chars += len(raw)

        label = path.name
        if project_path and os.path.isdir(project_path):
            try:
                label = str(path.resolve().relative_to(Path(project_path).resolve())).replace("\\", "/")
            except ValueError:
                label = str(path)

        found.append(
            {
                "source": source_kind,
                "label": label,
                "path": str(path),
                "content": raw,
            }
        )

    return found


def build_memory_prompt_section(project_path: str = "") -> str:
    """
    Compiles discovered project instructions (CIRCLE.md / CLAUDE.md / rules) and
    persistent Auto-Memory entries into a clean Markdown block for the system prompt.
    """
    sections: List[str] = []

    instructions = discover_project_instructions(project_path)
    if instructions:
        inst_lines = ["## PROJECT & USER INSTRUCTIONS (CIRCLE.md / CLAUDE.md)"]
        for item in instructions:
            inst_lines.append(f"### [{item['source']}] `{item['label']}`")
            inst_lines.append(item["content"])
            inst_lines.append("")
        sections.append("\n".join(inst_lines).strip())

    memories = list_memory_entries(project_path=project_path, scope="all")
    if memories:
        mem_lines = [
            "## PERSISTENT AUTO-MEMORY",
            "The following durable memories were saved across sessions. Use `memory_read` to inspect full entries or `memory_write` to save new durable preferences, architectural decisions, or project conventions.",
            "",
        ]
        used_chars = 0
        for entry in memories:
            snippet = entry["content"]
            if len(snippet) > 600:
                snippet = snippet[:600] + "..."
            block = (
                f"### [{entry['scope']}/{entry['type']}] `{entry['key']}` — {entry['title']}\n"
                f"{snippet}\n"
            )
            if used_chars + len(block) > MAX_MEMORY_PROMPT_CHARS:
                mem_lines.append(
                    f"- `{entry['key']}` ({entry['scope']}/{entry['type']}): {entry['description']} (use `memory_read` for full text)"
                )
            else:
                mem_lines.append(block)
                used_chars += len(block)
        sections.append("\n".join(mem_lines).strip())

    return "\n\n---\n\n".join(sections)


def get_memory_snapshot(project_path: str = "") -> Dict[str, Any]:
    """Returns full structured snapshot for the Memory Inspector UI / API."""
    instructions = discover_project_instructions(project_path)
    entries = list_memory_entries(project_path=project_path, scope="all")
    return {
        "project_path": project_path,
        "instructions": instructions,
        "entries": entries,
    }
