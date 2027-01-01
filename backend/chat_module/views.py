import os
import sys
import json
import time
import secrets
import threading
from django.http import StreamingHttpResponse
from rest_framework import generics
from rest_framework.renderers import BaseRenderer, JSONRenderer
from rest_framework.response import Response
from rest_framework import status
from .models import ChatSession, ChatMessage
from .app_settings import SUPPORTED_PROVIDERS, get_active_provider, get_app_settings, update_app_settings
from .serializers import (
    ChatSessionSerializer,
    ChatMessageSerializer,
    AgentRunSerializer,
    AgentApproveSerializer,
    AgentCompactSerializer,
    AgentAnswerSerializer,
    AgentPlanDecisionSerializer,
    AppSettingsSerializer,
)
from .agent_loop import AgentOrchestrator, PendingInteractionStore
from utils_module.utils import build_system_prompt, get_default_environment
from utils_module.worktree import WorktreeManager, validate_git_ref
from utils_module.memory import (
    delete_memory_entry,
    get_memory_snapshot,
    write_memory_entry,
)
from utils_module.commands import (
    expand_slash_command,
    list_all_commands,
    list_workspace_files,
)
from tools_module import ToolRegistry, PermissionMode
from tools_module.builtin.bash import BackgroundProcessManager


class PendingApprovalStore:
    """
    In-memory store for single-use, short-lived server-issued tool approval tickets
    used by AgentOrchestrator's human-in-the-loop approval flow.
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
                        "provider": session.provider or "deepseek",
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
                        "todos": session.get_todos(),
                        "needs_fresh_chat": session.needs_fresh_chat,
                        "has_compacted_summary": bool(session.compacted_summary),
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


class AppSettingsView(generics.GenericAPIView):
    """
    Reads or updates global Circle Harness runtime settings (such as message_delay_seconds).
    GET  /chat/settings/
    POST /chat/settings/
    PATCH /chat/settings/
    """

    serializer_class = AppSettingsSerializer

    def get(self, request, *args, **kwargs):
        return Response(get_app_settings(), status=status.HTTP_200_OK)

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = update_app_settings(serializer.validated_data)
        return Response(updated, status=status.HTTP_200_OK)

    def patch(self, request, *args, **kwargs):
        return self.post(request, *args, **kwargs)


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

        orchestrator = AgentOrchestrator(
            approval_store=PendingApprovalStore,
            interaction_store=PendingInteractionStore,
        )

        def event_stream():
            for ev_name, ev_data in orchestrator.run_user_turn(
                session_id=data.get("session_id", ""),
                user_message=data["message"],
                provider_name=data.get("provider", "deepseek"),
                attach_system_prompt=data.get("attach_system_prompt"),
                new_chat=data.get("new_chat", False),
                max_steps=data.get("max_steps"),
                timeout=data.get("timeout", 180.0),
                message_delay_seconds=data.get("message_delay_seconds"),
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

        orchestrator = AgentOrchestrator(
            approval_store=PendingApprovalStore,
            interaction_store=PendingInteractionStore,
        )

        def event_stream():
            for ev_name, ev_data in orchestrator.resume_after_approval(
                session_id=data.get("session_id", ""),
                decisions=data["decisions"],
                executed_so_far=data.get("executed_so_far", []),
                provider_name=data.get("provider", "deepseek"),
                max_steps=data.get("max_steps"),
                timeout=data.get("timeout", 180.0),
                message_delay_seconds=data.get("message_delay_seconds"),
            ):
                yield _sse_pack(ev_name, ev_data)

        resp = StreamingHttpResponse(event_stream(), content_type="text/event-stream; charset=utf-8")
        resp["Cache-Control"] = "no-cache"
        resp["X-Accel-Buffering"] = "no"
        return resp


class AgentCompactView(generics.GenericAPIView):
    """
    Compacts a session's conversation into a dense engineering handoff summary
    and schedules a fresh provider chat thread for the next turn.
    POST /chat/agent/compact/
    """

    serializer_class = AgentCompactSerializer
    renderer_classes = [EventStreamRenderer, JSONRenderer]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        orchestrator = AgentOrchestrator(
            approval_store=PendingApprovalStore,
            interaction_store=PendingInteractionStore,
        )

        def event_stream():
            for ev_name, ev_data in orchestrator.compact_session(
                session_id=data["session_id"],
                provider_name=data.get("provider", "deepseek"),
                instructions=data.get("instructions", ""),
                timeout=data.get("timeout", 180.0),
            ):
                yield _sse_pack(ev_name, ev_data)

        resp = StreamingHttpResponse(event_stream(), content_type="text/event-stream; charset=utf-8")
        resp["Cache-Control"] = "no-cache"
        resp["X-Accel-Buffering"] = "no"
        return resp


class AgentAnswerView(generics.GenericAPIView):
    """
    Submits structured user answers for a pending `ask_user_question` tool call
    and resumes the streaming Agent Loop.
    POST /chat/agent/answer/
    """

    serializer_class = AgentAnswerSerializer
    renderer_classes = [EventStreamRenderer, JSONRenderer]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        orchestrator = AgentOrchestrator(
            approval_store=PendingApprovalStore,
            interaction_store=PendingInteractionStore,
        )

        def event_stream():
            for ev_name, ev_data in orchestrator.resume_after_question(
                session_id=data["session_id"],
                interaction_id=data["interaction_id"],
                answers=data["answers"],
                executed_so_far=data.get("executed_so_far", []),
                provider_name=data.get("provider", "deepseek"),
                max_steps=data.get("max_steps"),
                timeout=data.get("timeout", 180.0),
                message_delay_seconds=data.get("message_delay_seconds"),
            ):
                yield _sse_pack(ev_name, ev_data)

        resp = StreamingHttpResponse(event_stream(), content_type="text/event-stream; charset=utf-8")
        resp["Cache-Control"] = "no-cache"
        resp["X-Accel-Buffering"] = "no"
        return resp


class AgentPlanDecisionView(generics.GenericAPIView):
    """
    Applies user approve/revise decision for a pending `exit_plan_mode` plan review
    and resumes the streaming Agent Loop.
    POST /chat/agent/plan-decision/
    """

    serializer_class = AgentPlanDecisionSerializer
    renderer_classes = [EventStreamRenderer, JSONRenderer]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        orchestrator = AgentOrchestrator(
            approval_store=PendingApprovalStore,
            interaction_store=PendingInteractionStore,
        )

        def event_stream():
            for ev_name, ev_data in orchestrator.resume_after_plan_decision(
                session_id=data["session_id"],
                interaction_id=data["interaction_id"],
                approved=data.get("approved", True),
                target_mode=data.get("target_mode", "accept_edits"),
                feedback=data.get("feedback", ""),
                executed_so_far=data.get("executed_so_far", []),
                provider_name=data.get("provider", "deepseek"),
                max_steps=data.get("max_steps"),
                timeout=data.get("timeout", 180.0),
                message_delay_seconds=data.get("message_delay_seconds"),
            ):
                yield _sse_pack(ev_name, ev_data)

        resp = StreamingHttpResponse(event_stream(), content_type="text/event-stream; charset=utf-8")
        resp["Cache-Control"] = "no-cache"
        resp["X-Accel-Buffering"] = "no"
        return resp


class SessionMemoryView(generics.GenericAPIView):
    """
    Inspects, saves, or deletes project instructions (`CIRCLE.md`) and persistent Auto-Memory entries.
    GET    /chat/sessions/<session_id>/memory/
    POST   /chat/sessions/<session_id>/memory/
    DELETE /chat/sessions/<session_id>/memory/
    """

    def _get_project_path(self, session_id: str) -> str:
        session = ChatSession.objects.filter(session_id=session_id.strip()).first()
        return session.effective_path if session else ""

    def get(self, request, session_id, *args, **kwargs):
        project_path = self._get_project_path(session_id)
        return Response(get_memory_snapshot(project_path), status=status.HTTP_200_OK)

    def post(self, request, session_id, *args, **kwargs):
        project_path = self._get_project_path(session_id)
        action = str(request.data.get("action") or "upsert").strip().lower()

        if action == "save_circle_md":
            if not project_path or not os.path.isdir(project_path):
                return Response(
                    {"error": "No valid project workspace linked to this session."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            content = str(request.data.get("content") or "")
            target = os.path.join(project_path, "CIRCLE.md")
            try:
                with open(target, "w", encoding="utf-8") as f:
                    f.write(content)
            except OSError as exc:
                return Response({"error": f"Failed to write CIRCLE.md: {exc}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
            return Response(
                {"saved": True, "path": target, "snapshot": get_memory_snapshot(project_path)},
                status=status.HTTP_200_OK,
            )

        try:
            saved = write_memory_entry(
                key=str(request.data.get("key") or ""),
                content=str(request.data.get("content") or ""),
                title=str(request.data.get("title") or ""),
                memory_type=str(request.data.get("memory_type") or request.data.get("type") or "project"),
                description=str(request.data.get("description") or ""),
                project_path=project_path,
                scope=str(request.data.get("scope") or "project"),
            )
            return Response(
                {"saved": True, "entry": saved, "snapshot": get_memory_snapshot(project_path)},
                status=status.HTTP_200_OK,
            )
        except ValueError as err:
            return Response({"error": str(err)}, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, session_id, *args, **kwargs):
        project_path = self._get_project_path(session_id)
        key = str(request.query_params.get("key") or request.data.get("key") or "").strip()
        scope = str(request.query_params.get("scope") or request.data.get("scope") or "project").strip()
        if not key:
            return Response({"error": "'key' is required."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            deleted = delete_memory_entry(key=key, project_path=project_path, scope=scope)
        except ValueError as err:
            return Response({"error": str(err)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {"deleted": deleted, "snapshot": get_memory_snapshot(project_path)},
            status=status.HTTP_200_OK,
        )


class SessionCommandsView(generics.GenericAPIView):
    """
    Lists built-in slash commands, custom `.circle/commands/*.md` commands, and `SKILL.md` skills.
    GET /chat/sessions/<session_id>/commands/
    """

    def get(self, request, session_id, *args, **kwargs):
        session = ChatSession.objects.filter(session_id=session_id.strip()).first()
        project_path = session.effective_path if session else ""
        commands = list_all_commands(project_path=project_path, include_template=False)
        return Response({"count": len(commands), "commands": commands}, status=status.HTTP_200_OK)


class SessionCommandExpandView(generics.GenericAPIView):
    """
    Expands a slash command or skill template with user arguments.
    POST /chat/sessions/<session_id>/commands/expand/
    """

    def post(self, request, session_id, *args, **kwargs):
        session = ChatSession.objects.filter(session_id=session_id.strip()).first()
        project_path = session.effective_path if session else ""
        name = str(request.data.get("name") or "").strip()
        arguments = str(request.data.get("arguments") or "")
        expanded = expand_slash_command(name, arguments=arguments, project_path=project_path)
        if not expanded:
            return Response({"error": f"Unknown command '/{name}'."}, status=status.HTTP_404_NOT_FOUND)
        return Response(expanded, status=status.HTTP_200_OK)


class SessionFilesView(generics.GenericAPIView):
    """
    Lists workspace files and folders matching a query for `@file` autocomplete.
    GET /chat/sessions/<session_id>/files/?q=<query>&limit=50
    """

    def get(self, request, session_id, *args, **kwargs):
        session = ChatSession.objects.filter(session_id=session_id.strip()).first()
        if not session or not session.effective_path:
            return Response({"count": 0, "files": []}, status=status.HTTP_200_OK)
        query = str(request.query_params.get("q") or "")
        try:
            limit = int(request.query_params.get("limit") or 50)
        except ValueError:
            limit = 50
        files = list_workspace_files(session.effective_path, query=query, limit=limit)
        return Response({"count": len(files), "files": files}, status=status.HTTP_200_OK)


class SessionClearView(generics.GenericAPIView):
    """
    Clears messages and resets the provider thread for `/clear`, keeping project & worktree intact.
    POST /chat/sessions/<session_id>/clear/
    """

    def post(self, request, session_id, *args, **kwargs):
        session = ChatSession.objects.filter(session_id=session_id.strip()).first()
        if not session:
            return Response({"error": "Session not found"}, status=status.HTTP_404_NOT_FOUND)
        ChatMessage.objects.filter(session=session).delete()
        session.compacted_summary = ""
        session.needs_fresh_chat = True
        session.todos_json = "[]"
        session.active_plan_json = ""
        session.save(update_fields=["compacted_summary", "needs_fresh_chat", "todos_json", "active_plan_json", "updated_at"])
        return Response({"cleared": True, "session_id": session.session_id}, status=status.HTTP_200_OK)


class BackgroundTasksView(generics.GenericAPIView):
    """
    Lists or terminates background bash tasks launched by the agent.
    GET  /chat/tasks/
    POST /chat/tasks/  { "action": "kill", "task_id": "bg_..." }
    """

    def get(self, request, *args, **kwargs):
        tasks = BackgroundProcessManager.list_all()
        return Response({"count": len(tasks), "tasks": tasks}, status=status.HTTP_200_OK)

    def post(self, request, *args, **kwargs):
        action = str(request.data.get("action") or "").strip().lower()
        task_id = str(request.data.get("task_id") or "").strip()
        if action == "kill" and task_id:
            res = BackgroundProcessManager.kill(task_id)
            if not res:
                return Response({"error": f"Task '{task_id}' not found."}, status=status.HTTP_404_NOT_FOUND)
            return Response({"killed": True, "task": res}, status=status.HTTP_200_OK)
        return Response({"error": "Unsupported action. Use action='kill' with task_id."}, status=status.HTTP_400_BAD_REQUEST)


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
                    "provider": s.provider or "deepseek",
                    "title": title,
                    "project_path": s.project_path,
                    "project_name": s.project_name,
                    "permission_mode": s.permission_mode,
                    "is_worktree_enabled": s.is_worktree_enabled,
                    "worktree_path": s.worktree_path,
                    "worktree_branch": s.worktree_branch,
                    "base_ref": s.base_ref,
                    "effective_path": s.effective_path,
                    "todos": s.get_todos(),
                    "needs_fresh_chat": s.needs_fresh_chat,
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

        raw_provider = str(data.get("provider") or "").strip().lower()
        if raw_provider in SUPPORTED_PROVIDERS:
            provider = raw_provider
        elif existing_session and existing_session.provider:
            provider = existing_session.provider
        else:
            provider = get_active_provider()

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
                "provider": provider,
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
                "provider": session.provider or "deepseek",
                "project_path": session.project_path,
                "project_name": session.project_name,
                "permission_mode": session.permission_mode,
                "is_worktree_enabled": session.is_worktree_enabled,
                "worktree_path": session.worktree_path,
                "worktree_branch": session.worktree_branch,
                "base_ref": session.base_ref,
                "effective_path": session.effective_path,
                "todos": session.get_todos(),
                "needs_fresh_chat": session.needs_fresh_chat,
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
