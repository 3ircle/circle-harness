import json
import os
import subprocess
import tempfile
from django.test import TestCase, Client
from rest_framework.test import APIClient

from chat_module.agent_loop import resolve_workspace_tool_params
from chat_module.models import ChatSession
from tools_module import ToolRegistry
from tools_module.permissions import PermissionManager, PermissionMode, ToolCategory
from utils_module.worktree import WorktreeManager, safe_rmtree


class PermissionManagerTestCase(TestCase):
    def test_bypass_permissions_mode(self):
        res = PermissionManager.check_permission(ToolCategory.EXECUTE, PermissionMode.BYPASS_PERMISSIONS)
        self.assertTrue(res["allowed"])
        self.assertFalse(res["requires_approval"])

    def test_accept_edits_mode(self):
        res_read = PermissionManager.check_permission(ToolCategory.READ, PermissionMode.ACCEPT_EDITS)
        self.assertTrue(res_read["allowed"])
        self.assertFalse(res_read["requires_approval"])

        res_edit = PermissionManager.check_permission(ToolCategory.EDIT, PermissionMode.ACCEPT_EDITS)
        self.assertTrue(res_edit["allowed"])
        self.assertFalse(res_edit["requires_approval"])

        res_exec = PermissionManager.check_permission(ToolCategory.EXECUTE, PermissionMode.ACCEPT_EDITS)
        self.assertTrue(res_exec["allowed"])
        self.assertTrue(res_exec["requires_approval"])

    def test_manual_mode(self):
        res_read = PermissionManager.check_permission(ToolCategory.READ, PermissionMode.MANUAL)
        self.assertTrue(res_read["allowed"])
        self.assertFalse(res_read["requires_approval"])

        res_edit = PermissionManager.check_permission(ToolCategory.EDIT, PermissionMode.MANUAL)
        self.assertTrue(res_edit["requires_approval"])

        res_exec = PermissionManager.check_permission(ToolCategory.EXECUTE, PermissionMode.MANUAL)
        self.assertTrue(res_exec["requires_approval"])

    def test_plan_mode(self):
        res_read = PermissionManager.check_permission(ToolCategory.READ, PermissionMode.PLAN)
        self.assertTrue(res_read["allowed"])
        self.assertFalse(res_read["requires_approval"])

        res_edit = PermissionManager.check_permission(ToolCategory.EDIT, PermissionMode.PLAN)
        self.assertTrue(res_edit["requires_approval"])

        res_exec = PermissionManager.check_permission(ToolCategory.EXECUTE, PermissionMode.PLAN)
        self.assertTrue(res_exec["requires_approval"])


class WorktreeManagerTestCase(TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        subprocess.run(["git", "init"], cwd=self.temp_dir, capture_output=True, check=True)
        subprocess.run(["git", "config", "user.name", "Test User"], cwd=self.temp_dir, capture_output=True, check=True)
        subprocess.run(["git", "config", "user.email", "test@test.local"], cwd=self.temp_dir, capture_output=True, check=True)

        readme_path = os.path.join(self.temp_dir, "README.md")
        with open(readme_path, "w", encoding="utf-8") as f:
            f.write("# Test Repo\n")
        subprocess.run(["git", "add", "README.md"], cwd=self.temp_dir, capture_output=True, check=True)
        subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=self.temp_dir, capture_output=True, check=True)

    def tearDown(self):
        safe_rmtree(self.temp_dir)

    def test_is_git_repo(self):
        mgr = WorktreeManager(self.temp_dir, "sess_1")
        self.assertTrue(mgr.is_git_repo())

        non_git = tempfile.mkdtemp()
        try:
            non_mgr = WorktreeManager(non_git, "sess_non")
            self.assertFalse(non_mgr.is_git_repo())
        finally:
            safe_rmtree(non_git)

    def test_worktree_creation_and_isolation(self):
        mgr = WorktreeManager(self.temp_dir, "test_isolation_session")
        res = mgr.create_worktree()
        self.assertTrue(res["success"])
        self.assertTrue(os.path.exists(res["worktree_path"]))

        gitignore_path = os.path.join(self.temp_dir, ".gitignore")
        self.assertTrue(os.path.exists(gitignore_path))
        with open(gitignore_path, "r", encoding="utf-8") as f:
            self.assertIn(".circle/", f.read())

        isolated_file = os.path.join(res["worktree_path"], "new_feature.py")
        with open(isolated_file, "w", encoding="utf-8") as f:
            f.write("print('Isolated in worktree')\n")

        main_file = os.path.join(self.temp_dir, "new_feature.py")
        self.assertFalse(os.path.exists(main_file))

        diff_res = mgr.get_diff()
        self.assertTrue(diff_res["success"])
        self.assertIn("new_feature.py", diff_res["diff"])

        merge_res = mgr.merge_worktree(strategy="squash", commit_message="Merged isolated feature")
        self.assertTrue(merge_res["success"])
        self.assertTrue(os.path.exists(main_file))
        self.assertFalse(os.path.exists(res["worktree_path"]))

    def test_discard_worktree(self):
        mgr = WorktreeManager(self.temp_dir, "discard_session")
        res = mgr.create_worktree()
        self.assertTrue(res["success"])
        self.assertTrue(os.path.exists(res["worktree_path"]))

        discard_res = mgr.discard_worktree(delete_branch=True)
        self.assertTrue(discard_res["success"])
        self.assertFalse(os.path.exists(res["worktree_path"]))


class WorktreeApiTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        self.temp_dir = tempfile.mkdtemp()
        subprocess.run(["git", "init"], cwd=self.temp_dir, capture_output=True, check=True)
        subprocess.run(["git", "config", "user.name", "Test User"], cwd=self.temp_dir, capture_output=True, check=True)
        subprocess.run(["git", "config", "user.email", "test@test.local"], cwd=self.temp_dir, capture_output=True, check=True)
        with open(os.path.join(self.temp_dir, "file.txt"), "w", encoding="utf-8") as f:
            f.write("Initial")
        subprocess.run(["git", "add", "file.txt"], cwd=self.temp_dir, capture_output=True, check=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=self.temp_dir, capture_output=True, check=True)

    def tearDown(self):
        safe_rmtree(self.temp_dir)

    def test_session_creation_with_worktree_and_merge_api(self):
        session_id = "session_api_wt_test"
        payload = {
            "session_id": session_id,
            "project_path": self.temp_dir,
            "project_name": "test_repo",
            "is_worktree_enabled": True,
        }
        res = self.client.post("/chat/sessions/", data=json.dumps(payload), content_type="application/json")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["is_worktree_enabled"])
        self.assertTrue(os.path.exists(data["worktree_path"]))

        # Execute write_file scoped to the isolated worktree path
        resolved = resolve_workspace_tool_params(
            "write_file",
            {"file_path": "isolated.py", "content": "x = 1"},
            data["effective_path"],
        )
        exec_res = ToolRegistry.execute_tool("write_file", resolved, mode="bypass_permissions")
        self.assertTrue(exec_res.success)

        file_in_worktree = os.path.join(data["worktree_path"], "isolated.py")
        file_in_main = os.path.join(self.temp_dir, "isolated.py")
        self.assertTrue(os.path.exists(file_in_worktree))
        self.assertFalse(os.path.exists(file_in_main))

        status_res = self.client.get(f"/chat/sessions/{session_id}/worktree/status/")
        self.assertEqual(status_res.status_code, 200)
        self.assertTrue(status_res.json()["is_worktree_active"])

        diff_res = self.client.get(f"/chat/sessions/{session_id}/worktree/diff/")
        self.assertEqual(diff_res.status_code, 200)
        self.assertIn("isolated.py", diff_res.json()["diff"])

        merge_res = self.client.post(
            f"/chat/sessions/{session_id}/worktree/merge/",
            data=json.dumps({"strategy": "squash"}),
            content_type="application/json",
        )
        self.assertEqual(merge_res.status_code, 200)
        self.assertTrue(merge_res.json()["success"])
        self.assertTrue(os.path.exists(file_in_main))


class SessionAndWorkspaceTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.tmpdir = tempfile.TemporaryDirectory()
        self.project_path = self.tmpdir.name

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_resolve_workspace_tool_params_resolves_relative_bash_cwd(self):
        params = resolve_workspace_tool_params("bash", {"command": "echo hi", "cwd": "sub/dir"}, self.project_path)
        expected = os.path.normpath(os.path.join(self.project_path, "sub/dir"))
        self.assertEqual(params["cwd"], expected)

    def test_session_mode_update_validates_mode_and_uses_effective_path(self):
        wt_dir = os.path.join(self.project_path, "wt")
        os.makedirs(wt_dir, exist_ok=True)
        ChatSession.objects.create(
            session_id="sess-mode-test",
            project_path=self.project_path,
            project_name="demo",
            is_worktree_enabled=True,
            worktree_path=wt_dir,
            worktree_branch="circle/session-1234",
        )
        bad_res = self.client.post("/chat/sessions/sess-mode-test/mode/", {"mode": "invalid_mode"}, format="json")
        self.assertEqual(bad_res.status_code, 400)

        ok_res = self.client.post("/chat/sessions/sess-mode-test/mode/", {"mode": "plan"}, format="json")
        self.assertEqual(ok_res.status_code, 200)
        self.assertIn(wt_dir, ok_res.data["system_prompt"])

    def test_builtin_tool_edge_cases(self):
        test_file = os.path.join(self.project_path, "sample.txt")
        with open(test_file, "w", encoding="utf-8") as f:
            f.write("hello world")

        res = ToolRegistry.execute_tool(
            "edit_file",
            {"file_path": test_file, "old_string": "", "new_string": "X"},
            mode="bypass_permissions",
        )
        self.assertFalse(res.success)
        self.assertIn("empty", res.error.lower())

        read_res = ToolRegistry.execute_tool(
            "read_file",
            {"file_path": test_file, "offset": None, "limit": None},
            mode="bypass_permissions",
        )
        self.assertTrue(read_res.success)
        self.assertIn("hello world", read_res.output)

        write_res = ToolRegistry.execute_tool(
            "write_file",
            {"file_path": self.project_path, "content": "abc"},
            mode="bypass_permissions",
        )
        self.assertFalse(write_res.success)


class SecurityAuditRemediationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.tmpdir = tempfile.TemporaryDirectory()
        self.project_path = self.tmpdir.name
        self.session = ChatSession.objects.create(
            session_id="sec_test_session",
            project_path=self.project_path,
            project_name="sec_proj",
            permission_mode="bypass_permissions",
        )

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_blocks_cross_origin_and_extension_origins_and_form_posts(self):
        # Cross-origin web request blocked
        res_origin = self.client.get(
            "/chat/sessions/",
            HTTP_ORIGIN="https://evil.example.com",
        )
        self.assertEqual(res_origin.status_code, 403)

        # Legacy Chrome extension origin is no longer allowed
        res_ext = self.client.get(
            "/chat/sessions/",
            HTTP_ORIGIN="chrome-extension://abcdefghijklmnop",
        )
        self.assertEqual(res_ext.status_code, 403)

        # Local Electron / Vite origin is allowed
        res_local = self.client.get(
            "/chat/sessions/",
            HTTP_ORIGIN="http://127.0.0.1:5173",
        )
        self.assertEqual(res_local.status_code, 200)

        # Simple form POST rejected (415 Unsupported Media Type) because only JSONParser is enabled
        res_form = self.client.post(
            "/chat/sessions/",
            data={"session_id": "form_test", "project_path": self.project_path},
            content_type="application/x-www-form-urlencoded",
        )
        self.assertEqual(res_form.status_code, 415)

    def test_blocks_path_traversal_and_absolute_escape(self):
        with self.assertRaises(ValueError):
            resolve_workspace_tool_params(
                "read_file",
                {"file_path": "../../etc/passwd"},
                self.project_path,
            )

        outside_path = os.path.abspath(os.path.join(self.project_path, "..", "outside_secret.txt"))
        with self.assertRaises(ValueError):
            resolve_workspace_tool_params(
                "write_file",
                {"file_path": outside_path, "content": "x"},
                self.project_path,
            )

    def test_blocks_git_option_injection_in_base_ref(self):
        res = self.client.post(
            "/chat/sessions/",
            {
                "session_id": "sec_wt_inject",
                "project_path": self.project_path,
                "is_worktree_enabled": True,
                "base_ref": "--output=/tmp/pwned",
            },
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("Invalid base_ref", res.data["error"])
