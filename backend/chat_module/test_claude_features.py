import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from providers_module.manager import ProviderManager
from tools_module import ToolRegistry
from utils_module.commands import resolve_file_mentions
from utils_module.memory import (
    build_memory_prompt_section,
    delete_memory_entry,
    list_memory_entries,
    write_memory_entry,
)
from utils_module.utils import build_system_prompt

from .models import ChatMessage, ChatSession
from .test_agent_loop import _ScriptedFakeProvider, _parse_sse_stream


class ProjectMemoryAndAutoMemoryTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.tmpdir = tempfile.TemporaryDirectory()
        self.data_tmpdir = tempfile.TemporaryDirectory()
        self.root = self.tmpdir.name
        os.makedirs(os.path.join(self.root, ".circle", "rules"), exist_ok=True)

        with open(os.path.join(self.root, "CIRCLE.md"), "w", encoding="utf-8") as f:
            f.write("# Circle Rules\nAlways run pytest before committing.\n")
        with open(os.path.join(self.root, ".circle", "rules", "style.md"), "w", encoding="utf-8") as f:
            f.write("Use strict TypeScript types.\n")

    def tearDown(self):
        self.tmpdir.cleanup()
        self.data_tmpdir.cleanup()

    def test_circle_md_and_auto_memory_injected_into_system_prompt(self):
        with override_settings(DATA_DIR=Path(self.data_tmpdir.name)):
            write_memory_entry(
                key="api_conventions",
                title="API Conventions",
                memory_type="project",
                content="All endpoints return JSON with explicit status codes.",
                project_path=self.root,
                scope="project",
            )

            section = build_memory_prompt_section(self.root)
            self.assertIn("Always run pytest before committing.", section)
            self.assertIn("Use strict TypeScript types.", section)
            self.assertIn("api_conventions", section)
            self.assertIn("All endpoints return JSON", section)

            prompt = build_system_prompt({"working_directory": self.root, "repository": "demo"})
            self.assertIn("PROJECT & USER INSTRUCTIONS", prompt)
            self.assertIn("PERSISTENT AUTO-MEMORY", prompt)

    def test_memory_tools_and_rest_api(self):
        with override_settings(DATA_DIR=Path(self.data_tmpdir.name)):
            # Write via tool
            w_res = ToolRegistry.execute_tool(
                "memory_write",
                {
                    "key": "build_tip",
                    "title": "Build Tip",
                    "memory_type": "feedback",
                    "content": "Run npm run build:ui in desktop/.",
                    "scope": "project",
                    "_project_path": self.root,
                },
                mode="manual",
            )
            self.assertTrue(w_res.success)

            # Read via tool
            r_res = ToolRegistry.execute_tool(
                "memory_read",
                {"key": "build_tip", "scope": "project", "_project_path": self.root},
                mode="manual",
            )
            self.assertTrue(r_res.success)
            self.assertIn("npm run build:ui", r_res.output["content"])

            # Create session and test REST API
            ChatSession.objects.create(
                session_id="sess_mem_01",
                project_path=self.root,
                project_name="mem_demo",
            )
            resp = self.client.get("/chat/sessions/sess_mem_01/memory/")
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(any(e["key"] == "build_tip" for e in resp.data["entries"]))
            self.assertTrue(any("CIRCLE.md" in i["label"] for i in resp.data["instructions"]))

            # Delete via API
            del_resp = self.client.delete("/chat/sessions/sess_mem_01/memory/?key=build_tip&scope=project")
            self.assertEqual(del_resp.status_code, 200)
            self.assertTrue(del_resp.data["deleted"])
            self.assertEqual(len(list_memory_entries(self.root, scope="project")), 0)

            # Update CIRCLE.md via API
            save_md = self.client.post(
                "/chat/sessions/sess_mem_01/memory/",
                {"action": "save_circle_md", "content": "# Updated Circle MD\nNew rule here.\n"},
                format="json",
            )
            self.assertEqual(save_md.status_code, 200)
            self.assertIn("New rule here.", Path(self.root, "CIRCLE.md").read_text(encoding="utf-8"))
            self.assertFalse(delete_memory_entry("nonexistent", self.root, scope="project"))


class ContextCompactionTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.tmpdir = tempfile.TemporaryDirectory()
        self.data_tmpdir = tempfile.TemporaryDirectory()
        self.root = self.tmpdir.name

    def tearDown(self):
        self.tmpdir.cleanup()
        self.data_tmpdir.cleanup()

    def test_compact_then_next_turn_starts_fresh_thread_and_rebinds(self):
        with override_settings(DATA_DIR=Path(self.data_tmpdir.name)):
            session = ChatSession.objects.create(
                session_id="old-provider-uuid-111",
                provider="fake_agent_provider",
                project_path=self.root,
                project_name="compact_proj",
                permission_mode="bypass_permissions",
            )
            ChatMessage.objects.create(
                session=session,
                session_slug=session.session_id,
                role="user",
                message="Build auth system",
            )
            ChatMessage.objects.create(
                session=session,
                session_slug=session.session_id,
                role="assistant",
                message="Implemented JWT middleware in auth.py",
            )

            fake_provider = _ScriptedFakeProvider(
                [
                    # Turn 1: compaction response on existing thread
                    {
                        "session_id": "old-provider-uuid-111",
                        "content": "## 1. Primary Goal\nAuth system complete.\n## 5. Pending Tasks\nAdd refresh endpoint.",
                    },
                    # Turn 2: next user turn runs on fresh provider chat and gets brand-new UUID!
                    {
                        "session_id": "new-provider-uuid-222",
                        "content": "Continuing from compacted context — adding refresh endpoint now.",
                    },
                ]
            )
            mgr = ProviderManager.get_instance()
            mgr.register_provider_class("fake_agent_provider", _ScriptedFakeProvider)
            mgr.set_provider_instance("fake_agent_provider", fake_provider)

            compact_resp = self.client.post(
                "/chat/agent/compact/",
                {
                    "session_id": "old-provider-uuid-111",
                    "provider": "fake_agent_provider",
                    "instructions": "Focus on auth files",
                },
                format="json",
                HTTP_ACCEPT="text/event-stream",
            )
            self.assertEqual(compact_resp.status_code, 200)
            c_events = _parse_sse_stream(compact_resp.streaming_content)
            c_names = [e["event"] for e in c_events]
            self.assertIn("compact_start", c_names)
            self.assertIn("compact_complete", c_names)

            session.refresh_from_db()
            self.assertTrue(session.needs_fresh_chat)
            self.assertIn("Add refresh endpoint.", session.compacted_summary)
            self.assertTrue(ChatMessage.objects.filter(session=session, role="compact").exists())

            # Next user prompt should force new_chat=True, attach rebuilt system prompt with summary, and rebind!
            run_resp = self.client.post(
                "/chat/agent/run/",
                {
                    "session_id": "old-provider-uuid-111",
                    "provider": "fake_agent_provider",
                    "message": "Go ahead with the refresh endpoint",
                    "message_delay_seconds": 0,
                },
                format="json",
                HTTP_ACCEPT="text/event-stream",
            )
            self.assertEqual(run_resp.status_code, 200)
            r_events = _parse_sse_stream(run_resp.streaming_content)
            r_names = [e["event"] for e in r_events]
            self.assertIn("session_bound", r_names)
            self.assertIn("run_complete", r_names)

            # Verify provider call #2 opened a new chat and attached system prompt
            second_call = fake_provider.received_calls[1]
            self.assertTrue(second_call["new_chat"])
            self.assertIsNone(second_call["session_id"])
            self.assertTrue(len(second_call["attachments"]) == 1)

            session.refresh_from_db()
            self.assertEqual(session.session_id, "new-provider-uuid-222")
            self.assertFalse(session.needs_fresh_chat)
            self.assertIn("COMPACTED CONVERSATION CONTEXT", session.system_prompt)


class NewToolsAndInteractiveLoopTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.tmpdir = tempfile.TemporaryDirectory()
        self.data_tmpdir = tempfile.TemporaryDirectory()
        self.root = self.tmpdir.name

    def tearDown(self):
        self.tmpdir.cleanup()
        self.data_tmpdir.cleanup()

    def _use_fake_provider(self, scripted_turns):
        fake = _ScriptedFakeProvider(scripted_turns)
        mgr = ProviderManager.get_instance()
        mgr.register_provider_class("fake_agent_provider", _ScriptedFakeProvider)
        mgr.set_provider_instance("fake_agent_provider", fake)
        return fake

    def test_todo_write_emits_todo_update_and_persists(self):
        with override_settings(DATA_DIR=Path(self.data_tmpdir.name)):
            session = ChatSession.objects.create(
                session_id="sess_todo_01",
                provider="fake_agent_provider",
                project_path=self.root,
                project_name="todo_proj",
                permission_mode="manual",
            )
            self._use_fake_provider(
                [
                    {
                        "session_id": "sess_todo_01",
                        "content": (
                            '```json\n'
                            '{"tool": "todo_write", "params": {"todos": ['
                            '{"id": "1", "content": "Inspect code", "status": "completed"},'
                            '{"id": "2", "content": "Write fix", "status": "in_progress"}'
                            ']}}\n```'
                        ),
                    },
                    {
                        "session_id": "sess_todo_01",
                        "content": "Checklist updated!",
                    },
                ]
            )

            resp = self.client.post(
                "/chat/agent/run/",
                {
                    "session_id": "sess_todo_01",
                    "provider": "fake_agent_provider",
                    "message": "Track tasks",
                    "message_delay_seconds": 0,
                },
                format="json",
                HTTP_ACCEPT="text/event-stream",
            )
            events = _parse_sse_stream(resp.streaming_content)
            todo_evs = [e for e in events if e["event"] == "todo_update"]
            self.assertEqual(len(todo_evs), 1)
            self.assertEqual(len(todo_evs[0]["data"]["todos"]), 2)

            session.refresh_from_db()
            self.assertEqual(len(session.get_todos()), 2)

    def test_ask_user_question_pause_and_resume(self):
        with override_settings(DATA_DIR=Path(self.data_tmpdir.name)):
            ChatSession.objects.create(
                session_id="sess_q_01",
                provider="fake_agent_provider",
                project_path=self.root,
                project_name="q_proj",
                permission_mode="manual",
            )
            fake_provider = self._use_fake_provider(
                [
                    {
                        "session_id": "sess_q_01",
                        "content": (
                            '```json\n'
                            '{"tool": "ask_user_question", "params": {"questions": ['
                            '{"header": "DB", "question": "SQLite or Postgres?", "options": [{"label": "SQLite"}, {"label": "Postgres"}]}'
                            ']}}\n```'
                        ),
                    },
                    {
                        "session_id": "sess_q_01",
                        "content": "Great, proceeding with Postgres!",
                    },
                ]
            )

            resp1 = self.client.post(
                "/chat/agent/run/",
                {
                    "session_id": "sess_q_01",
                    "provider": "fake_agent_provider",
                    "message": "Set up database",
                    "message_delay_seconds": 0,
                },
                format="json",
                HTTP_ACCEPT="text/event-stream",
            )
            ev1 = _parse_sse_stream(resp1.streaming_content)
            q_ev = next(e for e in ev1 if e["event"] == "user_question_required")
            interaction_id = q_ev["data"]["interaction_id"]

            resp2 = self.client.post(
                "/chat/agent/answer/",
                {
                    "session_id": "sess_q_01",
                    "provider": "fake_agent_provider",
                    "interaction_id": interaction_id,
                    "answers": {"SQLite or Postgres?": "Postgres"},
                    "message_delay_seconds": 0,
                },
                format="json",
                HTTP_ACCEPT="text/event-stream",
            )
            ev2 = _parse_sse_stream(resp2.streaming_content)
            self.assertTrue(any(e["event"] == "run_complete" for e in ev2))
            self.assertIn("Postgres", fake_provider.received_calls[1]["text"])

    def test_exit_plan_mode_approval_switches_mode_and_resumes(self):
        with override_settings(DATA_DIR=Path(self.data_tmpdir.name)):
            session = ChatSession.objects.create(
                session_id="sess_plan_01",
                provider="fake_agent_provider",
                project_path=self.root,
                project_name="plan_proj",
                permission_mode="plan",
            )
            self._use_fake_provider(
                [
                    {
                        "session_id": "sess_plan_01",
                        "content": (
                            '```json\n'
                            '{"tool": "exit_plan_mode", "params": {"title": "Refactor Cache", "plan": "1. Add LRU cache\\n2. Test"}}\n```'
                        ),
                    },
                    {
                        "session_id": "sess_plan_01",
                        "content": "Plan approved — implementing now!",
                    },
                ]
            )

            resp1 = self.client.post(
                "/chat/agent/run/",
                {
                    "session_id": "sess_plan_01",
                    "provider": "fake_agent_provider",
                    "message": "Plan caching",
                    "message_delay_seconds": 0,
                },
                format="json",
                HTTP_ACCEPT="text/event-stream",
            )
            ev1 = _parse_sse_stream(resp1.streaming_content)
            p_ev = next(e for e in ev1 if e["event"] == "plan_review_required")
            self.assertEqual(p_ev["data"]["title"], "Refactor Cache")
            self.assertTrue(os.path.isfile(os.path.join(self.root, p_ev["data"]["plan_file"])))

            resp2 = self.client.post(
                "/chat/agent/plan-decision/",
                {
                    "session_id": "sess_plan_01",
                    "provider": "fake_agent_provider",
                    "interaction_id": p_ev["data"]["interaction_id"],
                    "approved": True,
                    "target_mode": "accept_edits",
                    "message_delay_seconds": 0,
                },
                format="json",
                HTTP_ACCEPT="text/event-stream",
            )
            ev2 = _parse_sse_stream(resp2.streaming_content)
            self.assertTrue(any(e["event"] == "mode_changed" and e["data"]["permission_mode"] == "accept_edits" for e in ev2))
            self.assertTrue(any(e["event"] == "run_complete" for e in ev2))

            session.refresh_from_db()
            self.assertEqual(session.permission_mode, "accept_edits")

    def test_web_fetch_blocks_ssrf_and_background_bash_lifecycle(self):
        # SSRF guard on localhost / private IP
        res_local = ToolRegistry.execute_tool("web_fetch", {"url": "http://127.0.0.1:8000/secret"}, mode="manual")
        self.assertFalse(res_local.success)
        self.assertIn("Blocked", res_local.error)

        res_scheme = ToolRegistry.execute_tool("web_fetch", {"url": "file:///etc/passwd"}, mode="manual")
        self.assertFalse(res_scheme.success)

        # Background bash start -> output -> kill
        cmd = f'"{sys.executable}" -c "import time, sys; print(\'BG_READY\', flush=True); time.sleep(10)"'
        bg_res = ToolRegistry.execute_tool("bash", {"command": cmd, "background": True, "cwd": self.root}, mode="bypass_permissions")
        self.assertTrue(bg_res.success)
        task_id = bg_res.output["task_id"]

        # Wait briefly for stdout line
        for _ in range(15):
            out_res = ToolRegistry.execute_tool("bash_output", {"task_id": task_id}, mode="manual")
            if "BG_READY" in (out_res.output.get("output") or ""):
                break
            time.sleep(0.1)
        self.assertIn("BG_READY", out_res.output.get("output", ""))

        # Kill task via tool
        kill_res = ToolRegistry.execute_tool("bash_kill", {"task_id": task_id}, mode="bypass_permissions")
        self.assertTrue(kill_res.success)
        self.assertTrue(kill_res.output["killed"])


class CommandsSkillsAndMentionsTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = self.tmpdir.name
        os.makedirs(os.path.join(self.root, "src"), exist_ok=True)
        os.makedirs(os.path.join(self.root, "node_modules", "ignored_pkg"), exist_ok=True)
        os.makedirs(os.path.join(self.root, ".circle", "commands"), exist_ok=True)
        os.makedirs(os.path.join(self.root, ".circle", "skills", "deploy-check"), exist_ok=True)

        with open(os.path.join(self.root, "src", "auth.py"), "w", encoding="utf-8") as f:
            f.write("def verify_token(tok):\n    return tok == 'ok'\n")
        with open(os.path.join(self.root, "node_modules", "ignored_pkg", "index.js"), "w", encoding="utf-8") as f:
            f.write("module.exports = 1;\n")
        with open(os.path.join(self.root, ".circle", "commands", "fix-bug.md"), "w", encoding="utf-8") as f:
            f.write("---\ndescription: Diagnose and fix a reported bug\nargument-hint: <issue>\n---\nInvestigate and fix: $ARGUMENTS\n")
        with open(os.path.join(self.root, ".circle", "skills", "deploy-check", "SKILL.md"), "w", encoding="utf-8") as f:
            f.write("---\nname: deploy-check\ndescription: Pre-release deployment checklist\n---\nVerify migrations and tests before release.\n")

        self.session = ChatSession.objects.create(
            session_id="sess_cmd_01",
            project_path=self.root,
            project_name="cmd_proj",
        )

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_commands_and_skills_discovery_and_expansion(self):
        resp = self.client.get("/chat/sessions/sess_cmd_01/commands/")
        self.assertEqual(resp.status_code, 200)
        names = {c["name"] for c in resp.data["commands"]}
        self.assertIn("compact", names)
        self.assertIn("init", names)
        self.assertIn("fix-bug", names)
        self.assertIn("deploy-check", names)

        exp = self.client.post(
            "/chat/sessions/sess_cmd_01/commands/expand/",
            {"name": "fix-bug", "arguments": "login 500 error"},
            format="json",
        )
        self.assertEqual(exp.status_code, 200)
        self.assertEqual(exp.data["expanded_prompt"], "Investigate and fix: login 500 error")

        sk_exp = self.client.post(
            "/chat/sessions/sess_cmd_01/commands/expand/",
            {"name": "deploy-check", "arguments": "v2.0"},
            format="json",
        )
        self.assertEqual(sk_exp.status_code, 200)
        self.assertIn("Verify migrations and tests before release.", sk_exp.data["expanded_prompt"])
        self.assertIn("v2.0", sk_exp.data["expanded_prompt"])

    def test_workspace_file_search_and_at_mentions(self):
        resp = self.client.get("/chat/sessions/sess_cmd_01/files/?q=auth")
        self.assertEqual(resp.status_code, 200)
        paths = [f["path"] for f in resp.data["files"]]
        self.assertIn("src/auth.py", paths)
        self.assertFalse(any("node_modules" in p for p in paths))

        augmented, mentions = resolve_file_mentions(
            "Please review @src/auth.py and ignore dev@example.com and @../../secret.txt",
            self.root,
        )
        self.assertEqual(len(mentions), 1)
        self.assertEqual(mentions[0]["path"], "src/auth.py")
        self.assertIn("def verify_token(tok):", augmented)

    def test_clear_session_endpoint(self):
        ChatMessage.objects.create(session=self.session, session_slug=self.session.session_id, role="user", message="hi")
        self.session.set_todos([{"id": "1", "content": "x", "status": "pending"}])
        self.session.save()

        resp = self.client.post("/chat/sessions/sess_cmd_01/clear/", {}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.data["cleared"])
        self.session.refresh_from_db()
        self.assertEqual(ChatMessage.objects.filter(session=self.session).count(), 0)
        self.assertEqual(self.session.get_todos(), [])
        self.assertTrue(self.session.needs_fresh_chat)
