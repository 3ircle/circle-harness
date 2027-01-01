import os
import secrets
import signal
import subprocess
import threading
import time
from collections import deque
from typing import Any, Dict, List, Optional

from tools_module.base import BaseTool, ToolResult
from tools_module.permissions import ToolCategory
from tools_module.registry import register_tool


class _BackgroundTask:
    MAX_LINES = 2000

    def __init__(self, task_id: str, command: str, cwd: Optional[str], process: subprocess.Popen) -> None:
        self.task_id = task_id
        self.command = command
        self.cwd = cwd or ""
        self.process = process
        self.started_at = time.time()
        self.finished_at: Optional[float] = None
        self.lines: deque[str] = deque(maxlen=self.MAX_LINES)
        self._lock = threading.Lock()
        self._total_lines = 0
        self._read_cursor = 0

        self._reader = threading.Thread(target=self._drain_output, daemon=True)
        self._reader.start()

    def _drain_output(self) -> None:
        try:
            stream = self.process.stdout
            if stream:
                for line in iter(stream.readline, ""):
                    if not line:
                        break
                    with self._lock:
                        self.lines.append(line.rstrip("\r\n"))
                        self._total_lines += 1
        except Exception:
            pass
        finally:
            try:
                self.process.wait(timeout=2)
            except Exception:
                pass
            with self._lock:
                if self.finished_at is None:
                    self.finished_at = time.time()

    @property
    def is_running(self) -> bool:
        return self.process.poll() is None

    @property
    def exit_code(self) -> Optional[int]:
        return self.process.poll()

    def read_output(self, tail: int = 200, incremental: bool = False) -> Dict[str, Any]:
        with self._lock:
            all_lines = list(self.lines)
            total = self._total_lines
            if incremental:
                dropped = max(0, total - len(all_lines))
                start_offset = max(0, self._read_cursor - dropped)
                selected = all_lines[start_offset:]
                self._read_cursor = total
            else:
                safe_tail = max(1, min(int(tail or 200), self.MAX_LINES))
                selected = all_lines[-safe_tail:]
                self._read_cursor = total

        return {
            "task_id": self.task_id,
            "pid": self.process.pid,
            "command": self.command,
            "cwd": self.cwd,
            "status": "running" if self.is_running else "exited",
            "exit_code": self.exit_code,
            "elapsed_seconds": round((self.finished_at or time.time()) - self.started_at, 2),
            "output": "\n".join(selected),
            "total_lines": total,
        }

    def kill(self) -> Dict[str, Any]:
        if self.is_running:
            try:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(self.process.pid)],
                        capture_output=True,
                        timeout=10,
                    )
                else:
                    try:
                        os.killpg(os.getpgid(self.process.pid), signal.SIGTERM)
                    except Exception:
                        self.process.terminate()
                try:
                    self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.process.kill()
            except Exception:
                try:
                    self.process.kill()
                except Exception:
                    pass
            with self._lock:
                self.finished_at = time.time()
        return self.read_output(tail=50)


class BackgroundProcessManager:
    """Thread-safe registry of background shell commands launched by the agent."""

    _lock = threading.Lock()
    _tasks: Dict[str, _BackgroundTask] = {}
    MAX_TASKS = 25

    @classmethod
    def _prune_locked(cls) -> None:
        if len(cls._tasks) <= cls.MAX_TASKS:
            return
        finished = sorted(
            (t for t in cls._tasks.values() if not t.is_running),
            key=lambda t: t.finished_at or t.started_at,
        )
        for old in finished:
            if len(cls._tasks) <= cls.MAX_TASKS:
                break
            cls._tasks.pop(old.task_id, None)

    @classmethod
    def start(cls, command: str, cwd: Optional[str] = None) -> _BackgroundTask:
        task_id = f"bg_{secrets.token_hex(4)}"
        popen_kwargs: Dict[str, Any] = {
            "shell": True,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "cwd": cwd,
            "bufsize": 1,
        }
        if os.name != "nt":
            popen_kwargs["start_new_session"] = True
        process = subprocess.Popen(command, **popen_kwargs)
        task = _BackgroundTask(task_id=task_id, command=command, cwd=cwd, process=process)
        with cls._lock:
            cls._tasks[task_id] = task
            cls._prune_locked()
        return task

    @classmethod
    def get(cls, task_id: str) -> Optional[_BackgroundTask]:
        with cls._lock:
            return cls._tasks.get(task_id)

    @classmethod
    def list_all(cls) -> List[Dict[str, Any]]:
        with cls._lock:
            tasks = list(cls._tasks.values())
        return [
            {
                "task_id": t.task_id,
                "pid": t.process.pid,
                "command": t.command,
                "cwd": t.cwd,
                "status": "running" if t.is_running else "exited",
                "exit_code": t.exit_code,
                "elapsed_seconds": round((t.finished_at or time.time()) - t.started_at, 2),
            }
            for t in tasks
        ]

    @classmethod
    def kill(cls, task_id: str) -> Optional[Dict[str, Any]]:
        task = cls.get(task_id)
        if not task:
            return None
        return task.kill()


@register_tool
class BashTool(BaseTool):
    name = "bash"
    description = (
        "Executes a shell command on the host system and returns stdout and stderr. "
        "Set `background: true` for long-running processes (dev servers, watchers) and monitor with `bash_output` / `bash_kill`."
    )
    category = ToolCategory.EXECUTE

    parameters = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "Shell command line to execute.",
            },
            "timeout": {
                "type": "integer",
                "description": "Timeout in seconds for foreground commands (default: 60, max: 300).",
            },
            "cwd": {
                "type": "string",
                "description": "Working directory in which to execute the command.",
            },
            "background": {
                "type": "boolean",
                "description": "If true, runs the command asynchronously in the background and returns a task_id immediately.",
            },
        },
        "required": ["command"],
    }

    example_call = {
        "tool": "bash",
        "params": {
            "command": "git status",
            "timeout": 30,
        },
    }

    MAX_TIMEOUT = 300
    MAX_OUTPUT_CHARS = 256 * 1024  # 256 KB cap

    def execute(
        self,
        command: str,
        timeout: int = 60,
        cwd: str = None,
        background: bool = False,
        **kwargs,
    ) -> ToolResult:
        if not command or not command.strip():
            return ToolResult(success=False, error="Command cannot be empty.")

        if background:
            try:
                task = BackgroundProcessManager.start(command=command, cwd=cwd)
                # Give fast-failing commands a brief moment to emit immediate output
                time.sleep(0.15)
                snapshot = task.read_output(tail=50, incremental=False)
                return ToolResult(
                    success=True,
                    output=snapshot,
                    metadata={"background": True, "task_id": task.task_id, "pid": task.process.pid},
                )
            except Exception as exc:
                return ToolResult(success=False, error=f"Failed to start background command: {exc}")

        try:
            safe_timeout = max(1, min(int(timeout if timeout is not None else 60), self.MAX_TIMEOUT))
        except (TypeError, ValueError):
            safe_timeout = 60

        try:
            process = subprocess.Popen(
                command,
                shell=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=cwd,
            )
            stdout, stderr = process.communicate(timeout=safe_timeout)
            exit_code = process.returncode

            output = ""
            if stdout:
                output += stdout
            if stderr:
                if output:
                    output += "\n--- STDERR ---\n"
                output += stderr

            if not output:
                output = "(Command executed successfully with no output)"
            elif len(output) > self.MAX_OUTPUT_CHARS:
                output = output[:self.MAX_OUTPUT_CHARS] + "\n... (output truncated)"

            if stderr and len(stderr) > self.MAX_OUTPUT_CHARS:
                stderr = stderr[:self.MAX_OUTPUT_CHARS] + "\n... (stderr truncated)"

            return ToolResult(
                success=(exit_code == 0),
                output=output,
                error=(stderr or f"Command exited with code {exit_code}") if exit_code != 0 else None,
                metadata={"exit_code": exit_code, "command": command},
            )
        except subprocess.TimeoutExpired:
            process.kill()
            try:
                process.communicate(timeout=5)
            except Exception:
                pass
            return ToolResult(
                success=False,
                error=f"Command timed out after {safe_timeout} seconds: '{command}'",
            )
        except Exception as e:
            return ToolResult(success=False, error=f"Command execution error: {str(e)}")


@register_tool
class BashOutputTool(BaseTool):
    name = "bash_output"
    description = (
        "Inspects status and recent output of a background command started with `bash(..., background=true)`. "
        "Omit `task_id` to list all background tasks."
    )
    category = ToolCategory.READ

    parameters = {
        "type": "object",
        "properties": {
            "task_id": {
                "type": "string",
                "description": "Background task ID returned by `bash` with `background: true`. Omit to list all tasks.",
            },
            "tail": {
                "type": "integer",
                "description": "Number of recent output lines to return (default: 200).",
            },
            "incremental": {
                "type": "boolean",
                "description": "If true, returns only new output since the last check.",
            },
        },
        "required": [],
    }

    example_call = {
        "tool": "bash_output",
        "params": {
            "task_id": "bg_1a2b3c4d",
            "tail": 100,
        },
    }

    def execute(
        self,
        task_id: Optional[str] = None,
        tail: int = 200,
        incremental: bool = False,
        **kwargs,
    ) -> ToolResult:
        if not task_id:
            tasks = BackgroundProcessManager.list_all()
            return ToolResult(success=True, output={"count": len(tasks), "tasks": tasks})

        task = BackgroundProcessManager.get(task_id.strip())
        if not task:
            return ToolResult(success=False, error=f"Background task '{task_id}' not found.")

        return ToolResult(success=True, output=task.read_output(tail=tail, incremental=incremental))


@register_tool
class BashKillTool(BaseTool):
    name = "bash_kill"
    description = "Terminates a running background shell task by its `task_id`."
    category = ToolCategory.EXECUTE

    parameters = {
        "type": "object",
        "properties": {
            "task_id": {
                "type": "string",
                "description": "Background task ID to terminate.",
            }
        },
        "required": ["task_id"],
    }

    example_call = {
        "tool": "bash_kill",
        "params": {
            "task_id": "bg_1a2b3c4d",
        },
    }

    def execute(self, task_id: str = "", **kwargs) -> ToolResult:
        if not task_id or not task_id.strip():
            return ToolResult(success=False, error="'task_id' is required.")
        result = BackgroundProcessManager.kill(task_id.strip())
        if not result:
            return ToolResult(success=False, error=f"Background task '{task_id}' not found.")
        return ToolResult(success=True, output={"killed": True, **result})
