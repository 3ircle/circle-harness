import os
import sys
import json
import time
import secrets
import threading
from django.shortcuts import render
from django.http import StreamingHttpResponse
from rest_framework import generics
from rest_framework.renderers import BaseRenderer, JSONRenderer
from rest_framework.response import Response
from rest_framework import status
from .models import ChatSession, ChatMessage
from .serializers import (
    MessageSerializer,
    SystemPromptSerializer,
    ChatSessionSerializer,
    ChatMessageSerializer,
    AgentRunSerializer,
    AgentApproveSerializer,
)
from .agent_loop import AgentOrchestrator, resolve_workspace_tool_params
from utils_module.utils import genarate_system_prompt, build_system_prompt, get_default_environment
from utils_module.worktree import WorktreeManager, validate_git_ref
from tools_module import ToolRegistry, PermissionMode, PermissionManager
from tools_module.diff_utils import compute_tool_diff_preview
from tools_module.parser import parse_tool_calls
from tools_module.path_utils import resolve_within_workspace


class PendingApprovalStore:
    """
    In-memory store for single-use, short-lived server-issued tool approval tickets.
    Prevents ToolExecuteView from blindly executing arbitrary unapproved tool calls.
    """
    TTL_SECONDS = 600
    _lock = threading.Lock()
    _items = {}

    @classmethod
    def _prune_locked(cls):
        now = time.time()
        expired = [k for k, v in cls._items.items() if now - v["created_at"] > cls.TTL_SECONDS]
        for k in expired:
            cls._items.pop(k, None)

    @classmethod
    def create(cls, session_id: str, tool: str, params: dict, project_path: str) -> str:
        token = secrets.token_urlsafe(24)
        with cls._lock:
            cls._prune_locked()
            cls._items[token] = {
                "session_id": session_id or "",
                "tool": tool,
                "params": dict(params or {}),
                "project_path": project_path or "",
                "created_at": time.time(),
            }
        return token

    @classmethod
    def consume(cls, token: str, session_id: str = ""):
        if not token or not isinstance(token, str):
            return None
        with cls._lock:
            cls._prune_locked()
            entry = cls._items.pop(token, None)
        if not entry:
            return None
        if entry["session_id"] and session_id and entry["session_id"] != session_id:
            return None
        return entry

# Ensure stdout handles UTF-8 / Persian unicode safely across Windows terminals
try:
    if sys.stdout and hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass


def _safe_permission_mode(mode_val: str) -> PermissionMode:
    try:
        return PermissionMode(mode_val)
    except ValueError:
        return PermissionMode.MANUAL


def resolve_session_and_project_path(session_id: str, client_project_path: str = ""):
    """
    Finds ChatSession by session_id, or auto-binds new DeepSeek UUID to a temporary placeholder
    session (session_*). Fails closed to 'manual' mode when no session is found.
    Returns (chat_session, effective_path, permission_mode).
    When worktree isolation is active, effective_path points to the isolated worktree directory.
    """
    chat_session = None
    if session_id:
        chat_session = ChatSession.objects.filter(session_id=session_id).first()

    if not chat_session:
        # Only auto-bind a real DeepSeek UUID to a temporary placeholder session (session_*),
        # never overwrite an already-bound real session's UUID or an existing project_path!
        recent = ChatSession.objects.exclude(project_path="").order_by("-updated_at").first()
        if recent:
            if session_id and not session_id.startswith("session_") and recent.session_id.startswith("session_"):
                recent.session_id = session_id
                if not recent.project_path and client_project_path:
                    recent.project_path = client_project_path
                    recent.project_name = os.path.basename(os.path.normpath(client_project_path)) or recent.project_name
                recent.save()
                chat_session = recent
                print(f"🔗 [Auto-Bound Session] Linked DeepSeek UUID '{session_id}' -> Project '{recent.project_name}' ({recent.project_path})")
            elif not session_id or session_id.startswith("session_"):
                chat_session = recent

    effective_path = ""
    if chat_session:
        effective_path = chat_session.effective_path
    elif client_project_path:
        effective_path = client_project_path

    # Fail-closed: unknown sessions default to 'manual' (require approval) instead of 'bypass_permissions'
    mode = chat_session.permission_mode if chat_session else PermissionMode.MANUAL.value
    return chat_session, effective_path, mode


def resolve_tool_params(tool_name: str, params: dict, project_path: str) -> dict:
    """
    Ensures file paths and bash cwd strictly resolve INSIDE the session's local project_path.
    Raises ValueError if a path escapes the workspace (via absolute path, '..', or symlink).
    """
    return resolve_workspace_tool_params(tool_name, params, project_path)


class MessageView(generics.GenericAPIView):
    serializer_class = MessageSerializer

    def post(self, request, *args, **kwargs):
        # Handle lightweight health/connection ping without polluting ChatMessage DB
        if request.data.get("ping"):
            return Response({"status": "ok", "pong": True}, status=status.HTTP_200_OK)

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        message_text = data.get("message", "")
        thinking_text = data.get("thinking")
        role = data.get("role", "assistant")
        model = data.get("model", "deepseek")
        url = data.get("url", "")
        session_id = data.get("session_id") or ""
        client_project_path = data.get("project_path") or ""

        chat_session, project_path, mode = resolve_session_and_project_path(session_id, client_project_path)

        saved_msg = ChatMessage.objects.create(
            session=chat_session,
            session_slug=session_id,
            role=role,
            message=message_text,
            thinking=thinking_text,
            model=model,
            url=url,
        )

        print("\n" + "=" * 70)
        print(f"📩 [New Message Received] (ID: #{saved_msg.id} | Session: {session_id or 'unknown'})")
        if thinking_text:
            print(f"\n🧠 [Thinking / Reasoning]:\n{thinking_text}")
        print(f"\n💬 [Message Content]:\n{message_text}")
        print("=" * 70 + "\n")

        # Parse potential tool calls ONLY from assistant messages
        tool_calls = parse_tool_calls(message_text) if role == "assistant" else []
        tool_execution_info = None

        if tool_calls:
            print(f"🔧 [Tool Calls Detected] Total: {len(tool_calls)} | Session: {session_id or 'unknown'} | Mode: {mode}")

            executed_items = []
            approval_items = []
            chat_reply_blocks = []

            for idx, tc in enumerate(tool_calls):
                tool_name = tc.get("tool", "")
                raw_params = tc.get("params", {})

                try:
                    params = resolve_tool_params(tool_name, raw_params, project_path)
                except ValueError as path_err:
                    err_msg = str(path_err)
                    print(f"🚫 [Path Blocked #{idx+1}] '{tool_name}': {err_msg}")
                    reply_block = {
                        "tool_result": {
                            "tool": tool_name,
                            "success": False,
                            "output": None,
                            "error": err_msg
                        }
                    }
                    executed_items.append({"tool": tool_name, "params": raw_params, "result": reply_block["tool_result"]})
                    chat_reply_blocks.append(f"```json\n{json.dumps(reply_block, indent=2, ensure_ascii=False)}\n```")
                    continue

                tool_obj = ToolRegistry.get(tool_name) if ToolRegistry else None
                if not tool_obj:
                    err_msg = f"Tool '{tool_name}' is not registered. Available: {ToolRegistry.list_tool_names() if ToolRegistry else []}"
                    reply_block = {
                        "tool_result": {
                            "tool": tool_name,
                            "success": False,
                            "output": None,
                            "error": err_msg
                        }
                    }
                    executed_items.append({"tool": tool_name, "params": params, "result": reply_block["tool_result"]})
                    chat_reply_blocks.append(f"```json\n{json.dumps(reply_block, indent=2, ensure_ascii=False)}\n```")
                    continue

                perm_check = PermissionManager.check_permission(tool_obj.category, _safe_permission_mode(mode))

                if perm_check.get("requires_approval"):
                    print(f"⚠️ [Tool Requires Approval #{idx+1}] '{tool_name}' in '{mode}' mode: {perm_check['reason']}")
                    approval_id = PendingApprovalStore.create(
                        session_id=session_id,
                        tool=tool_name,
                        params=params,
                        project_path=project_path,
                    )
                    approval_items.append({
                        "index": idx,
                        "approval_id": approval_id,
                        "tool": tool_name,
                        "params": params,
                        "reason": perm_check["reason"],
                        "mode": mode,
                        "diff_preview": compute_tool_diff_preview(tool_name, params),
                    })
                elif not perm_check.get("allowed", True):
                    reason = perm_check.get("reason", "Tool execution blocked.")
                    print(f"🚫 [Tool Blocked #{idx+1}] '{tool_name}' in '{mode}' mode: {reason}")
                    reply_block = {
                        "tool_result": {
                            "tool": tool_name,
                            "success": False,
                            "output": None,
                            "error": reason
                        }
                    }
                    executed_items.append({"tool": tool_name, "params": params, "result": reply_block["tool_result"]})
                    chat_reply_blocks.append(f"```json\n{json.dumps(reply_block, indent=2, ensure_ascii=False)}\n```")
                else:
                    # Permitted automatically
                    print(f"⚡ [Executing Tool #{idx+1}/{len(tool_calls)}] '{tool_name}' with params: {params}")
                    exec_res = ToolRegistry.execute_tool(tool_name, params, mode=mode)
                    reply_block = {
                        "tool_result": {
                            "tool": tool_name,
                            "success": exec_res.success,
                            "output": exec_res.output,
                            "error": exec_res.error
                        }
                    }
                    executed_items.append({"tool": tool_name, "params": params, "result": reply_block["tool_result"]})
                    chat_reply_blocks.append(f"```json\n{json.dumps(reply_block, indent=2, ensure_ascii=False)}\n```")
                    print(f"✅ [Tool Result #{idx+1}] '{tool_name}' Success: {exec_res.success} | Output length: {len(str(exec_res.output))}")

            if approval_items:
                tool_execution_info = {
                    "has_tool_call": True,
                    "action": "requires_approval",
                    "count": len(approval_items),
                    "approval_items": approval_items,
                    "executed_so_far": executed_items,
                    "tool": approval_items[0]["tool"],
                    "params": approval_items[0]["params"],
                    "reason": approval_items[0]["reason"],
                    "mode": mode
                }
            else:
                full_chat_reply = "\n\n".join(chat_reply_blocks)
                tool_names = [tc.get("tool") for tc in tool_calls]
                tool_execution_info = {
                    "has_tool_call": True,
                    "action": "executed",
                    "count": len(tool_calls),
                    "tool": ", ".join(tool_names),
                    "tools": tool_names,
                    "results": executed_items,
                    "chat_reply": full_chat_reply
                }

        response_data = {
            "status": "success",
            "message_id": saved_msg.id,
            "session_id": session_id,
            "saved": True,
            "tool_execution": tool_execution_info
        }

        return Response(response_data, status=status.HTTP_200_OK)


class SystemPrompt(generics.GenericAPIView):
    serializer_class = SystemPromptSerializer

    def post(self, request, *args, **kwargs):
        # Handle lightweight health/connection ping without polluting ChatMessage DB
        if request.data.get("ping"):
            return Response({"status": "ok", "pong": True}, status=status.HTTP_200_OK)

        serializer = self.get_serializer(data=request.data)
        if serializer.is_valid():
            result = genarate_system_prompt(serializer.validated_data)
        else:
            result = genarate_system_prompt(request.data)
        return Response(result, status=status.HTTP_200_OK)

    def get(self, request, *args, **kwargs):
        result = genarate_system_prompt({})
        return Response(result, status=status.HTTP_200_OK)


class SessionDetailView(generics.GenericAPIView):
    """
    Checks if a session exists in the database by its session_id.
    GET /chat/sessions/<session_id>/
    """
    serializer_class = ChatSessionSerializer

    def get(self, request, session_id, *args, **kwargs):
        clean_id = session_id.strip()
        session = ChatSession.objects.filter(session_id=clean_id).first()

        if session:
            return Response(
                {
                    "exists": True,
                    "session": {
                        "session_id": session.session_id,
                        "project_path": session.project_path,
                        "project_name": session.project_name,
                        "os": session.os,
                        "shell": session.shell,
                        "permission_mode": session.permission_mode,
                        "is_worktree_enabled": session.is_worktree_enabled,
                        "worktree_path": session.worktree_path,
                        "worktree_branch": session.worktree_branch,
                        "base_ref": session.base_ref,
                        "effective_path": session.effective_path,
                        "system_prompt": session.system_prompt,
                        "created_at": session.created_at.isoformat(),
                    },
                },
                status=status.HTTP_200_OK,
            )

        return Response(
            {
                "exists": False,
                "session_id": clean_id,
            },
            status=status.HTTP_200_OK,
        )

    def delete(self, request, session_id, *args, **kwargs):
        clean_id = session_id.strip()
        session = ChatSession.objects.filter(session_id=clean_id).first()
        if not session:
            return Response({"error": "Session not found"}, status=status.HTTP_404_NOT_FOUND)

        if session.is_worktree_enabled and session.project_path and session.worktree_path:
            try:
                mgr = WorktreeManager(
                    session.project_path,
                    session.session_id,
                    base_ref=session.base_ref,
                    worktree_path=session.worktree_path or None,
                    branch_name=session.worktree_branch or None,
                )
                mgr.discard_worktree(delete_branch=True)
            except Exception:
                pass

        session.delete()
        return Response({"deleted": True, "session_id": clean_id}, status=status.HTTP_200_OK)


class SessionMessagesView(generics.GenericAPIView):
    """
    Returns ordered message history for a session.
    GET /chat/sessions/<session_id>/messages/
    """

    serializer_class = ChatMessageSerializer

    def get(self, request, session_id, *args, **kwargs):
        clean_id = session_id.strip()
        session = ChatSession.objects.filter(session_id=clean_id).first()
        if session:
            qs = ChatMessage.objects.filter(session=session).order_by("created_at", "id")
        else:
            qs = ChatMessage.objects.filter(session_slug=clean_id).order_by("created_at", "id")

        serializer = self.get_serializer(qs, many=True)
        return Response(
            {
                "session_id": clean_id,
                "count": qs.count(),
                "messages": serializer.data,
            },
            status=status.HTTP_200_OK,
        )


class ToolListView(generics.GenericAPIView):
    """
    Lists all registered tools and their schemas for the desktop UI.
    GET /chat/tools/
    """

    def get(self, request, *args, **kwargs):
        tools = []
        for name, tool in ToolRegistry.get_all().items():
            tools.append(
                {
                    "name": name,
                    "description": tool.description,
                    "category": tool.category.value,
                    "parameters": tool.parameters,
                }
            )
        return Response({"count": len(tools), "tools": tools}, status=status.HTTP_200_OK)


class EventStreamRenderer(BaseRenderer):
    media_type = "text/event-stream"
    format = "txt"
    charset = "utf-8"

    def render(self, data, accepted_media_type=None, renderer_context=None):
        return data


def _sse_pack(event_name: str, payload: dict) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


class AgentRunView(generics.GenericAPIView):
    """
    Runs the full server-driven multi-step Agent Loop and streams live SSE events
    (thinking, content, tool_start, tool_result, approval_required, human_action_required, run_complete).
    POST /chat/agent/run/
    """

    serializer_class = AgentRunSerializer
    renderer_classes = [EventStreamRenderer, JSONRenderer]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        orchestrator = AgentOrchestrator(approval_store=PendingApprovalStore)

        def event_stream():
            for ev_name, ev_data in orchestrator.run_user_turn(
                session_id=data.get("session_id", ""),
                user_message=data["message"],
                provider_name=data.get("provider", "deepseek"),
                attach_system_prompt=data.get("attach_system_prompt"),
                new_chat=data.get("new_chat", False),
                max_steps=data.get("max_steps", 12),
                timeout=data.get("timeout", 180.0),
            ):
                yield _sse_pack(ev_name, ev_data)

        resp = StreamingHttpResponse(event_stream(), content_type="text/event-stream; charset=utf-8")
        resp["Cache-Control"] = "no-cache"
        resp["X-Accel-Buffering"] = "no"
        return resp


class AgentApproveView(generics.GenericAPIView):
    """
    Applies user approve/deny decisions for pending tool calls and resumes
    the server-driven streaming Agent Loop.
    POST /chat/agent/approve/
    """

    serializer_class = AgentApproveSerializer
    renderer_classes = [EventStreamRenderer, JSONRenderer]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        orchestrator = AgentOrchestrator(approval_store=PendingApprovalStore)

        def event_stream():
            for ev_name, ev_data in orchestrator.resume_after_approval(
                session_id=data.get("session_id", ""),
                decisions=data["decisions"],
                executed_so_far=data.get("executed_so_far", []),
                provider_name=data.get("provider", "deepseek"),
                max_steps=data.get("max_steps", 12),
                timeout=data.get("timeout", 180.0),
            ):
                yield _sse_pack(ev_name, ev_data)

        resp = StreamingHttpResponse(event_stream(), content_type="text/event-stream; charset=utf-8")
        resp["Cache-Control"] = "no-cache"
        resp["X-Accel-Buffering"] = "no"
        return resp


class SessionCreateOrUpdateView(generics.GenericAPIView):
    """
    Lists all sessions (GET /chat/sessions/) or registers/updates a session with its
    project workspace and permission mode (POST /chat/sessions/).
    """
    serializer_class = ChatSessionSerializer

    def get(self, request, *args, **kwargs):
        sessions = ChatSession.objects.all().order_by("-updated_at")
        items = []
        for s in sessions:
            first_user = s.messages.filter(role="user").order_by("created_at", "id").first()
            title = ""
            if first_user and first_user.message:
                first_line = first_user.message.strip().splitlines()[0]
                title = first_line[:60] + ("…" if len(first_line) > 60 else "")
            items.append(
                {
                    "session_id": s.session_id,
                    "title": title,
                    "project_path": s.project_path,
                    "project_name": s.project_name,
                    "permission_mode": s.permission_mode,
                    "is_worktree_enabled": s.is_worktree_enabled,
                    "worktree_path": s.worktree_path,
                    "worktree_branch": s.worktree_branch,
                    "base_ref": s.base_ref,
                    "effective_path": s.effective_path,
                    "message_count": s.messages.count(),
                    "created_at": s.created_at.isoformat(),
                    "updated_at": s.updated_at.isoformat(),
                }
            )
        return Response({"count": len(items), "sessions": items}, status=status.HTTP_200_OK)

    def post(self, request, *args, **kwargs):
        data = request.data
        session_id = data.get("session_id", "").strip()

        if not session_id:
            return Response(
                {"error": "session_id is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        project_path = data.get("project_path", "").strip()
        project_name = data.get("project_name", "").strip()
        permission_mode = _safe_permission_mode(data.get("permission_mode", "bypass_permissions").strip()).value
        existing_session = ChatSession.objects.filter(session_id=session_id).first()

        # Preserve existing worktree state if caller omitted is_worktree_enabled on update
        if "is_worktree_enabled" in data:
            is_worktree_enabled = bool(data.get("is_worktree_enabled", False))
        elif existing_session:
            is_worktree_enabled = existing_session.is_worktree_enabled
        else:
            is_worktree_enabled = False

        base_ref_raw = (data.get("base_ref") or (existing_session.base_ref if existing_session else "HEAD")).strip() or "HEAD"
        try:
            base_ref = validate_git_ref(base_ref_raw, "base_ref")
        except ValueError as ref_err:
            return Response({"error": str(ref_err)}, status=status.HTTP_400_BAD_REQUEST)

        worktree_path = existing_session.worktree_path if (existing_session and is_worktree_enabled) else ""
        worktree_branch = existing_session.worktree_branch if (existing_session and is_worktree_enabled) else ""

        if is_worktree_enabled and project_path:
            wt_mgr = WorktreeManager(
                project_path,
                session_id,
                base_ref=base_ref,
                worktree_path=worktree_path or None,
                branch_name=worktree_branch or None,
            )
            if wt_mgr.is_git_repo():
                wt_res = wt_mgr.create_worktree()
                if wt_res.get("success"):
                    worktree_path = wt_res.get("worktree_path", "")
                    worktree_branch = wt_res.get("branch", "")
                    print(f"🌿 [Worktree Created] Isolated workspace at '{worktree_path}' on branch '{worktree_branch}'")
                else:
                    print(f"⚠️ [Worktree Creation Failed]: {wt_res.get('error')}")
                    is_worktree_enabled = False
                    worktree_path = ""
                    worktree_branch = ""
            else:
                print(f"ℹ️ [Worktree Skipped] Path '{project_path}' is not a Git repo. Standard workspace mode used.")
                is_worktree_enabled = False
                worktree_path = ""
                worktree_branch = ""

        if not project_name and project_path:
            clean_path = os.path.normpath(project_path)
            project_name = os.path.basename(clean_path) or "project"

        effective_workspace = worktree_path if (is_worktree_enabled and worktree_path) else project_path

        defaults = get_default_environment()
        env_os = data.get("os") or defaults["os"]
        env_shell = data.get("shell") or defaults["shell"]

        if project_path:
            prompt_params = {
                "os": env_os,
                "shell": env_shell,
                "working_directory": effective_workspace or defaults["working_directory"],
                "repository": project_name or defaults["repository"],
                "permission_mode": permission_mode,
                "has_tools": True,
            }
            system_prompt = build_system_prompt(prompt_params)
            filename = f"{project_name or 'project'}_system_prompt.md"
        else:
            # General / project-free chat session: no workspace tools prompt attached
            system_prompt = ""
            filename = ""

        session, created = ChatSession.objects.update_or_create(
            session_id=session_id,
            defaults={
                "project_path": project_path,
                "project_name": project_name,
                "os": env_os,
                "shell": env_shell,
                "permission_mode": permission_mode,
                "is_worktree_enabled": is_worktree_enabled,
                "worktree_path": worktree_path,
                "worktree_branch": worktree_branch,
                "base_ref": base_ref,
                "system_prompt": system_prompt,
            },
        )

        filename = f"{project_name or 'project'}_system_prompt.md" if project_path else ""

        print(f"[ChatSession] {'Created' if created else 'Updated'} session '{session_id}' for project '{project_name or 'General Chat'}' (Mode: {permission_mode} | Worktree: {is_worktree_enabled})")

        return Response(
            {
                "status": "created" if created else "updated",
                "exists": True,
                "session_id": session.session_id,
                "project_path": session.project_path,
                "project_name": session.project_name,
                "permission_mode": session.permission_mode,
                "is_worktree_enabled": session.is_worktree_enabled,
                "worktree_path": session.worktree_path,
                "worktree_branch": session.worktree_branch,
                "base_ref": session.base_ref,
                "effective_path": session.effective_path,
                "system_prompt": session.system_prompt,
                "filename": filename,
            },
            status=status.HTTP_200_OK,
        )


class SessionModeUpdateView(generics.GenericAPIView):
    """
    Updates the permission execution mode of an existing session.
    POST /chat/sessions/<session_id>/mode/
    """

    def post(self, request, session_id, *args, **kwargs):
        raw_mode = request.data.get("mode", "bypass_permissions")
        try:
            mode = PermissionMode(raw_mode).value
        except ValueError:
            valid_modes = [m.value for m in PermissionMode]
            return Response(
                {"error": f"Invalid permission mode '{raw_mode}'. Valid modes: {valid_modes}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        session = ChatSession.objects.filter(session_id=session_id.strip()).first()

        if not session:
            return Response({"error": "Session not found"}, status=status.HTTP_404_NOT_FOUND)

        session.permission_mode = mode

        # Rebuild prompt with new mode and effective workspace path (worktree if active)
        defaults = get_default_environment()
        prompt_params = {
            "os": session.os or defaults["os"],
            "shell": session.shell or defaults["shell"],
            "working_directory": session.effective_path or defaults["working_directory"],
            "repository": session.project_name or defaults["repository"],
            "permission_mode": mode,
            "has_tools": True,
        }
        session.system_prompt = build_system_prompt(prompt_params)
        session.save()

        print(f"[ChatSession] Switched mode to '{mode}' for session '{session_id}'")

        return Response(
            {
                "success": True,
                "session_id": session.session_id,
                "permission_mode": session.permission_mode,
                "system_prompt": session.system_prompt,
            },
            status=status.HTTP_200_OK,
        )


class ToolExecuteView(generics.GenericAPIView):
    """
    Executes one or multiple user-approved tools on the host using server-issued single-use
    approval tickets (approval_id). Prevents unapproved direct RCE bypassing permission modes.
    POST /chat/tools/execute/
    Payload:
      { "tools": [ {"approval_id": "...", "tool": "...", "params": {...}}, ... ], "session_id": "..." }
    """

    def post(self, request, *args, **kwargs):
        session_id = request.data.get("session_id", "")
        client_project_path = request.data.get("project_path", "")
        chat_session, project_path, mode = resolve_session_and_project_path(session_id, client_project_path)

        raw_tools = request.data.get("tools")
        if not raw_tools:
            single_approval_id = request.data.get("approval_id")
            single_tool = request.data.get("tool")
            single_params = request.data.get("params", {})
            if single_approval_id or single_tool:
                raw_tools = [{"approval_id": single_approval_id, "tool": single_tool, "params": single_params}]
            else:
                raw_tools = []

        if not raw_tools:
            return Response({"success": False, "error": "No tools provided for execution."}, status=status.HTTP_400_BAD_REQUEST)

        results = []
        chat_reply_blocks = []

        for item in raw_tools:
            approval_id = item.get("approval_id")
            approved = PendingApprovalStore.consume(approval_id, session_id=session_id)
            if not approved:
                t_name = item.get("tool", "unknown")
                err_msg = "Forbidden: missing, expired, or invalid approval_id."
                reply_dict = {
                    "tool_result": {
                        "tool": t_name,
                        "success": False,
                        "output": None,
                        "error": err_msg,
                    }
                }
                results.append({"tool": t_name, "params": {}, "result": reply_dict["tool_result"]})
                chat_reply_blocks.append(f"```json\n{json.dumps(reply_dict, indent=2, ensure_ascii=False)}\n```")
                continue

            # Execute ONLY the server-stored tool and workspace-confined params from the approval ticket
            t_name = approved["tool"]
            target_workspace = approved["project_path"] or project_path
            try:
                params = resolve_tool_params(t_name, approved["params"], target_workspace)
            except ValueError as path_err:
                reply_dict = {
                    "tool_result": {
                        "tool": t_name,
                        "success": False,
                        "output": None,
                        "error": str(path_err),
                    }
                }
                results.append({"tool": t_name, "params": {}, "result": reply_dict["tool_result"]})
                chat_reply_blocks.append(f"```json\n{json.dumps(reply_dict, indent=2, ensure_ascii=False)}\n```")
                continue

            print(f"⚡ [Manual Execution Approved] Tool: '{t_name}' | Project: '{target_workspace}' | Params: {params}")
            exec_res = ToolRegistry.execute_tool(t_name, params, mode=mode, bypass_approval=True)
            reply_dict = {
                "tool_result": {
                    "tool": t_name,
                    "success": exec_res.success,
                    "output": exec_res.output,
                    "error": exec_res.error
                }
            }
            results.append({"tool": t_name, "params": params, "result": reply_dict["tool_result"]})
            chat_reply_blocks.append(f"```json\n{json.dumps(reply_dict, indent=2, ensure_ascii=False)}\n```")

        full_chat_reply = "\n\n".join(chat_reply_blocks)
        first_output = results[0]["result"]["output"] if results else ""
        first_success = all(r["result"]["success"] for r in results) if results else False

        http_status = status.HTTP_200_OK if first_success or any(r["result"]["error"] != "Forbidden: missing, expired, or invalid approval_id." for r in results) else status.HTTP_403_FORBIDDEN

        return Response({
            "success": first_success,
            "results": results,
            "output": first_output,
            "chat_reply": full_chat_reply
        }, status=http_status)


class WorkspaceDiffView(generics.GenericAPIView):
    """
    Returns structured Git changes & per-file unified diffs for ANY session workspace
    (works for both standard Git repositories AND isolated Git worktrees).
    GET /chat/sessions/<session_id>/diff/
    """

    def get(self, request, session_id, *args, **kwargs):
        import subprocess

        session = ChatSession.objects.filter(session_id=session_id.strip()).first()
        if not session:
            return Response({"error": "Session not found"}, status=status.HTTP_404_NOT_FOUND)

        target_dir = session.effective_path
        if not target_dir or not os.path.isdir(target_dir):
            return Response(
                {
                    "is_git": False,
                    "has_workspace": bool(target_dir),
                    "branch": "",
                    "files": [],
                    "full_diff": "",
                    "stat": "",
                    "is_worktree_enabled": session.is_worktree_enabled,
                },
                status=status.HTTP_200_OK,
            )

        def _git(args):
            return subprocess.run(
                ["git", "-c", "core.quotepath=false"] + args,
                cwd=target_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )

        chk = _git(["rev-parse", "--is-inside-work-tree"])
        if chk.returncode != 0 or chk.stdout.strip() != "true":
            return Response(
                {
                    "is_git": False,
                    "has_workspace": True,
                    "workspace_path": target_dir,
                    "branch": "",
                    "files": [],
                    "full_diff": "",
                    "stat": "",
                    "is_worktree_enabled": session.is_worktree_enabled,
                },
                status=status.HTTP_200_OK,
            )

        branch = _git(["rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()
        files = []
        all_diffs = []

        # If worktree is enabled, compare against base_ref to include committed + uncommitted worktree changes
        if session.is_worktree_enabled and session.base_ref:
            base_ref = session.base_ref
            # Changed tracked files relative to base_ref
            ns = _git(["diff", "--name-status", base_ref, "--"])
            for line in ns.stdout.splitlines():
                parts = line.split("\t", 1)
                if len(parts) == 2:
                    st_code, rel_path = parts[0].strip(), parts[1].strip()
                    f_diff = _git(["diff", base_ref, "--", rel_path]).stdout.strip()
                    files.append({"path": rel_path, "status": st_code, "diff": f_diff})
                    if f_diff:
                        all_diffs.append(f_diff)
            stat_out = _git(["diff", "--stat", base_ref, "--"]).stdout.strip()
        else:
            # Standard Git repo: unstaged + staged changes vs HEAD (or index if no commits yet)
            has_head = _git(["rev-parse", "--verify", "HEAD"]).returncode == 0
            diff_target = ["HEAD", "--"] if has_head else ["--"]
            ns = _git(["diff", "--name-status"] + diff_target)
            for line in ns.stdout.splitlines():
                parts = line.split("\t", 1)
                if len(parts) == 2:
                    st_code, rel_path = parts[0].strip(), parts[1].strip()
                    f_diff = _git(["diff"] + diff_target + [rel_path]).stdout.strip()
                    files.append({"path": rel_path, "status": st_code, "diff": f_diff})
                    if f_diff:
                        all_diffs.append(f_diff)
            stat_out = _git(["diff", "--stat"] + diff_target).stdout.strip()

        # Also include untracked files (excluding .circle/)
        seen_paths = {f["path"] for f in files}
        st_porcelain = _git(["status", "--porcelain", "-uall"])
        for line in st_porcelain.stdout.splitlines():
            if line.startswith("?? "):
                rel_path = line[3:].strip().strip('"')
                if not rel_path or rel_path.startswith(".circle/") or rel_path in seen_paths:
                    continue
                full_p = os.path.join(target_dir, rel_path)
                if os.path.isdir(full_p):
                    continue
                nd = _git(["diff", "--no-index", "--", "/dev/null", rel_path]).stdout.strip()
                files.append({"path": rel_path, "status": "?", "diff": nd})
                if nd:
                    all_diffs.append(nd)

        return Response(
            {
                "is_git": True,
                "has_workspace": True,
                "workspace_path": target_dir,
                "branch": branch,
                "is_worktree_enabled": session.is_worktree_enabled,
                "worktree_branch": session.worktree_branch,
                "file_count": len(files),
                "files": files,
                "stat": stat_out,
                "full_diff": "\n\n".join(all_diffs),
            },
            status=status.HTTP_200_OK,
        )


class WorktreeStatusView(generics.GenericAPIView):
    """
    Returns the current status, branch, and uncommitted modifications of the session's isolated worktree.
    GET /chat/sessions/<session_id>/worktree/status/
    """

    def get(self, request, session_id, *args, **kwargs):
        session = ChatSession.objects.filter(session_id=session_id.strip()).first()
        if not session:
            return Response({"error": "Session not found"}, status=status.HTTP_404_NOT_FOUND)

        if not session.is_worktree_enabled or not session.project_path:
            return Response({
                "is_worktree_enabled": False,
                "session_id": session.session_id,
                "project_path": session.project_path,
                "effective_path": session.effective_path
            }, status=status.HTTP_200_OK)

        mgr = WorktreeManager(
            session.project_path,
            session.session_id,
            base_ref=session.base_ref,
            worktree_path=session.worktree_path or None,
            branch_name=session.worktree_branch or None,
        )
        status_data = mgr.get_status()
        status_data["session_id"] = session.session_id
        status_data["is_worktree_enabled"] = session.is_worktree_enabled
        status_data["worktree_path"] = session.worktree_path
        status_data["effective_path"] = session.effective_path

        return Response(status_data, status=status.HTTP_200_OK)


class WorktreeDiffView(generics.GenericAPIView):
    """
    Returns cumulative unified diff between the worktree branch/working changes and the base reference.
    GET /chat/sessions/<session_id>/worktree/diff/
    """

    def get(self, request, session_id, *args, **kwargs):
        session = ChatSession.objects.filter(session_id=session_id.strip()).first()
        if not session:
            return Response({"error": "Session not found"}, status=status.HTTP_404_NOT_FOUND)

        if not session.is_worktree_enabled or not session.worktree_path:
            return Response({
                "success": False,
                "error": "Worktree is not enabled for this session."
            }, status=status.HTTP_400_BAD_REQUEST)

        mgr = WorktreeManager(
            session.project_path,
            session.session_id,
            base_ref=session.base_ref,
            worktree_path=session.worktree_path or None,
            branch_name=session.worktree_branch or None,
        )
        diff_data = mgr.get_diff()
        return Response(diff_data, status=status.HTTP_200_OK)


class WorktreeMergeView(generics.GenericAPIView):
    """
    Merges isolated worktree changes back into the target branch of the main project repository.
    POST /chat/sessions/<session_id>/worktree/merge/
    Payload:
      { "strategy": "squash"|"ff"|"merge", "commit_message": "...", "target_branch": "main" }
    """

    def post(self, request, session_id, *args, **kwargs):
        session = ChatSession.objects.filter(session_id=session_id.strip()).first()
        if not session:
            return Response({"error": "Session not found"}, status=status.HTTP_404_NOT_FOUND)

        if not session.is_worktree_enabled or not session.worktree_path:
            return Response({
                "success": False,
                "error": "Worktree is not active for this session."
            }, status=status.HTTP_400_BAD_REQUEST)

        strategy = request.data.get("strategy", "squash")
        commit_message = request.data.get("commit_message")
        target_branch = request.data.get("target_branch")

        try:
            mgr = WorktreeManager(
                session.project_path,
                session.session_id,
                base_ref=session.base_ref,
                worktree_path=session.worktree_path or None,
                branch_name=session.worktree_branch or None,
            )
            merge_res = mgr.merge_worktree(
                strategy=strategy,
                commit_message=commit_message,
                target_branch=target_branch
            )
        except ValueError as val_err:
            return Response({"success": False, "error": str(val_err)}, status=status.HTTP_400_BAD_REQUEST)

        if merge_res.get("success"):
            # Update session state: worktree merged and cleaned up
            session.is_worktree_enabled = False
            session.worktree_path = ""
            session.worktree_branch = ""
            session.save()
            print(f"🌿 [Worktree Merged & Cleaned] Session '{session.session_id}' changes merged into '{merge_res.get('target_branch')}'")

        return Response(merge_res, status=status.HTTP_200_OK if merge_res.get("success") else status.HTTP_400_BAD_REQUEST)


class WorktreeDiscardView(generics.GenericAPIView):
    """
    Safely discards and cleans up the session's isolated worktree and deletes its branch.
    POST /chat/sessions/<session_id>/worktree/discard/
    """

    def post(self, request, session_id, *args, **kwargs):
        session = ChatSession.objects.filter(session_id=session_id.strip()).first()
        if not session:
            return Response({"error": "Session not found"}, status=status.HTTP_404_NOT_FOUND)

        if session.project_path:
            mgr = WorktreeManager(
                session.project_path,
                session.session_id,
                base_ref=session.base_ref,
                worktree_path=session.worktree_path or None,
                branch_name=session.worktree_branch or None,
            )
            discard_res = mgr.discard_worktree(delete_branch=True)
        else:
            discard_res = {"success": True, "message": "No project path associated with session."}

        session.is_worktree_enabled = False
        session.worktree_path = ""
        session.worktree_branch = ""
        session.save()

        print(f"🗑️ [Worktree Discarded] Session '{session.session_id}' isolated worktree cleared.")

        return Response(discard_res, status=status.HTTP_200_OK)
