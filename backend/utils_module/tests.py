import os
import subprocess
import tempfile
from django.test import TestCase

from utils_module.worktree import WorktreeManager, safe_rmtree


class WorktreeManagerBugFixTests(TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.repo_path = self.tmpdir.name
        subprocess.run(["git", "init"], cwd=self.repo_path, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=self.repo_path, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=self.repo_path, check=True, capture_output=True)
        with open(os.path.join(self.repo_path, "README.md"), "w", encoding="utf-8") as f:
            f.write("initial\n")
        subprocess.run(["git", "add", "README.md"], cwd=self.repo_path, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=self.repo_path, check=True, capture_output=True)

    def tearDown(self):
        safe_rmtree(self.repo_path)
        try:
            self.tmpdir.cleanup()
        except Exception:
            pass

    def test_create_worktree_reuses_existing_on_windows_and_no_duplicate_exclude(self):
        mgr = WorktreeManager(self.repo_path, "sess_windows_12345")
        first = mgr.create_worktree()
        self.assertTrue(first["success"], first)
        self.assertFalse(first["reused"])

        # Write a file in the worktree to verify reuse does NOT wipe it
        marker = os.path.join(mgr.worktree_dir, "keep_me.txt")
        with open(marker, "w", encoding="utf-8") as f:
            f.write("persisted")

        second = mgr.create_worktree()
        self.assertTrue(second["success"], second)
        self.assertTrue(second["reused"])
        self.assertTrue(os.path.exists(marker))

        # .git/info/exclude must not have duplicate .circle/ entries
        exclude_file = os.path.join(self.repo_path, ".git", "info", "exclude")
        with open(exclude_file, "r", encoding="utf-8") as f:
            lines = [line.strip() for line in f.readlines() if line.strip() == ".circle/"]
        self.assertEqual(len(lines), 1)

        # Untracked file inside a nested dir should appear in get_diff
        nested_dir = os.path.join(mgr.worktree_dir, "nested")
        os.makedirs(nested_dir, exist_ok=True)
        with open(os.path.join(nested_dir, "newfile.txt"), "w", encoding="utf-8") as f:
            f.write("hello nested\n")
        diff_res = mgr.get_diff()
        self.assertTrue(diff_res["success"])
        self.assertIn("hello nested", diff_res["diff"])

        # Cleanup
        mgr.discard_worktree(delete_branch=True)
        self.assertFalse(os.path.exists(mgr.worktree_dir))
