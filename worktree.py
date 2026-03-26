"""
s12 - Worktree + Task Isolation: Git worktree-based execution isolation.

Separates control plane (.tasks/) from execution plane (.worktrees/).
Each worktree provides an isolated directory for an agent to work in.
"""

import json
import subprocess
import time
from pathlib import Path

from tools import WORKDIR

WORKTREES_DIR = Path(".worktrees")
EVENTS_FILE = WORKTREES_DIR / "events.jsonl"


def _emit_event(event_type: str, data: dict):
    """Append event to lifecycle log."""
    WORKTREES_DIR.mkdir(exist_ok=True)
    event = {
        "type": event_type,
        "data": data,
        "timestamp": time.time(),
    }
    with open(EVENTS_FILE, "a") as f:
        f.write(json.dumps(event) + "\n")


def _run_git(args: str, cwd: str = None) -> tuple[int, str]:
    """Run a git command and return (returncode, output)."""
    try:
        r = subprocess.run(
            f"git {args}", shell=True,
            cwd=cwd or str(WORKDIR),
            capture_output=True, text=True, timeout=60,
        )
        return r.returncode, (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return 1, "Error: git command timed out"


class WorktreeManager:
    def __init__(self):
        self.worktrees: dict[str, dict] = {}
        WORKTREES_DIR.mkdir(exist_ok=True)
        self._load_index()

    def _index_path(self) -> Path:
        return WORKTREES_DIR / "index.json"

    def _load_index(self):
        path = self._index_path()
        if path.exists():
            self.worktrees = json.loads(path.read_text())

    def _save_index(self):
        self._index_path().write_text(json.dumps(self.worktrees, indent=2))

    def create(self, name: str, task_id: int = None, base_ref: str = "HEAD") -> str:
        """Create an isolated git worktree."""
        if name in self.worktrees:
            return f"Error: Worktree '{name}' already exists"

        # Validate git repo
        code, out = _run_git("rev-parse --git-dir")
        if code != 0:
            return f"Error: Not a git repository ({out})"

        wt_path = (WORKTREES_DIR / name).resolve()
        branch = f"wt/{name}"

        _emit_event("worktree.create.before", {"name": name, "path": str(wt_path)})

        code, out = _run_git(f"worktree add -b {branch} {wt_path} {base_ref}")
        if code != 0:
            _emit_event("worktree.create.failed", {"name": name, "error": out})
            return f"Error creating worktree: {out}"

        self.worktrees[name] = {
            "path": str(wt_path),
            "branch": branch,
            "task_id": task_id,
            "created_at": time.time(),
        }
        self._save_index()
        _emit_event("worktree.create.after", {"name": name, "path": str(wt_path)})

        # Bind to task if provided
        if task_id:
            from tasks import TASKS
            try:
                TASKS.bind_worktree(task_id, name)
            except Exception:
                pass

        return f"Created worktree '{name}' at {wt_path} (branch: {branch})"

    def run_in(self, name: str, command: str) -> str:
        """Execute a command inside a specific worktree."""
        wt = self.worktrees.get(name)
        if not wt:
            return f"Error: Worktree '{name}' not found"

        path = wt["path"]
        try:
            r = subprocess.run(
                command, shell=True, cwd=path,
                capture_output=True, text=True, timeout=300,
            )
            out = (r.stdout + r.stderr).strip()
            return out[:50_000] if out else "(no output)"
        except subprocess.TimeoutExpired:
            return "Error: Command timed out (300s)"

    def status(self, name: str) -> str:
        wt = self.worktrees.get(name)
        if not wt:
            return f"Error: Worktree '{name}' not found"
        code, out = _run_git("status --short", cwd=wt["path"])
        return f"Worktree '{name}' ({wt['branch']}):\n{out}" if out else f"Worktree '{name}': clean"

    def list_all(self) -> str:
        if not self.worktrees:
            return "(no worktrees)"
        lines = []
        for name, wt in self.worktrees.items():
            task = f" task=#{wt['task_id']}" if wt.get("task_id") else ""
            lines.append(f"  {name}: {wt['branch']}{task}")
        return "\n".join(lines)

    def remove(self, name: str, complete_task: bool = False) -> str:
        wt = self.worktrees.get(name)
        if not wt:
            return f"Error: Worktree '{name}' not found"

        _emit_event("worktree.remove.before", {"name": name})

        code, out = _run_git(f"worktree remove {wt['path']} --force")
        if code != 0:
            _emit_event("worktree.remove.failed", {"name": name, "error": out})
            return f"Error removing worktree: {out}"

        # Delete branch
        _run_git(f"branch -D {wt['branch']}")

        # Complete task if requested
        if complete_task and wt.get("task_id"):
            from tasks import TASKS
            try:
                TASKS.update(wt["task_id"], status="completed")
                _emit_event("task.completed", {"task_id": wt["task_id"]})
            except Exception:
                pass

        del self.worktrees[name]
        self._save_index()
        _emit_event("worktree.remove.after", {"name": name})
        return f"Removed worktree '{name}'"

    def events(self, limit: int = 20) -> str:
        if not EVENTS_FILE.exists():
            return "(no events)"
        lines = EVENTS_FILE.read_text().strip().splitlines()
        recent = lines[-limit:]
        result = []
        for line in recent:
            try:
                ev = json.loads(line)
                result.append(f"  [{ev['type']}] {json.dumps(ev['data'])}")
            except json.JSONDecodeError:
                pass
        return "\n".join(result)


# ── Singleton ──
WORKTREES = WorktreeManager()

# ── Tool definitions ──
WORKTREE_TOOL_DEFS = [
    {
        "name": "worktree_create",
        "description": "Create an isolated git worktree for a task.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Worktree name"},
                "task_id": {"type": "integer", "description": "Task ID to bind to"},
                "base_ref": {"type": "string", "description": "Git ref to branch from (default HEAD)"},
            },
            "required": ["name"],
        },
    },
    {
        "name": "worktree_run",
        "description": "Run a command inside a worktree's directory.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Worktree name"},
                "command": {"type": "string", "description": "Shell command"},
            },
            "required": ["name", "command"],
        },
    },
    {
        "name": "worktree_status",
        "description": "Show git status of a worktree.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Worktree name"},
            },
            "required": ["name"],
        },
    },
    {
        "name": "worktree_list",
        "description": "List all worktrees.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "worktree_remove",
        "description": "Remove a worktree and optionally complete its task.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Worktree name"},
                "complete_task": {"type": "boolean", "description": "Mark bound task as completed"},
            },
            "required": ["name"],
        },
    },
    {
        "name": "worktree_events",
        "description": "View recent worktree lifecycle events.",
        "parameters": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Number of events (default 20)"},
            },
        },
    },
]

WORKTREE_TOOL_HANDLERS = {
    "worktree_create": lambda **kw: WORKTREES.create(kw["name"], kw.get("task_id"), kw.get("base_ref", "HEAD")),
    "worktree_run": lambda **kw: WORKTREES.run_in(kw["name"], kw["command"]),
    "worktree_status": lambda **kw: WORKTREES.status(kw["name"]),
    "worktree_list": lambda **kw: WORKTREES.list_all(),
    "worktree_remove": lambda **kw: WORKTREES.remove(kw["name"], kw.get("complete_task", False)),
    "worktree_events": lambda **kw: WORKTREES.events(kw.get("limit", 20)),
}
