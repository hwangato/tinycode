"""
s08 - Background Tasks: Non-blocking subprocess execution.

Long-running commands (npm install, pytest, docker build) run in daemon threads.
Results are queued and injected before the next LLM call.
"""

import subprocess
import threading
import time
from pathlib import Path

from tools import WORKDIR


class BackgroundManager:
    def __init__(self):
        self.tasks: dict[str, dict] = {}
        self._notification_queue: list[dict] = []
        self._lock = threading.Lock()
        self._counter = 0

    def run(self, command: str, timeout: int = 300) -> str:
        """Start a command in background. Returns task_id immediately."""
        with self._lock:
            self._counter += 1
            task_id = f"bg_{self._counter}"

        self.tasks[task_id] = {
            "command": command,
            "status": "running",
            "result": None,
            "started_at": time.time(),
        }

        thread = threading.Thread(
            target=self._execute,
            args=(task_id, command, timeout),
            daemon=True,
        )
        thread.start()
        return f"Started background task {task_id}: {command}"

    def _execute(self, task_id: str, command: str, timeout: int):
        try:
            r = subprocess.run(
                command, shell=True, cwd=str(WORKDIR),
                capture_output=True, text=True, timeout=timeout,
            )
            out = (r.stdout + r.stderr).strip()
            result = out[:50_000] if out else "(no output)"
            status = "completed" if r.returncode == 0 else "failed"
        except subprocess.TimeoutExpired:
            result = f"Error: Timed out ({timeout}s)"
            status = "failed"
        except Exception as e:
            result = f"Error: {e}"
            status = "failed"

        self.tasks[task_id]["status"] = status
        self.tasks[task_id]["result"] = result
        self.tasks[task_id]["finished_at"] = time.time()

        with self._lock:
            self._notification_queue.append({
                "task_id": task_id,
                "command": command,
                "status": status,
                "result": result,
            })

    def check(self, task_id: str = None) -> str:
        """Check status of one or all background tasks."""
        if task_id:
            task = self.tasks.get(task_id)
            if not task:
                return f"Error: Unknown task {task_id}"
            lines = [
                f"Task: {task_id}",
                f"Command: {task['command']}",
                f"Status: {task['status']}",
            ]
            if task["result"] is not None:
                lines.append(f"Result:\n{task['result'][:5000]}")
            return "\n".join(lines)

        if not self.tasks:
            return "(no background tasks)"
        lines = []
        for tid, task in self.tasks.items():
            elapsed = ""
            if task["status"] == "running":
                elapsed = f" ({time.time() - task['started_at']:.0f}s)"
            lines.append(f"  {tid}: [{task['status']}] {task['command']}{elapsed}")
        return "\n".join(lines)

    def drain_notifications(self) -> list[dict]:
        """Thread-safe drain of completed task notifications."""
        with self._lock:
            notifs = list(self._notification_queue)
            self._notification_queue.clear()
        return notifs

    def format_notifications(self) -> str:
        """Drain and format notifications for injection into messages."""
        notifs = self.drain_notifications()
        if not notifs:
            return ""
        lines = []
        for n in notifs:
            lines.append(f"[{n['task_id']}] {n['status']}: {n['command']}")
            result_preview = n["result"][:500] if n["result"] else ""
            if result_preview:
                lines.append(f"  {result_preview}")
        return "<background-results>\n" + "\n".join(lines) + "\n</background-results>"


# ── Singleton ──
BG = BackgroundManager()

# ── Tool definitions ──
BG_TOOL_DEFS = [
    {
        "name": "background_run",
        "description": "Run a long-running command in background (non-blocking). Use for npm install, pytest, docker build, etc.",
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Shell command to run"},
                "timeout": {"type": "integer", "description": "Timeout in seconds (default 300)"},
            },
            "required": ["command"],
        },
    },
    {
        "name": "check_background",
        "description": "Check status of background tasks.",
        "parameters": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "Specific task ID, or omit for all"},
            },
        },
    },
]

BG_TOOL_HANDLERS = {
    "background_run": lambda **kw: BG.run(kw["command"], kw.get("timeout", 300)),
    "check_background": lambda **kw: BG.check(kw.get("task_id")),
}
