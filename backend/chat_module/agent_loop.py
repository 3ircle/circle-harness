import json
import math
import os
import random
import secrets
import threading
import time
from typing import Any, Dict, Generator, List, Optional, Tuple

from providers_module.base import Attachment
from providers_module.manager import ProviderManager
from tools_module import PermissionManager, PermissionMode, ToolRegistry
from tools_module.builtin.ask_user import normalize_questions
from tools_module.diff_utils import compute_tool_diff_preview
from tools_module.parser import parse_tool_calls
from tools_module.path_utils import resolve_within_workspace
from utils_module.commands import resolve_file_mentions
from utils_module.utils import build_system_prompt, get_default_environment
from utils_module.worktree import WorktreeManager

from .app_settings import (
    get_default_max_steps,
    get_message_delay_seconds,
    get_random_jitter_seconds,
)
from .models import ChatMessage, ChatSession


class PendingInteractionStore:
    """
    In-memory store for single-use server tickets for interactive agent pauses
    (`ask_user_question` and `exit_plan_mode`).
    """

    TTL_SECONDS = 900
    _lock = threading.Lock()
    _items: Dict[str, Dict[str, Any]] = {}

    @classmethod
    def _prune_locked(cls) -> None:
        now = time.time()
        expired = [k for k, v in cls._items.items() if now - v["created_at"] > cls.TTL_SECONDS]
        for k in expired:
            cls._items.pop(k, None)

    @classmethod
    def create(
        cls,
        *,
        kind: str,
        session_id: str,
        tool: str,
        payload: Dict[str, Any],
        project_path: str = "",
    ) -> str:
        token = secrets.token_urlsafe(24)
        with cls._lock:
            cls._prune_locked()
            cls._items[token] = {
                "kind": kind,
                "session_id": session_id or "",
                "tool": tool,
                "payload": dict(payload or {}),
                "project_path": project_path or "",
                "created_at": time.time(),
            }
        return token

    @classmethod
    def consume(cls, token: str, session_id: str = "", expected_kind: Optional[str] = None) -> Optional[Dict[str, Any]]:
        if not token or not isinstance(token, str):
            return None
        with cls._lock:
            cls._prune_locked()
            entry = cls._items.pop(token, None)
        if not entry:
            return None
        if expected_kind and entry.get("kind") != expected_kind:
            return None
        if entry["session_id"] and session_id and entry["session_id"] != session_id:
            return None
        return entry


def _safe_permission_mode(mode_val: str) -> PermissionMode:
    try:
        return PermissionMode(mode_val)
    except ValueError:
        return PermissionMode.MANUAL


def resolve_workspace_tool_params(tool_name: str, params: dict, project_path: str) -> dict:
    """
    Confines every filesystem and shell tool parameter strictly inside `project_path`.
    Raises ValueError if any path attempts to escape the workspace.
    """
    resolved = dict(params or {})
    if not project_path:
        return resolved

    if tool_name == "bash":
        cwd = resolved.get("cwd")
        resolved["cwd"] = resolve_within_workspace(cwd or ".", project_path)
    elif tool_name in ("list_dir", "grep_search", "glob_files"):
        p = resolved.get("path", ".")
        resolved["path"] = resolve_within_workspace(p or ".", project_path)
    elif tool_name in ("read_file", "write_file", "edit_file"):
        fp = resolved.get("file_path")
        if fp:
            resolved["file_path"] = resolve_within_workspace(fp, project_path)

    return resolved


def _sanitize_params_for_ui(params: dict) -> dict:
    return {k: v for k, v in (params or {}).items() if not str(k).startswith("_")}


def format_tool_result_block(tool_name: str, result_dict: dict) -> str:
    payload = {
        "tool_result": {
            "tool": tool_name,
            "success": bool(result_dict.get("success", False)),
            "output": result_dict.get("output"),
            "error": result_dict.get("error"),
        }
    }
    return "```json\n" + json.dumps(payload, indent=2, ensure_ascii=False) + "\n```"


def _rebuild_session_system_prompt(chat_session: ChatSession) -> str:
    """Rebuilds system prompt with fresh CIRCLE.md / Auto-Memory / Skills / Todos / Compacted Summary."""
    if not chat_session.project_path:
        return ""
    defaults = get_default_environment()
    prompt_params = {
        "os": chat_session.os or defaults["os"],
        "shell": chat_session.shell or defaults["shell"],
        "working_directory": chat_session.effective_path or defaults["working_directory"],
        "repository": chat_session.project_name or defaults["repository"],
        "permission_mode": chat_session.permission_mode or defaults["permission_mode"],
        "has_tools": True,
        "compacted_summary": chat_session.compacted_summary or "",
        "active_todos": chat_session.get_todos(),
    }
    rebuilt = build_system_prompt(prompt_params)
    chat_session.system_prompt = rebuilt
    chat_session.save(update_fields=["system_prompt", "updated_at"])
    return rebuilt


def _get_worktree_summary(session: Optional[ChatSession]) -> Optional[Dict[str, Any]]:
    if not session or not session.is_worktree_enabled or not session.project_path:
        return None
    try:
        mgr = WorktreeManager(
            session.project_path,
            session.session_id,
            base_ref=session.base_ref,
            worktree_path=session.worktree_path or None,
            branch_name=session.worktree_branch or None,
        )
        return mgr.get_status()
    except Exception:
        return None


def _build_compaction_prompt(instructions: str = "", transcript_fallback: str = "") -> str:
    focus_line = f"\nAdditional user compaction focus: {instructions.strip()}\n" if instructions and instructions.strip() else ""
    base = (
        "CRITICAL SYSTEM TASK — CONTEXT COMPACTION:\n"
        "Summarize our entire conversation so far into a concise, high-density engineering handoff document "
        "so we can continue seamlessly in a brand-new conversation thread with ZERO loss of critical context.\n"
        "Do NOT call any tools in this response. Output ONLY the structured Markdown summary.\n"
        f"{focus_line}\n"
        "Include these exact sections:\n"
        "## 1. Primary Goal & User Requirements\n"
        "## 2. Completed Work & Key Files Modified\n"
        "## 3. Important Architectural Decisions & Constraints\n"
        "## 4. Errors, Findings & Current Verification Status\n"
        "## 5. Pending Tasks & Immediate Next Steps\n"
    )
    if transcript_fallback:
        base += f"\n---\nConversation Transcript to Summarize:\n{transcript_fallback}\n"
    return base


class AgentOrchestrator:
    """
    Server-driven multi-step Agent Loop bridging:
      Desktop UI <--(SSE)--> AgentOrchestrator <--> Local Tools / Worktree / DB
                                   ^
                                   |
                            ProviderManager (Playwright Browser Engine)

    Yields structured `(event_name, data_dict)` pairs suitable for SSE StreamingHttpResponse.
    """

    def __init__(
        self,
        approval_store,
        provider_manager: Optional[ProviderManager] = None,
        interaction_store=None,
    ) -> None:
        self.approval_store = approval_store
        self.interaction_store = interaction_store or PendingInteractionStore
        self.provider_manager = provider_manager or ProviderManager.get_instance()

    def _rebind_session_id_if_needed(
        self,
        chat_session: Optional[ChatSession],
        observed_provider_sid: Optional[str],
        force_rebind: bool = False,
    ) -> Tuple[Optional[ChatSession], str, bool]:
        """
        When a brand-new desktop session starts with a placeholder ID (`session_*`),
        or after `/compact` forces a fresh provider thread (`force_rebind=True`),
        rebind cleanly in SQLite so future turns navigate directly to the real conversation.
        """
        if not chat_session:
            return None, observed_provider_sid or "", False

        current_sid = chat_session.session_id
        should_rebind = (
            observed_provider_sid
            and not observed_provider_sid.startswith("session_")
            and observed_provider_sid != current_sid
            and (force_rebind or current_sid.startswith("session_"))
        )
        if should_rebind:
            conflict = ChatSession.objects.filter(session_id=observed_provider_sid).exists()
            if not conflict:
                old_sid = current_sid
                chat_session.session_id = observed_provider_sid
                chat_session.save(update_fields=["session_id", "updated_at"])
                ChatMessage.objects.filter(session=chat_session, session_slug=old_sid).update(
                    session_slug=observed_provider_sid
                )
                return chat_session, observed_provider_sid, True

        return chat_session, current_sid, False

    def _evaluate_and_run_tools(
        self,
        *,
        chat_session: Optional[ChatSession],
        tool_calls: List[Dict[str, Any]],
        session_id: str,
        project_path: str,
        mode: str,
        step: int,
    ) -> Generator[
        Tuple[str, Dict[str, Any]],
        None,
        Tuple[List[dict], List[dict], List[str], Optional[Dict[str, Any]]],
    ]:
        """
        Generator that yields `tool_start` / `tool_result` / `todo_update` events for permitted tools,
        and returns `(executed_items, approval_items, chat_reply_blocks, interactive_pause)`.
        """
        executed_items: List[dict] = []
        approval_items: List[dict] = []
        chat_reply_blocks: List[str] = []
        interactive_pause: Optional[Dict[str, Any]] = None

        for idx, tc in enumerate(tool_calls):
            tool_name = tc.get("tool", "")
            raw_params = tc.get("params", {})

            try:
                params = resolve_workspace_tool_params(tool_name, raw_params, project_path)
            except ValueError as path_err:
                err_dict = {"success": False, "output": None, "error": str(path_err)}
                executed_items.append({"tool": tool_name, "params": raw_params, "result": err_dict})
                chat_reply_blocks.append(format_tool_result_block(tool_name, err_dict))
                yield (
                    "tool_result",
                    {
                        "tool": tool_name,
                        "params": raw_params,
                        "success": False,
                        "output": None,
                        "error": str(path_err),
                        "diff_preview": None,
                        "step": step,
                    },
                )
                continue

            tool_obj = ToolRegistry.get(tool_name) if ToolRegistry else None
            if not tool_obj:
                err_msg = (
                    f"Tool '{tool_name}' is not registered. "
                    f"Available: {ToolRegistry.list_tool_names() if ToolRegistry else []}"
                )
                err_dict = {"success": False, "output": None, "error": err_msg}
                executed_items.append({"tool": tool_name, "params": params, "result": err_dict})
                chat_reply_blocks.append(format_tool_result_block(tool_name, err_dict))
                yield (
                    "tool_result",
                    {
                        "tool": tool_name,
                        "params": params,
                        "success": False,
                        "output": None,
                        "error": err_msg,
                        "diff_preview": None,
                        "step": step,
                    },
                )
                continue

            # Interactive pause tool 1: ask_user_question
            if tool_name == "ask_user_question":
                try:
                    normalized_qs = normalize_questions(params.get("questions"))
                except ValueError as q_err:
                    err_dict = {"success": False, "output": None, "error": str(q_err)}
                    executed_items.append({"tool": tool_name, "params": params, "result": err_dict})
                    chat_reply_blocks.append(format_tool_result_block(tool_name, err_dict))
                    yield (
                        "tool_result",
                        {
                            "tool": tool_name,
                            "params": params,
                            "success": False,
                            "output": None,
                            "error": str(q_err),
                            "diff_preview": None,
                            "step": step,
                        },
                    )
                    continue

                interaction_id = self.interaction_store.create(
                    kind="question",
                    session_id=session_id,
                    tool="ask_user_question",
                    payload={"questions": normalized_qs},
                    project_path=project_path,
                )
                interactive_pause = {
                    "kind": "question",
                    "event": "user_question_required",
                    "reason": "user_question_required",
                    "data": {
                        "session_id": session_id,
                        "step": step,
                        "interaction_id": interaction_id,
                        "questions": normalized_qs,
                        "executed_so_far": executed_items,
                    },
                }
                break

            # Interactive pause tool 2: exit_plan_mode
            if tool_name == "exit_plan_mode":
                plan_text = str(params.get("plan") or "").strip()
                plan_title = str(params.get("title") or "Implementation Plan").strip()[:160]
                rec_mode = str(params.get("recommended_mode") or "accept_edits").strip().lower()
                if rec_mode not in ("accept_edits", "manual", "bypass_permissions"):
                    rec_mode = "accept_edits"

                if not plan_text:
                    err_dict = {"success": False, "output": None, "error": "'plan' content cannot be empty."}
                    executed_items.append({"tool": tool_name, "params": params, "result": err_dict})
                    chat_reply_blocks.append(format_tool_result_block(tool_name, err_dict))
                    yield (
                        "tool_result",
                        {
                            "tool": tool_name,
                            "params": params,
                            "success": False,
                            "output": None,
                            "error": err_dict["error"],
                            "diff_preview": None,
                            "step": step,
                        },
                    )
                    continue

                # Persist plan snapshot to workspace `.circle/plans/` (best-effort) & DB
                plan_rel_path = ""
                if project_path and os.path.isdir(project_path):
                    try:
                        plans_dir = os.path.join(project_path, ".circle", "plans")
                        os.makedirs(plans_dir, exist_ok=True)
                        safe_sid = "".join(c if c.isalnum() or c in "-_" else "_" for c in (session_id or "plan"))[:48]
                        plan_abs = os.path.join(plans_dir, f"{safe_sid}.md")
                        with open(plan_abs, "w", encoding="utf-8") as pf:
                            pf.write(f"# {plan_title}\n\n{plan_text}\n")
                        plan_rel_path = f".circle/plans/{safe_sid}.md"
                    except OSError:
                        plan_rel_path = ""

                if chat_session:
                    chat_session.active_plan_json = json.dumps(
                        {
                            "title": plan_title,
                            "plan": plan_text,
                            "recommended_mode": rec_mode,
                            "plan_file": plan_rel_path,
                            "status": "pending_review",
                        },
                        ensure_ascii=False,
                    )
                    chat_session.save(update_fields=["active_plan_json", "updated_at"])

                interaction_id = self.interaction_store.create(
                    kind="plan_review",
                    session_id=session_id,
                    tool="exit_plan_mode",
                    payload={
                        "title": plan_title,
                        "plan": plan_text,
                        "recommended_mode": rec_mode,
                        "plan_file": plan_rel_path,
                    },
                    project_path=project_path,
                )
                interactive_pause = {
                    "kind": "plan_review",
                    "event": "plan_review_required",
                    "reason": "plan_review_required",
                    "data": {
                        "session_id": session_id,
                        "step": step,
                        "interaction_id": interaction_id,
                        "title": plan_title,
                        "plan": plan_text,
                        "recommended_mode": rec_mode,
                        "plan_file": plan_rel_path,
                        "executed_so_far": executed_items,
                    },
                }
                break

            diff_preview = compute_tool_diff_preview(tool_name, params)
            perm_check = PermissionManager.check_permission(tool_obj.category, _safe_permission_mode(mode))

            if perm_check.get("requires_approval"):
                approval_id = self.approval_store.create(
                    session_id=session_id,
                    tool=tool_name,
                    params=params,
                    project_path=project_path,
                )
                approval_items.append(
                    {
                        "index": idx,
                        "approval_id": approval_id,
                        "tool": tool_name,
                        "params": _sanitize_params_for_ui(params),
                        "reason": perm_check["reason"],
                        "mode": mode,
                        "diff_preview": diff_preview,
                    }
                )
            elif not perm_check.get("allowed", True):
                reason = perm_check.get("reason", "Tool execution blocked.")
                err_dict = {"success": False, "output": None, "error": reason}
                executed_items.append({"tool": tool_name, "params": params, "result": err_dict})
                chat_reply_blocks.append(format_tool_result_block(tool_name, err_dict))
                yield (
                    "tool_result",
                    {
                        "tool": tool_name,
                        "params": _sanitize_params_for_ui(params),
                        "success": False,
                        "output": None,
                        "error": reason,
                        "diff_preview": diff_preview,
                        "step": step,
                    },
                )
            else:
                exec_params = dict(params)
                if tool_name in ("memory_read", "memory_write"):
                    exec_params["_project_path"] = project_path

                ui_params = _sanitize_params_for_ui(params)
                yield (
                    "tool_start",
                    {
                        "tool": tool_name,
                        "params": ui_params,
                        "diff_preview": diff_preview,
                        "step": step,
                    },
                )
                exec_res = ToolRegistry.execute_tool(tool_name, exec_params, mode=mode)
                res_dict = {
                    "success": exec_res.success,
                    "output": exec_res.output,
                    "error": exec_res.error,
                }
                executed_items.append({"tool": tool_name, "params": ui_params, "result": res_dict})
                chat_reply_blocks.append(format_tool_result_block(tool_name, res_dict))
                yield (
                    "tool_result",
                    {
                        "tool": tool_name,
                        "params": ui_params,
                        "success": exec_res.success,
                        "output": exec_res.output,
                        "error": exec_res.error,
                        "diff_preview": diff_preview,
                        "step": step,
                    },
                )

                # Side-effect: persist & emit live todo updates
                if tool_name == "todo_write" and exec_res.success and isinstance(exec_res.metadata.get("todos"), list):
                    todos_list = exec_res.metadata["todos"]
                    if chat_session:
                        chat_session.set_todos(todos_list)
                        chat_session.save(update_fields=["todos_json", "updated_at"])
                    yield (
                        "todo_update",
                        {
                            "session_id": session_id,
                            "todos": todos_list,
                            "step": step,
                        },
                    )

        return executed_items, approval_items, chat_reply_blocks, interactive_pause

    def _wait_message_delay(
        self,
        delay_seconds: float,
        session_id: str,
        step: int,
    ) -> Generator[Tuple[str, Dict[str, Any]], None, None]:
        """
        Pauses for `delay_seconds` before dispatching a message to the web provider,
        emitting live countdown status events so the UI remains responsive and transparent.
        """
        if delay_seconds <= 0:
            return

        deadline = time.monotonic() + delay_seconds
        last_announced_sec: Optional[int] = None

        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break

            sec_display = max(1, int(math.ceil(remaining)))
            if sec_display != last_announced_sec:
                last_announced_sec = sec_display
                yield (
                    "status",
                    {
                        "message": f"تاخیر قبل از ارسال پیام ({sec_display} ثانیه)...",
                        "session_id": session_id,
                        "step": step,
                        "delay_remaining": round(remaining, 2),
                    },
                )

            time.sleep(min(0.25, remaining))

    def _run_loop(
        self,
        *,
        chat_session: Optional[ChatSession],
        session_id: str,
        initial_prompt: str,
        provider_name: str = "deepseek",
        initial_attachments: Optional[List[Attachment]] = None,
        new_chat: bool = False,
        force_rebind: bool = False,
        max_steps: Optional[int] = None,
        timeout: float = 180.0,
        start_step: int = 1,
        message_delay_seconds: Optional[float] = None,
    ) -> Generator[Tuple[str, Dict[str, Any]], None, None]:
        """Core multi-step loop shared by initial user prompts and post-approval/interactive resumptions."""
        project_path = chat_session.effective_path if chat_session else ""
        mode = chat_session.permission_mode if chat_session else PermissionMode.MANUAL.value
        effective_max_steps = int(max_steps) if max_steps is not None else get_default_max_steps()

        current_prompt = initial_prompt
        current_attachments = initial_attachments
        should_open_new_chat = new_chat
        pending_force_rebind = force_rebind
        final_assistant_text = ""

        for step in range(start_step, start_step + effective_max_steps):
            yield ("turn_start", {"step": step, "session_id": session_id})

            if message_delay_seconds is not None:
                effective_delay = float(message_delay_seconds)
            else:
                base_delay = get_message_delay_seconds()
                jitter = get_random_jitter_seconds()
                effective_delay = base_delay + (random.uniform(0.0, jitter) if jitter > 0 else 0.0)
            if effective_delay > 0:
                yield from self._wait_message_delay(effective_delay, session_id, step)

            # Stream one assistant turn from the browser provider
            assistant_text = ""
            assistant_thinking = ""
            assistant_model = provider_name
            assistant_url = ""
            assistant_source = "network-stream"
            observed_sid = None
            turn_error = None
            paused_for_human = False

            for chunk in self.provider_manager.stream_message(
                current_prompt,
                provider=provider_name,
                session_id=session_id if not should_open_new_chat else None,
                new_chat=should_open_new_chat,
                attachments=current_attachments,
                timeout=timeout,
            ):
                if chunk.chunk_type == "status":
                    yield ("status", {"message": chunk.delta, "session_id": session_id, "step": step})
                elif chunk.chunk_type == "human_action_required":
                    paused_for_human = True
                    yield (
                        "human_action_required",
                        {
                            "message": chunk.delta,
                            "reason": chunk.metadata.get("reason", "verification_required"),
                            "url": chunk.metadata.get("url", ""),
                            "headless": chunk.metadata.get("headless", False),
                            "session_id": session_id,
                            "step": step,
                        },
                    )
                elif chunk.chunk_type == "thinking":
                    assistant_thinking = chunk.accumulated_thinking
                    yield (
                        "thinking",
                        {
                            "delta": chunk.delta,
                            "accumulated_thinking": chunk.accumulated_thinking,
                            "session_id": chunk.session_id or session_id,
                            "step": step,
                        },
                    )
                elif chunk.chunk_type == "content":
                    assistant_text = chunk.accumulated_content
                    yield (
                        "content",
                        {
                            "delta": chunk.delta,
                            "accumulated_content": chunk.accumulated_content,
                            "session_id": chunk.session_id or session_id,
                            "step": step,
                        },
                    )
                elif chunk.chunk_type == "done":
                    assistant_text = chunk.accumulated_content
                    assistant_thinking = chunk.accumulated_thinking
                    assistant_model = chunk.model or provider_name
                    observed_sid = chunk.session_id
                    assistant_url = str(chunk.metadata.get("url") or "")
                    assistant_source = str(chunk.metadata.get("source") or "network-stream")
                elif chunk.chunk_type == "error":
                    turn_error = chunk.delta

            # Only attach system prompt / open new chat on the first step
            was_new_chat = should_open_new_chat
            current_attachments = None
            should_open_new_chat = False

            if paused_for_human:
                yield ("run_paused", {"reason": "human_action_required", "session_id": session_id, "step": step})
                return

            if turn_error:
                yield ("error", {"error": turn_error, "session_id": session_id, "step": step})
                return

            # Clear needs_fresh_chat once the fresh thread turn succeeded
            if chat_session and chat_session.needs_fresh_chat and was_new_chat:
                chat_session.needs_fresh_chat = False
                chat_session.save(update_fields=["needs_fresh_chat", "updated_at"])

            # Rebind placeholder session_* (or compacted session) to real provider UUID if assigned
            old_sid = session_id
            chat_session, session_id, rebound = self._rebind_session_id_if_needed(
                chat_session, observed_sid, force_rebind=pending_force_rebind
            )
            pending_force_rebind = False
            if rebound:
                yield ("session_bound", {"old_session_id": old_sid, "session_id": session_id})

            # Persist assistant message in DB
            saved_msg = ChatMessage.objects.create(
                session=chat_session,
                session_slug=session_id,
                role="assistant",
                message=assistant_text,
                thinking=assistant_thinking or None,
                model=assistant_model,
                url=assistant_url,
            )
            final_assistant_text = assistant_text

            yield (
                "assistant_message",
                {
                    "message_id": saved_msg.id,
                    "session_id": session_id,
                    "message": assistant_text,
                    "thinking": assistant_thinking or None,
                    "model": assistant_model,
                    "source": assistant_source,
                    "url": assistant_url,
                    "step": step,
                },
            )

            # Parse tool calls ONLY for workspace-backed sessions (skip for general project-free chats)
            tool_calls = parse_tool_calls(assistant_text) if project_path else []
            if not tool_calls:
                yield (
                    "run_complete",
                    {
                        "session_id": session_id,
                        "steps_executed": step - start_step + 1,
                        "final_message": final_assistant_text,
                        "worktree_status": _get_worktree_summary(chat_session),
                    },
                )
                return

            # Refresh permission mode in case user switched mode mid-run
            if chat_session:
                chat_session.refresh_from_db()
                mode = chat_session.permission_mode
                project_path = chat_session.effective_path

            # Execute permitted tools and collect any requiring explicit user approval or interaction
            tool_gen = self._evaluate_and_run_tools(
                chat_session=chat_session,
                tool_calls=tool_calls,
                session_id=session_id,
                project_path=project_path,
                mode=mode,
                step=step,
            )
            try:
                while True:
                    ev = next(tool_gen)
                    yield ev
            except StopIteration as stop:
                executed_items, approval_items, chat_reply_blocks, interactive_pause = stop.value

            if interactive_pause:
                yield (interactive_pause["event"], interactive_pause["data"])
                yield ("run_paused", {"reason": interactive_pause["reason"], "session_id": session_id, "step": step})
                return

            if approval_items:
                yield (
                    "approval_required",
                    {
                        "session_id": session_id,
                        "step": step,
                        "mode": mode,
                        "approval_items": approval_items,
                        "executed_so_far": executed_items,
                    },
                )
                yield ("run_paused", {"reason": "approval_required", "session_id": session_id, "step": step})
                return

            # All tools in this turn ran automatically -> feed tool_result back to the model!
            tool_feedback = "\n\n".join(chat_reply_blocks)
            ChatMessage.objects.create(
                session=chat_session,
                session_slug=session_id,
                role="tool",
                message=tool_feedback,
                model=assistant_model,
                url=assistant_url,
            )
            yield (
                "tool_feedback_sending",
                {
                    "session_id": session_id,
                    "step": step,
                    "tool_count": len(tool_calls),
                },
            )
            current_prompt = tool_feedback

        # Reached max_steps safety cap
        yield (
            "run_complete",
            {
                "session_id": session_id,
                "steps_executed": effective_max_steps,
                "final_message": final_assistant_text,
                "max_steps_reached": True,
                "worktree_status": _get_worktree_summary(chat_session),
            },
        )

    def run_user_turn(
        self,
        *,
        session_id: str,
        user_message: str,
        provider_name: str = "deepseek",
        attach_system_prompt: Optional[bool] = None,
        new_chat: bool = False,
        max_steps: Optional[int] = None,
        timeout: float = 180.0,
        message_delay_seconds: Optional[float] = None,
    ) -> Generator[Tuple[str, Dict[str, Any]], None, None]:
        """Entry point when the user sends a prompt from the desktop UI."""
        chat_session = ChatSession.objects.filter(session_id=session_id).first() if session_id else None
        effective_sid = chat_session.session_id if chat_session else session_id
        effective_workspace = chat_session.effective_path if chat_session else ""

        # Resolve @file / @folder mentions cleanly inside workspace
        resolved_mentions: List[Dict[str, Any]] = []
        enriched_user_message = user_message
        if effective_workspace:
            enriched_user_message, resolved_mentions = resolve_file_mentions(user_message, effective_workspace)

        # Handle compacted sessions that require starting a fresh provider thread
        needs_fresh = bool(chat_session and chat_session.needs_fresh_chat)
        effective_new_chat = bool(new_chat or needs_fresh)
        force_rebind = bool(needs_fresh)

        # Auto-attach fresh system_prompt.md on the very first turn OR right after /compact
        attachments: List[Attachment] = []
        prompt_to_send = enriched_user_message
        if chat_session and chat_session.project_path:
            is_first_turn = not ChatMessage.objects.filter(session=chat_session, role="assistant").exists()
            should_attach = (is_first_turn or needs_fresh) if attach_system_prompt is None else bool(attach_system_prompt)
            if should_attach:
                # Rebuild system prompt dynamically so latest CIRCLE.md / Auto-Memory / Compacted summary are included
                fresh_prompt = _rebuild_session_system_prompt(chat_session)
                if fresh_prompt:
                    filename = f"{chat_session.project_name or 'project'}_system_prompt.md"
                    attachments.append(
                        Attachment(
                            filename=filename,
                            content=fresh_prompt,
                            mime_type="text/markdown",
                        )
                    )
                    prompt_to_send = (
                        f"The attached file `{filename}` contains the Circle Harness System Prompt, "
                        f"project memory (`CIRCLE.md`/Auto-Memory), workspace rules, and available tools. "
                        f"Follow it strictly.\n\n"
                        f"User request:\n{enriched_user_message}"
                    )
        elif chat_session and needs_fresh and chat_session.compacted_summary:
            # General project-free chat after /compact: carry over compacted summary inline
            prompt_to_send = (
                "Previous conversation context (compacted summary):\n"
                f"{chat_session.compacted_summary}\n\n"
                f"---\nUser request:\n{enriched_user_message}"
            )

        # Save raw user message to DB (keeps UI history clean)
        user_msg_obj = ChatMessage.objects.create(
            session=chat_session,
            session_slug=effective_sid or "",
            role="user",
            message=user_message,
            model=provider_name,
        )

        yield (
            "run_start",
            {
                "session_id": effective_sid,
                "user_message_id": user_msg_obj.id,
                "project_name": chat_session.project_name if chat_session else "",
                "project_path": chat_session.project_path if chat_session else "",
                "effective_path": effective_workspace,
                "permission_mode": chat_session.permission_mode if chat_session else PermissionMode.MANUAL.value,
                "is_worktree_enabled": chat_session.is_worktree_enabled if chat_session else False,
                "worktree_branch": chat_session.worktree_branch if chat_session else "",
                "attached_system_prompt": bool(attachments),
                "resolved_mentions": resolved_mentions,
                "fresh_chat_from_compact": needs_fresh,
            },
        )

        yield from self._run_loop(
            chat_session=chat_session,
            session_id=effective_sid,
            initial_prompt=prompt_to_send,
            provider_name=provider_name,
            initial_attachments=attachments or None,
            new_chat=effective_new_chat,
            force_rebind=force_rebind,
            max_steps=max_steps,
            timeout=timeout,
            start_step=1,
            message_delay_seconds=message_delay_seconds,
        )

    def compact_session(
        self,
        *,
        session_id: str,
        provider_name: str = "deepseek",
        instructions: str = "",
        timeout: float = 180.0,
    ) -> Generator[Tuple[str, Dict[str, Any]], None, None]:
        """
        Compacts the active session into a dense engineering handoff summary and schedules a fresh
        web-provider thread for the very next user turn so long sessions never degrade.
        """
        chat_session = ChatSession.objects.filter(session_id=session_id).first() if session_id else None
        if not chat_session:
            yield ("error", {"error": "Session not found", "session_id": session_id})
            return

        effective_sid = chat_session.session_id
        msgs = list(ChatMessage.objects.filter(session=chat_session).order_by("created_at", "id"))
        if not msgs:
            yield ("error", {"error": "هیچ پیامی برای فشرده‌سازی وجود ندارد.", "session_id": effective_sid})
            return

        yield (
            "compact_start",
            {
                "session_id": effective_sid,
                "message_count": len(msgs),
                "instructions": instructions,
            },
        )

        has_provider_thread = (
            not effective_sid.startswith("session_")
            and not chat_session.needs_fresh_chat
            and any(m.role == "assistant" for m in msgs)
        )

        transcript_fallback = ""
        if not has_provider_thread:
            # Synthesize from stored DB messages in a fresh summarization call
            excerpt_lines = []
            for m in msgs[-24:]:
                body = (m.message or "").strip()
                if len(body) > 1200:
                    body = body[:1200] + "..."
                excerpt_lines.append(f"[{m.role.upper()}]: {body}")
            transcript_fallback = "\n\n".join(excerpt_lines)

        compact_prompt = _build_compaction_prompt(instructions=instructions, transcript_fallback=transcript_fallback)

        summary_text = ""
        summary_thinking = ""
        turn_error = None
        paused_for_human = False

        for chunk in self.provider_manager.stream_message(
            compact_prompt,
            provider=provider_name,
            session_id=effective_sid if has_provider_thread else None,
            new_chat=not has_provider_thread,
            attachments=None,
            timeout=timeout,
        ):
            if chunk.chunk_type == "status":
                yield ("status", {"message": chunk.delta, "session_id": effective_sid})
            elif chunk.chunk_type == "human_action_required":
                paused_for_human = True
                yield (
                    "human_action_required",
                    {
                        "message": chunk.delta,
                        "reason": chunk.metadata.get("reason", "verification_required"),
                        "url": chunk.metadata.get("url", ""),
                        "headless": chunk.metadata.get("headless", False),
                        "session_id": effective_sid,
                    },
                )
            elif chunk.chunk_type == "thinking":
                summary_thinking = chunk.accumulated_thinking
                yield (
                    "thinking",
                    {
                        "delta": chunk.delta,
                        "accumulated_thinking": chunk.accumulated_thinking,
                        "session_id": effective_sid,
                    },
                )
            elif chunk.chunk_type == "content":
                summary_text = chunk.accumulated_content
                yield (
                    "content",
                    {
                        "delta": chunk.delta,
                        "accumulated_content": chunk.accumulated_content,
                        "session_id": effective_sid,
                    },
                )
            elif chunk.chunk_type == "done":
                summary_text = chunk.accumulated_content or summary_text
                summary_thinking = chunk.accumulated_thinking or summary_thinking
            elif chunk.chunk_type == "error":
                turn_error = chunk.delta

        if paused_for_human:
            yield ("run_paused", {"reason": "human_action_required", "session_id": effective_sid})
            return

        if turn_error:
            yield ("error", {"error": turn_error, "session_id": effective_sid})
            return

        clean_summary = (summary_text or "").strip()
        if not clean_summary:
            yield ("error", {"error": "Compaction produced an empty summary.", "session_id": effective_sid})
            return

        chat_session.compacted_summary = clean_summary
        chat_session.needs_fresh_chat = True
        chat_session.save(update_fields=["compacted_summary", "needs_fresh_chat", "updated_at"])
        if chat_session.project_path:
            _rebuild_session_system_prompt(chat_session)

        saved_compact = ChatMessage.objects.create(
            session=chat_session,
            session_slug=effective_sid,
            role="compact",
            message=clean_summary,
            thinking=summary_thinking or None,
            model=provider_name,
        )

        yield (
            "compact_complete",
            {
                "session_id": effective_sid,
                "message_id": saved_compact.id,
                "summary": clean_summary,
                "needs_fresh_chat": True,
                "compacted_messages": len(msgs),
            },
        )

    def resume_after_approval(
        self,
        *,
        session_id: str,
        decisions: List[Dict[str, Any]],
        executed_so_far: Optional[List[Dict[str, Any]]] = None,
        provider_name: str = "deepseek",
        max_steps: Optional[int] = None,
        timeout: float = 180.0,
        message_delay_seconds: Optional[float] = None,
    ) -> Generator[Tuple[str, Dict[str, Any]], None, None]:
        """
        Executes approved tools (using single-use server tickets), records denied tools,
        and resumes the live streaming Agent Loop seamlessly!
        """
        chat_session = ChatSession.objects.filter(session_id=session_id).first() if session_id else None
        effective_sid = chat_session.session_id if chat_session else session_id
        project_path = chat_session.effective_path if chat_session else ""
        mode = chat_session.permission_mode if chat_session else PermissionMode.MANUAL.value

        reply_blocks: List[str] = []

        # Preserve results of tools that already ran automatically earlier in the paused turn
        for prev in (executed_so_far or []):
            t_name = prev.get("tool", "unknown")
            res_obj = prev.get("result") if isinstance(prev.get("result"), dict) else {}
            reply_blocks.append(format_tool_result_block(t_name, res_obj))

        for dec in decisions:
            approval_id = dec.get("approval_id", "")
            approved_flag = bool(dec.get("approved", False))
            ticket = self.approval_store.consume(approval_id, session_id=effective_sid)

            if not ticket:
                t_name = dec.get("tool", "unknown")
                err_msg = "Forbidden: missing, expired, or invalid approval_id."
                err_dict = {"success": False, "output": None, "error": err_msg}
                reply_blocks.append(format_tool_result_block(t_name, err_dict))
                yield (
                    "tool_result",
                    {
                        "tool": t_name,
                        "params": {},
                        "success": False,
                        "output": None,
                        "error": err_msg,
                        "diff_preview": None,
                        "step": 0,
                    },
                )
                continue

            t_name = ticket["tool"]
            target_workspace = ticket["project_path"] or project_path

            if not approved_flag:
                deny_msg = "Permission Denied: User rejected tool execution in Circle Harness UI."
                deny_dict = {"success": False, "output": None, "error": deny_msg}
                reply_blocks.append(format_tool_result_block(t_name, deny_dict))
                yield (
                    "tool_result",
                    {
                        "tool": t_name,
                        "params": ticket["params"],
                        "success": False,
                        "output": None,
                        "error": deny_msg,
                        "diff_preview": None,
                        "denied": True,
                        "step": 0,
                    },
                )
                continue

            try:
                params = resolve_workspace_tool_params(t_name, ticket["params"], target_workspace)
            except ValueError as path_err:
                err_dict = {"success": False, "output": None, "error": str(path_err)}
                reply_blocks.append(format_tool_result_block(t_name, err_dict))
                yield (
                    "tool_result",
                    {
                        "tool": t_name,
                        "params": ticket["params"],
                        "success": False,
                        "output": None,
                        "error": str(path_err),
                        "diff_preview": None,
                        "step": 0,
                    },
                )
                continue

            diff_preview = compute_tool_diff_preview(t_name, params)
            yield ("tool_start", {"tool": t_name, "params": params, "diff_preview": diff_preview, "step": 0})
            exec_res = ToolRegistry.execute_tool(t_name, params, mode=mode, bypass_approval=True)
            res_dict = {
                "success": exec_res.success,
                "output": exec_res.output,
                "error": exec_res.error,
            }
            reply_blocks.append(format_tool_result_block(t_name, res_dict))
            yield (
                "tool_result",
                {
                    "tool": t_name,
                    "params": params,
                    "success": exec_res.success,
                    "output": exec_res.output,
                    "error": exec_res.error,
                    "diff_preview": diff_preview,
                    "step": 0,
                },
            )

        combined_feedback = "\n\n".join(reply_blocks)
        ChatMessage.objects.create(
            session=chat_session,
            session_slug=effective_sid or "",
            role="tool",
            message=combined_feedback,
            model=provider_name,
        )

        yield (
            "tool_feedback_sending",
            {
                "session_id": effective_sid,
                "step": 0,
                "tool_count": len(decisions),
            },
        )

        yield from self._run_loop(
            chat_session=chat_session,
            session_id=effective_sid,
            initial_prompt=combined_feedback,
            provider_name=provider_name,
            initial_attachments=None,
            new_chat=False,
            max_steps=max_steps,
            timeout=timeout,
            start_step=1,
            message_delay_seconds=message_delay_seconds,
        )

    def resume_after_question(
        self,
        *,
        session_id: str,
        interaction_id: str,
        answers: Dict[str, Any],
        executed_so_far: Optional[List[Dict[str, Any]]] = None,
        provider_name: str = "deepseek",
        max_steps: Optional[int] = None,
        timeout: float = 180.0,
        message_delay_seconds: Optional[float] = None,
    ) -> Generator[Tuple[str, Dict[str, Any]], None, None]:
        """Feeds the user's structured answers to `ask_user_question` back and resumes the Agent Loop."""
        chat_session = ChatSession.objects.filter(session_id=session_id).first() if session_id else None
        effective_sid = chat_session.session_id if chat_session else session_id

        ticket = self.interaction_store.consume(interaction_id, session_id=effective_sid, expected_kind="question")
        if not ticket:
            yield ("error", {"error": "Invalid or expired question interaction_id.", "session_id": effective_sid})
            return

        reply_blocks: List[str] = []
        for prev in (executed_so_far or []):
            t_name = prev.get("tool", "unknown")
            res_obj = prev.get("result") if isinstance(prev.get("result"), dict) else {}
            reply_blocks.append(format_tool_result_block(t_name, res_obj))

        res_dict = {
            "success": True,
            "output": {
                "answers": answers,
            },
            "error": None,
        }
        reply_blocks.append(format_tool_result_block("ask_user_question", res_dict))
        yield (
            "tool_result",
            {
                "tool": "ask_user_question",
                "params": ticket.get("payload", {}),
                "success": True,
                "output": res_dict["output"],
                "error": None,
                "diff_preview": None,
                "step": 0,
            },
        )

        combined_feedback = "\n\n".join(reply_blocks)
        ChatMessage.objects.create(
            session=chat_session,
            session_slug=effective_sid or "",
            role="tool",
            message=combined_feedback,
            model=provider_name,
        )

        yield ("tool_feedback_sending", {"session_id": effective_sid, "step": 0, "tool_count": 1})

        yield from self._run_loop(
            chat_session=chat_session,
            session_id=effective_sid,
            initial_prompt=combined_feedback,
            provider_name=provider_name,
            initial_attachments=None,
            new_chat=False,
            max_steps=max_steps,
            timeout=timeout,
            start_step=1,
            message_delay_seconds=message_delay_seconds,
        )

    def resume_after_plan_decision(
        self,
        *,
        session_id: str,
        interaction_id: str,
        approved: bool,
        target_mode: str = "accept_edits",
        feedback: str = "",
        executed_so_far: Optional[List[Dict[str, Any]]] = None,
        provider_name: str = "deepseek",
        max_steps: Optional[int] = None,
        timeout: float = 180.0,
        message_delay_seconds: Optional[float] = None,
    ) -> Generator[Tuple[str, Dict[str, Any]], None, None]:
        """Handles user approval/revision decision for `exit_plan_mode` and resumes the Agent Loop."""
        chat_session = ChatSession.objects.filter(session_id=session_id).first() if session_id else None
        effective_sid = chat_session.session_id if chat_session else session_id

        ticket = self.interaction_store.consume(interaction_id, session_id=effective_sid, expected_kind="plan_review")
        if not ticket:
            yield ("error", {"error": "Invalid or expired plan review interaction_id.", "session_id": effective_sid})
            return

        reply_blocks: List[str] = []
        for prev in (executed_so_far or []):
            t_name = prev.get("tool", "unknown")
            res_obj = prev.get("result") if isinstance(prev.get("result"), dict) else {}
            reply_blocks.append(format_tool_result_block(t_name, res_obj))

        safe_target_mode = (
            target_mode if target_mode in ("accept_edits", "manual", "bypass_permissions") else "accept_edits"
        )

        if approved:
            if chat_session:
                chat_session.permission_mode = safe_target_mode
                try:
                    plan_meta = json.loads(chat_session.active_plan_json or "{}")
                    if isinstance(plan_meta, dict):
                        plan_meta["status"] = "approved"
                        chat_session.active_plan_json = json.dumps(plan_meta, ensure_ascii=False)
                except Exception:
                    pass
                chat_session.save(update_fields=["permission_mode", "active_plan_json", "updated_at"])
                _rebuild_session_system_prompt(chat_session)

            yield (
                "mode_changed",
                {
                    "session_id": effective_sid,
                    "permission_mode": safe_target_mode,
                },
            )
            res_dict = {
                "success": True,
                "output": {
                    "approved": True,
                    "new_permission_mode": safe_target_mode,
                    "feedback": feedback.strip(),
                    "instruction": (
                        f"The user approved your plan and switched the session to '{safe_target_mode}' mode. "
                        "Proceed with implementing the plan step by step."
                    ),
                },
                "error": None,
            }
        else:
            res_dict = {
                "success": True,
                "output": {
                    "approved": False,
                    "permission_mode": "plan",
                    "feedback": feedback.strip() or "Please revise the plan before implementing.",
                    "instruction": (
                        "The user requested changes to the plan. Remain in Plan Mode, revise the plan "
                        "according to their feedback, and call `exit_plan_mode` again when ready."
                    ),
                },
                "error": None,
            }

        reply_blocks.append(format_tool_result_block("exit_plan_mode", res_dict))
        yield (
            "tool_result",
            {
                "tool": "exit_plan_mode",
                "params": {"title": ticket.get("payload", {}).get("title", "Implementation Plan")},
                "success": True,
                "output": res_dict["output"],
                "error": None,
                "diff_preview": None,
                "step": 0,
            },
        )

        combined_feedback = "\n\n".join(reply_blocks)
        ChatMessage.objects.create(
            session=chat_session,
            session_slug=effective_sid or "",
            role="tool",
            message=combined_feedback,
            model=provider_name,
        )

        yield ("tool_feedback_sending", {"session_id": effective_sid, "step": 0, "tool_count": 1})

        yield from self._run_loop(
            chat_session=chat_session,
            session_id=effective_sid,
            initial_prompt=combined_feedback,
            provider_name=provider_name,
            initial_attachments=None,
            new_chat=False,
            max_steps=max_steps,
            timeout=timeout,
            start_step=1,
            message_delay_seconds=message_delay_seconds,
        )
