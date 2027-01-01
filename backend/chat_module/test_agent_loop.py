import json
import os
import tempfile
import time
from typing import Any, Dict, List, Optional
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from providers_module.base import (
    Attachment,
    BaseChatProvider,
    BrowserStatus,
    ChatResponse,
    ChunkCallback,
    StreamChunk,
)
from providers_module.manager import ProviderManager
from tools_module import ToolRegistry
from tools_module.diff_utils import compute_tool_diff_preview

from .models import ChatMessage, ChatSession


def _parse_sse_stream(streaming_content) -> List[Dict[str, Any]]:
    raw = b"".join(streaming_content).decode("utf-8")
    events = []
    for block in raw.strip().split("\n\n"):
        if not block.strip():
            continue
        ev_name = ""
        ev_data = None
        for line in block.splitlines():
            if line.startswith("event: "):
                ev_name = line[7:].strip()
            elif line.startswith("data: "):
                ev_data = json.loads(line[6:])
        if ev_name:
            events.append({"event": ev_name, "data": ev_data})
    return events


class _ScriptedFakeProvider(BaseChatProvider):
    """Deterministic async fake provider to test multi-step AgentOrchestrator flows."""

    provider_name = "fake_agent_provider"

    def __init__(self, scripted_turns: List[Dict[str, Any]]) -> None:
        self.scripted_turns = list(scripted_turns)
        self.received_calls: List[Dict[str, Any]] = []

    async def start(self, headless: bool = False) -> BrowserStatus:
        return BrowserStatus(provider=self.provider_name, running=True, headless=headless, logged_in=True)

    async def stop(self) -> BrowserStatus:
        return BrowserStatus(provider=self.provider_name, running=False)

    async def get_status(self, check_auth: bool = True) -> BrowserStatus:
        return BrowserStatus(provider=self.provider_name, running=True, logged_in=True)

    async def check_logged_in(self) -> bool:
        return True

    async def open_new_chat(self) -> Dict[str, Any]:
        return {"url": "http://mock/new", "session_id": None}

    async def navigate_to_session(self, session_id: str) -> Dict[str, Any]:
        return {"url": f"http://mock/a/chat/s/{session_id}", "session_id": session_id}

    async def stop_generation(self) -> bool:
        return True

    async def send_message(
        self,
        text: str,
        *,
        session_id: Optional[str] = None,
        new_chat: bool = False,
        attachments: Optional[List[Attachment]] = None,
        on_chunk: Optional[ChunkCallback] = None,
        timeout: float = 180.0,
    ) -> ChatResponse:
        self.received_calls.append(
            {
                "text": text,
                "session_id": session_id,
                "new_chat": new_chat,
                "attachments": [a.filename for a in (attachments or [])],
            }
        )
        turn = self.scripted_turns.pop(0)

        if turn.get("human_action_required"):
            if on_chunk:
                on_chunk(
                    StreamChunk(
                        chunk_type="human_action_required",
                        delta="Verification required",
                        metadata={"reason": "verification_required", "url": "https://chat.deepseek.com/", "headless": True},
                    )
                )
            return ChatResponse(success=False, error="Verification required")

        thinking = turn.get("thinking", "")
        content = turn.get("content", "")
        sid = turn.get("session_id", session_id)

        if on_chunk:
            if thinking:
                on_chunk(
                    StreamChunk(
                        chunk_type="thinking",
                        delta=thinking,
                        accumulated_thinking=thinking,
                        accumulated_content="",
                        session_id=sid,
                    )
                )
            if content:
                on_chunk(
                    StreamChunk(
                        chunk_type="content",
                        delta=content,
                        accumulated_thinking=thinking,
                        accumulated_content=content,
                        session_id=sid,
                    )
                )
            on_chunk(
                StreamChunk(
                    chunk_type="done",
                    accumulated_thinking=thinking,
                    accumulated_content=content,
                    session_id=sid,
                    model="deepseek-reasoner",
                    metadata={"source": "network-stream", "url": f"https://chat.deepseek.com/a/chat/s/{sid}"},
                )
            )
        return ChatResponse(success=True, message=content, thinking=thinking or None, session_id=sid)


class Phase2ToolsAndMiddlewareTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = self.tmpdir.name
        os.makedirs(os.path.join(self.root, "src"), exist_ok=True)
        os.makedirs(os.path.join(self.root, "node_modules", "pkg"), exist_ok=True)

        with open(os.path.join(self.root, "src", "app.py"), "w", encoding="utf-8") as f:
            f.write("def greet():\n    return 'Hello Circle'\n")
        with open(os.path.join(self.root, "node_modules", "pkg", "ignored.js"), "w", encoding="utf-8") as f:
            f.write("Hello Circle inside node_modules\n")

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_grep_search_and_glob_files_skip_ignored_dirs(self):
        grep_res = ToolRegistry.execute_tool(
            "grep_search",
            {"query": "Hello Circle", "path": self.root},
            mode="manual",
        )
        self.assertTrue(grep_res.success)
        self.assertIn("src/app.py:2:", grep_res.output)
        self.assertNotIn("node_modules", grep_res.output)

        glob_res = ToolRegistry.execute_tool(
            "glob_files",
            {"pattern": "*.py", "path": self.root},
            mode="manual",
        )
        self.assertTrue(glob_res.success)
        self.assertIn("src/app.py", glob_res.output)

    def test_diff_preview_generation(self):
        target = os.path.join(self.root, "src", "app.py")
        diff = compute_tool_diff_preview(
            "edit_file",
            {"file_path": target, "old_string": "Hello Circle", "new_string": "Hello World"},
        )
        self.assertIsNotNone(diff)
        self.assertIn("-    return 'Hello Circle'", diff)
        self.assertIn("+    return 'Hello World'", diff)

    def test_local_desktop_cors_and_tool_list_api(self):
        # Local Electron / Vite origins allowed with CORS headers
        for origin in ("http://localhost:5173", "http://127.0.0.1:4173", "http://127.0.0.1:8000"):
            opt = self.client.options("/chat/tools/", HTTP_ORIGIN=origin)
            self.assertEqual(opt.status_code, 204)
            self.assertEqual(opt["Access-Control-Allow-Origin"], origin)

            res = self.client.get("/chat/tools/", HTTP_ORIGIN=origin)
            self.assertEqual(res.status_code, 200)
            names = [t["name"] for t in res.json()["tools"]]
            self.assertIn("grep_search", names)
            self.assertIn("glob_files", names)

        # Arbitrary external origin remains blocked
        bad = self.client.get("/chat/tools/", HTTP_ORIGIN="https://evil.example.com")
        self.assertEqual(bad.status_code, 403)

    def test_dsml_tool_call_parser_handles_deepseek_native_tags(self):
        from tools_module.parser import parse_tool_calls

        raw = (
            '<｜｜DSML｜｜ calls>\n'
            '<｜｜DSML｜｜ invoke name="read_file">\n'
            '<｜｜DSML｜｜ parameter name="params" string="false">{"file_path": "build.gradle"}</｜｜DSML｜｜ parameter>\n'
            '</｜｜DSML｜｜ invoke>\n'
            '<｜｜DSML｜｜ invoke name="bash">\n'
            '<｜｜DSML｜｜ parameter name="params" string="false">{"command": "git status", "cwd": "C:\\projects\\sample_app"}</｜｜DSML｜｜ parameter>\n'
            '</｜｜DSML｜｜ invoke>\n'
            '</｜｜DSML｜｜ calls>'
        )
        parsed = parse_tool_calls(raw)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["tool"], "read_file")
        self.assertEqual(parsed[0]["params"]["file_path"], "build.gradle")
        self.assertEqual(parsed[1]["tool"], "bash")
        self.assertEqual(parsed[1]["params"]["command"], "git status")


class Phase2AgentLoopTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = self.tmpdir.name
        with open(os.path.join(self.root, "hello.py"), "w", encoding="utf-8") as f:
            f.write("MSG = 'old'\n")

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_multistep_agent_loop_with_approval_and_resume(self):
        # Create session in manual mode (READ auto-runs, EDIT requires approval)
        create_res = self.client.post(
            "/chat/sessions/",
            {
                "session_id": "session_temp_01",
                "project_path": self.root,
                "project_name": "demo_app",
                "permission_mode": "manual",
                "is_worktree_enabled": False,
            },
            format="json",
        )
        self.assertEqual(create_res.status_code, 200)

        fake = _ScriptedFakeProvider(
            [
                # Step 1: Model calls grep_search (READ -> runs automatically!)
                {
                    "session_id": "ds-real-uuid-42",
                    "thinking": "Let me find MSG first.",
                    "content": '```json\n{"tool": "grep_search", "params": {"query": "MSG", "path": "."}}\n```',
                },
                # Step 2: Model receives grep result and requests edit_file (EDIT -> pauses for approval!)
                {
                    "session_id": "ds-real-uuid-42",
                    "thinking": "Now I will update hello.py.",
                    "content": '```json\n{"tool": "edit_file", "params": {"file_path": "hello.py", "old_string": "old", "new_string": "new"}}\n```',
                },
                # Step 3 (after approval): Model confirms completion
                {
                    "session_id": "ds-real-uuid-42",
                    "content": "Done! Updated MSG to 'new' in hello.py.",
                },
            ]
        )

        mgr = ProviderManager.get_instance()
        mgr.register_provider_class("fake_agent_provider", _ScriptedFakeProvider)
        mgr.set_provider_instance("fake_agent_provider", fake)

        # 1. Start agent run -> Step 1 auto-runs grep_search, Step 2 pauses for edit_file approval
        run_res = self.client.post(
            "/chat/agent/run/",
            {
                "session_id": "session_temp_01",
                "message": "Update MSG to new",
                "provider": "fake_agent_provider",
            },
            format="json",
            HTTP_ACCEPT="text/event-stream",
        )
        self.assertEqual(run_res.status_code, 200)
        events = _parse_sse_stream(run_res.streaming_content)
        ev_names = [e["event"] for e in events]

        # System prompt must have been attached on turn 1 only
        self.assertEqual(fake.received_calls[0]["attachments"], ["demo_app_system_prompt.md"])
        self.assertEqual(fake.received_calls[1]["attachments"], [])

        # Session placeholder must have been rebound to ds-real-uuid-42
        self.assertIn("session_bound", ev_names)
        self.assertTrue(ChatSession.objects.filter(session_id="ds-real-uuid-42").exists())

        # grep_search ran automatically and edit_file paused for approval with diff_preview
        self.assertIn("tool_result", ev_names)
        self.assertIn("approval_required", ev_names)
        self.assertIn("run_paused", ev_names)

        approval_ev = [e["data"] for e in events if e["event"] == "approval_required"][0]
        approval_item = approval_ev["approval_items"][0]
        self.assertEqual(approval_item["tool"], "edit_file")
        self.assertIn("-MSG = 'old'", approval_item["diff_preview"])
        self.assertIn("+MSG = 'new'", approval_item["diff_preview"])

        # File must still be untouched before approval
        with open(os.path.join(self.root, "hello.py"), "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "MSG = 'old'\n")

        # 2. User approves edit_file via /chat/agent/approve/ -> executes & completes!
        approve_res = self.client.post(
            "/chat/agent/approve/",
            {
                "session_id": "ds-real-uuid-42",
                "provider": "fake_agent_provider",
                "decisions": [
                    {
                        "approval_id": approval_item["approval_id"],
                        "approved": True,
                        "tool": "edit_file",
                    }
                ],
                "executed_so_far": approval_ev["executed_so_far"],
            },
            format="json",
        )
        self.assertEqual(approve_res.status_code, 200)
        resume_events = _parse_sse_stream(approve_res.streaming_content)
        resume_names = [e["event"] for e in resume_events]
        self.assertIn("tool_result", resume_names)
        self.assertIn("run_complete", resume_names)

        # File MUST now be edited on disk!
        with open(os.path.join(self.root, "hello.py"), "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "MSG = 'new'\n")

        # 3. Verify sessions list & messages history endpoints
        sess_list = self.client.get("/chat/sessions/")
        self.assertEqual(sess_list.status_code, 200)
        self.assertEqual(sess_list.json()["count"], 1)
        self.assertEqual(sess_list.json()["sessions"][0]["session_id"], "ds-real-uuid-42")

        msg_hist = self.client.get("/chat/sessions/ds-real-uuid-42/messages/")
        self.assertEqual(msg_hist.status_code, 200)
        self.assertGreaterEqual(msg_hist.json()["count"], 5)

        # 4. Verify session deletion
        del_res = self.client.delete("/chat/sessions/ds-real-uuid-42/")
        self.assertEqual(del_res.status_code, 200)
        self.assertFalse(ChatSession.objects.filter(session_id="ds-real-uuid-42").exists())

    def test_human_action_required_pauses_agent_run_cleanly(self):
        ChatSession.objects.create(
            session_id="sess_captcha_test",
            project_path=self.root,
            project_name="demo",
            permission_mode="manual",
        )
        fake = _ScriptedFakeProvider([{"human_action_required": True}])
        mgr = ProviderManager.get_instance()
        mgr.register_provider_class("fake_agent_provider", _ScriptedFakeProvider)
        mgr.set_provider_instance("fake_agent_provider", fake)

        res = self.client.post(
            "/chat/agent/run/",
            {
                "session_id": "sess_captcha_test",
                "message": "Hello",
                "provider": "fake_agent_provider",
            },
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        events = _parse_sse_stream(res.streaming_content)
        names = [e["event"] for e in events]
        self.assertIn("human_action_required", names)
        self.assertIn("run_paused", names)
        paused = [e["data"] for e in events if e["event"] == "run_paused"][0]
        self.assertEqual(paused["reason"], "human_action_required")

    def test_project_free_general_chat_and_workspace_diff_api(self):
        import subprocess

        # 1. Create a project-free general chat session
        gen_res = self.client.post(
            "/chat/sessions/",
            {
                "session_id": "session_general_01",
                "project_path": "",
                "project_name": "",
                "is_worktree_enabled": False,
            },
            format="json",
        )
        self.assertEqual(gen_res.status_code, 200)
        self.assertEqual(gen_res.json()["system_prompt"], "")

        fake = _ScriptedFakeProvider([{"session_id": "ds-general-1", "content": "سلام! چطور کمکت کنم؟"}])
        mgr = ProviderManager.get_instance()
        mgr.register_provider_class("fake_agent_provider", _ScriptedFakeProvider)
        mgr.set_provider_instance("fake_agent_provider", fake)

        run_res = self.client.post(
            "/chat/agent/run/",
            {
                "session_id": "session_general_01",
                "message": "سلام عمومی",
                "provider": "fake_agent_provider",
            },
            format="json",
            HTTP_ACCEPT="text/event-stream",
        )
        self.assertEqual(run_res.status_code, 200)
        _ = _parse_sse_stream(run_res.streaming_content)
        self.assertEqual(fake.received_calls[0]["attachments"], [])

        # Verify GET /chat/sessions/ returns first user message as title
        list_res = self.client.get("/chat/sessions/")
        self.assertEqual(list_res.status_code, 200)
        found = [s for s in list_res.json()["sessions"] if s["session_id"] == "ds-general-1"][0]
        self.assertEqual(found["title"], "سلام عمومی")

        # 2. Verify /chat/sessions/<id>/diff/ on a normal Git repo (without worktree)
        subprocess.run(["git", "init"], cwd=self.root, capture_output=True, check=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=self.root, capture_output=True, check=True)
        subprocess.run(["git", "config", "user.email", "t@t.local"], cwd=self.root, capture_output=True, check=True)
        subprocess.run(["git", "add", "hello.py"], cwd=self.root, capture_output=True, check=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=self.root, capture_output=True, check=True)

        with open(os.path.join(self.root, "hello.py"), "w", encoding="utf-8") as f:
            f.write("MSG = 'changed'\n")

        self.client.post(
            "/chat/sessions/",
            {
                "session_id": "sess_git_diff",
                "project_path": self.root,
                "project_name": "git_proj",
                "is_worktree_enabled": False,
            },
            format="json",
        )
        diff_res = self.client.get("/chat/sessions/sess_git_diff/diff/")
        self.assertEqual(diff_res.status_code, 200)
        diff_data = diff_res.json()
        self.assertTrue(diff_data["is_git"])
        self.assertEqual(len(diff_data["files"]), 1)
        self.assertEqual(diff_data["files"][0]["path"], "hello.py")
        self.assertIn("+MSG = 'changed'", diff_data["files"][0]["diff"])

    def test_app_settings_api_and_message_delay_applied_in_agent_loop(self):
        with tempfile.TemporaryDirectory() as settings_dir:
            with override_settings(DATA_DIR=settings_dir):
                # 1. Default settings should be 0, deepseek, and claude theme
                get_res = self.client.get("/chat/settings/")
                self.assertEqual(get_res.status_code, 200)
                self.assertEqual(get_res.json()["message_delay_seconds"], 0.0)
                self.assertEqual(get_res.json()["active_provider"], "deepseek")
                self.assertEqual(get_res.json()["theme"], "claude")

                # 2. Invalid negative, >300 delay, unknown provider, or unknown theme should be rejected
                bad_neg = self.client.post("/chat/settings/", {"message_delay_seconds": -2}, format="json")
                self.assertEqual(bad_neg.status_code, 400)
                bad_high = self.client.post("/chat/settings/", {"message_delay_seconds": 999}, format="json")
                self.assertEqual(bad_high.status_code, 400)
                bad_prov = self.client.post("/chat/settings/", {"active_provider": "unknown_ai"}, format="json")
                self.assertEqual(bad_prov.status_code, 400)
                bad_theme = self.client.post("/chat/settings/", {"theme": "neon_purple"}, format="json")
                self.assertEqual(bad_theme.status_code, 400)

                # 3. Update persisted settings (delay, jitter, provider, default mode, max_steps, theme)
                upd_res = self.client.post(
                    "/chat/settings/",
                    {
                        "message_delay_seconds": 0.35,
                        "random_jitter_seconds": 0.0,
                        "active_provider": "qwen",
                        "default_permission_mode": "manual",
                        "max_steps": 15,
                        "theme": "obsidian",
                    },
                    format="json",
                )
                self.assertEqual(upd_res.status_code, 200)
                self.assertEqual(upd_res.json()["message_delay_seconds"], 0.35)
                self.assertEqual(upd_res.json()["random_jitter_seconds"], 0.0)
                self.assertEqual(upd_res.json()["active_provider"], "qwen")
                self.assertEqual(upd_res.json()["default_permission_mode"], "manual")
                self.assertEqual(upd_res.json()["max_steps"], 15)
                self.assertEqual(upd_res.json()["theme"], "obsidian")

                get_again = self.client.get("/chat/settings/")
                self.assertEqual(get_again.json()["message_delay_seconds"], 0.35)
                self.assertEqual(get_again.json()["active_provider"], "qwen")
                self.assertEqual(get_again.json()["max_steps"], 15)
                self.assertEqual(get_again.json()["theme"], "obsidian")

                # Sessions created without explicit provider inherit active_provider ("qwen")
                sess_res = self.client.post(
                    "/chat/sessions/",
                    {
                        "session_id": "sess_qwen_inherited",
                        "project_path": "",
                        "project_name": "",
                    },
                    format="json",
                )
                self.assertEqual(sess_res.status_code, 200)
                self.assertEqual(sess_res.json()["provider"], "qwen")

                # 4. Run a 2-step agent loop and confirm delay fires before each step with status SSE event
                self.client.post(
                    "/chat/sessions/",
                    {
                        "session_id": "sess_delay_test",
                        "project_path": self.root,
                        "project_name": "delay_proj",
                        "permission_mode": "manual",
                        "is_worktree_enabled": False,
                    },
                    format="json",
                )
                fake = _ScriptedFakeProvider(
                    [
                        {
                            "session_id": "ds-delay-1",
                            "content": '```json\n{"tool": "list_dir", "params": {"path": "."}}\n```',
                        },
                        {
                            "session_id": "ds-delay-1",
                            "content": "All done after delay!",
                        },
                    ]
                )
                mgr = ProviderManager.get_instance()
                mgr.register_provider_class("fake_agent_provider", _ScriptedFakeProvider)
                mgr.set_provider_instance("fake_agent_provider", fake)

                t0 = time.monotonic()
                run_res = self.client.post(
                    "/chat/agent/run/",
                    {
                        "session_id": "sess_delay_test",
                        "message": "Check dir",
                        "provider": "fake_agent_provider",
                    },
                    format="json",
                    HTTP_ACCEPT="text/event-stream",
                )
                self.assertEqual(run_res.status_code, 200)
                events = _parse_sse_stream(run_res.streaming_content)
                elapsed = time.monotonic() - t0

                # Two turns * 0.35s delay => should take at least ~0.6s
                self.assertGreaterEqual(elapsed, 0.55)

                delay_statuses = [
                    e["data"]
                    for e in events
                    if e["event"] == "status" and "delay_remaining" in (e["data"] or {})
                ]
                self.assertGreaterEqual(len(delay_statuses), 2)
                steps_delayed = {d["step"] for d in delay_statuses}
                self.assertEqual(steps_delayed, {1, 2})
