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
        expected = os.path.realpath(os.path.join(self.project_path, "sub/dir"))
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


class ReadFileChunkingTests(TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = self.tmpdir.name

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_small_file_returns_whole_without_truncation(self):
        path = os.path.join(self.root, "small.py")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write("a = 1\nb = 2\nc = 3\n")

        res = ToolRegistry.execute_tool("read_file", {"file_path": path}, mode="manual")
        self.assertTrue(res.success)
        self.assertFalse(res.metadata["truncated"])
        self.assertFalse(res.metadata["has_more"])
        self.assertIsNone(res.metadata["next_offset"])
        self.assertNotIn("[TRUNCATED:", res.output)
        self.assertEqual(res.output, "1\ta = 1\n2\tb = 2\n3\tc = 3\n")

    def test_large_multiline_file_chunks_cleanly_and_paginates_to_eof(self):
        path = os.path.join(self.root, "large.txt")
        original_lines = [f"line_{i:04d}_" + ("x" * 70) + "\n" for i in range(1, 451)]
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.writelines(original_lines)

        # Default chunk size (12,000 chars) should split this ~36,000 char file into multiple chunks
        collected_lines = []
        offset = 1
        chunk_count = 0

        while True:
            res = ToolRegistry.execute_tool(
                "read_file",
                {"file_path": path, "offset": offset},
                mode="manual",
            )
            self.assertTrue(res.success)
            chunk_count += 1
            self.assertLessEqual(res.metadata["chars_returned"], 12_000)

            # Extract content lines (everything before the footer separator)
            body = res.output.split("\n--- [", 1)[0]
            for raw_line in body.splitlines(keepends=True):
                _, text_part = raw_line.split("\t", 1)
                collected_lines.append(text_part)

            if res.metadata["has_more"]:
                self.assertTrue(res.metadata["truncated"])
                next_off = res.metadata["next_offset"]
                self.assertIsNotNone(next_off)
                self.assertGreater(next_off, offset)
                self.assertIn("[TRUNCATED:", res.output)
                self.assertIn(f'"offset": {next_off}', res.output)
                offset = next_off
            else:
                self.assertFalse(res.metadata["truncated"])
                self.assertIn("[END OF FILE:", res.output)
                break

        self.assertGreaterEqual(chunk_count, 3)
        self.assertEqual("".join(collected_lines), "".join(original_lines))

    def test_single_giant_line_paginates_with_char_offset(self):
        path = os.path.join(self.root, "minified.js")
        # 5,000 chars on a single line (no newlines), chunked at max_chars=1000
        original = "".join(f"[{i:04d}]" for i in range(834))  # 5004 chars
        with open(path, "w", encoding="utf-8") as f:
            f.write(original)

        reconstructed = []
        offset = 1
        char_offset = 0
        chunks = 0

        while True:
            res = ToolRegistry.execute_tool(
                "read_file",
                {
                    "file_path": path,
                    "offset": offset,
                    "char_offset": char_offset,
                    "max_chars": 1000,
                },
                mode="manual",
            )
            self.assertTrue(res.success)
            chunks += 1
            self.assertLessEqual(res.metadata["chars_returned"], 1000)

            body = res.output.split("\n\n--- [", 1)[0]
            _, piece = body.split("\t", 1)
            reconstructed.append(piece)

            if res.metadata["has_more"]:
                next_off = res.metadata["next_offset"]
                next_char_off = res.metadata["next_char_offset"]
                self.assertEqual(next_off, 1)
                self.assertGreater(next_char_off, char_offset)
                self.assertIn(f'"char_offset": {next_char_off}', res.output)
                offset = next_off
                char_offset = next_char_off
            else:
                self.assertIn("[END OF FILE:", res.output)
                break

        self.assertGreaterEqual(chunks, 5)
        self.assertEqual("".join(reconstructed), original)

    def test_mixed_normal_and_giant_line_reconstructs_exact_file(self):
        path = os.path.join(self.root, "mixed.txt")
        line1 = "header_one\n"
        line2 = "header_two\n"
        line3 = "B" * 2400 + "\n"
        line4 = "footer_one\n"
        line5 = "footer_two\n"
        original = line1 + line2 + line3 + line4 + line5
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(original)

        reconstructed = []
        offset = 1
        char_offset = 0

        for _ in range(10):
            res = ToolRegistry.execute_tool(
                "read_file",
                {
                    "file_path": path,
                    "offset": offset,
                    "char_offset": char_offset,
                    "max_chars": 1000,
                },
                mode="manual",
            )
            self.assertTrue(res.success)
            body = res.output[:res.metadata["chars_returned"]]
            for seg in body.splitlines(keepends=True):
                _, content_part = seg.split("\t", 1)
                reconstructed.append(content_part)

            if not res.metadata["has_more"]:
                break
            offset = res.metadata["next_offset"]
            char_offset = res.metadata["next_char_offset"] or 0

        self.assertEqual("".join(reconstructed), original)

    def test_max_chars_hard_ceiling_and_edge_cases(self):
        from tools_module.builtin.read_file import ReadFileTool

        path = os.path.join(self.root, "huge.txt")
        with open(path, "w", encoding="utf-8") as f:
            for i in range(1, 1001):
                f.write(f"row {i:04d} " + ("z" * 40) + "\n")

        # Requesting 1,000,000 chars must be clamped to MAX_OUTPUT_CHARS (24,000)
        res = ToolRegistry.execute_tool(
            "read_file",
            {"file_path": path, "max_chars": 1_000_000},
            mode="manual",
        )
        self.assertTrue(res.success)
        self.assertTrue(res.metadata["has_more"])
        self.assertLessEqual(res.metadata["chars_returned"], ReadFileTool.MAX_OUTPUT_CHARS)

        # Stringified integer params (e.g. from DSML) and explicit limit
        res_str = ToolRegistry.execute_tool(
            "read_file",
            {"file_path": path, "offset": "10", "limit": "5", "max_chars": "2000"},
            mode="manual",
        )
        self.assertTrue(res_str.success)
        self.assertEqual(res_str.metadata["start_line"], 10)
        self.assertEqual(res_str.metadata["end_line"], 14)
        self.assertEqual(res_str.metadata["next_offset"], 15)
        self.assertIn('"offset": 15', res_str.output)

        # Offset past end of file
        res_eof = ToolRegistry.execute_tool(
            "read_file",
            {"file_path": path, "offset": 9999},
            mode="manual",
        )
        self.assertTrue(res_eof.success)
        self.assertFalse(res_eof.metadata["has_more"])
        self.assertIn("End of file reached", res_eof.output)

        # Empty file
        empty_path = os.path.join(self.root, "empty.txt")
        open(empty_path, "w", encoding="utf-8").close()
        res_empty = ToolRegistry.execute_tool("read_file", {"file_path": empty_path}, mode="manual")
        self.assertTrue(res_empty.success)
        self.assertEqual(res_empty.output, "")
        self.assertFalse(res_empty.metadata["has_more"])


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
