"""
TinyCode - Tool System (Aggregated)

Base tools + all module tools (s03-s12).
Tools are registered by each module and aggregated here.
"""

import os
import subprocess
from pathlib import Path

WORKDIR = Path(os.getcwd()).resolve()


def safe_path(p: str) -> Path:
    path = (WORKDIR / p).resolve()
    if not str(path).startswith(str(WORKDIR)):
        raise ValueError(f"Path escapes workspace: {p}")
    return path


# ── Base Tool Handlers (s01/s02) ──────────────────────────────

def run_bash(command: str) -> str:
    blocked = ["rm -rf /", "mkfs", "> /dev/sda", "dd if=/dev/zero"]
    if any(b in command for b in blocked):
        return "Error: dangerous command blocked"
    try:
        r = subprocess.run(
            command, shell=True, cwd=str(WORKDIR),
            capture_output=True, text=True, timeout=120,
        )
        out = (r.stdout + r.stderr).strip()
        return out[:50_000] if out else "(no output)"
    except subprocess.TimeoutExpired:
        return "Error: command timed out (120s)"


def run_read(path: str, limit: int = None) -> str:
    try:
        text = safe_path(path).read_text()
        lines = text.splitlines()
        if limit and limit < len(lines):
            lines = lines[:limit] + [f"... ({len(lines) - limit} more lines)"]
        numbered = [f"{i + 1:4d} | {l}" for i, l in enumerate(lines)]
        return "\n".join(numbered)[:50_000]
    except Exception as e:
        return f"Error: {e}"


def run_write(path: str, content: str) -> str:
    try:
        fp = safe_path(path)
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content)
        return f"Wrote {len(content)} bytes -> {path}"
    except Exception as e:
        return f"Error: {e}"


def run_edit(path: str, old_text: str, new_text: str) -> str:
    try:
        fp = safe_path(path)
        content = fp.read_text()
        if old_text not in content:
            return f"Error: old_text not found in {path}"
        content = content.replace(old_text, new_text, 1)
        fp.write_text(content)
        return f"Edited {path}"
    except Exception as e:
        return f"Error: {e}"


def run_ls(path: str = ".") -> str:
    try:
        target = safe_path(path)
        if not target.is_dir():
            return f"Error: {path} is not a directory"
        entries = sorted(target.iterdir())
        lines = []
        for e in entries[:300]:
            kind = "dir " if e.is_dir() else "file"
            lines.append(f"  [{kind}] {e.name}")
        if len(entries) > 300:
            lines.append(f"  ... and {len(entries) - 300} more")
        return "\n".join(lines) if lines else "(empty directory)"
    except Exception as e:
        return f"Error: {e}"


# ── Base tool dispatch ────────────────────────────────────────

TOOL_HANDLERS = {
    "bash":       lambda **kw: run_bash(kw["command"]),
    "read_file":  lambda **kw: run_read(kw["path"], kw.get("limit")),
    "write_file": lambda **kw: run_write(kw["path"], kw["content"]),
    "edit_file":  lambda **kw: run_edit(kw["path"], kw["old_text"], kw["new_text"]),
    "list_files": lambda **kw: run_ls(kw.get("path", ".")),
}

# ── Base tool definitions ─────────────────────────────────────

BASE_TOOL_DEFS = [
    {
        "name": "bash",
        "description": "Run a shell command and return stdout+stderr.",
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Shell command to run"},
            },
            "required": ["command"],
        },
    },
    {
        "name": "read_file",
        "description": "Read file contents with line numbers.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative file path"},
                "limit": {"type": "integer", "description": "Max lines to read"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "description": "Create or overwrite a file.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative file path"},
                "content": {"type": "string", "description": "File content"},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "edit_file",
        "description": "Replace the first occurrence of old_text with new_text in a file.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative file path"},
                "old_text": {"type": "string", "description": "Exact text to find"},
                "new_text": {"type": "string", "description": "Replacement text"},
            },
            "required": ["path", "old_text", "new_text"],
        },
    },
    {
        "name": "list_files",
        "description": "List files and directories at the given path.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Directory path, defaults to '.'"},
            },
        },
    },
]

# ── Aggregate all modules ─────────────────────────────────────

from todo import TODO_TOOL_DEFS, TODO_TOOL_HANDLERS
from skills import SKILL_TOOL_DEFS, SKILL_TOOL_HANDLERS
from tasks import TASK_TOOL_DEFS, TASK_TOOL_HANDLERS
from background import BG_TOOL_DEFS, BG_TOOL_HANDLERS
from subagent import SUBAGENT_TOOL_DEFS
from worktree import WORKTREE_TOOL_DEFS, WORKTREE_TOOL_HANDLERS
from memory import MEMORY_TOOL_DEFS, MEMORY_TOOL_HANDLERS

# Merge handlers
TOOL_HANDLERS.update(TODO_TOOL_HANDLERS)
TOOL_HANDLERS.update(SKILL_TOOL_HANDLERS)
TOOL_HANDLERS.update(TASK_TOOL_HANDLERS)
TOOL_HANDLERS.update(BG_TOOL_HANDLERS)
TOOL_HANDLERS.update(WORKTREE_TOOL_HANDLERS)
TOOL_HANDLERS.update(MEMORY_TOOL_HANDLERS)
# Note: subagent and team handlers are registered dynamically (need provider)

# Conditionally register Tavily search tools
from search import SEARCH_TOOL_DEFS, SEARCH_TOOL_HANDLERS, is_available as tavily_available
if tavily_available():
    TOOL_HANDLERS.update(SEARCH_TOOL_HANDLERS)

# Merge definitions
TOOL_DEFS = (
    BASE_TOOL_DEFS
    + TODO_TOOL_DEFS
    + SKILL_TOOL_DEFS
    + TASK_TOOL_DEFS
    + BG_TOOL_DEFS
    + SUBAGENT_TOOL_DEFS
    + WORKTREE_TOOL_DEFS
    + MEMORY_TOOL_DEFS
)

# Only add search tools if Tavily API key is available
if tavily_available():
    TOOL_DEFS = TOOL_DEFS + SEARCH_TOOL_DEFS


def register_provider_tools(provider):
    """Register tools that need a provider reference (subagent, team)."""
    from subagent import run_subagent
    from team import init_team, TEAM_TOOL_DEFS, BUS, TEAM

    # Subagent handler
    TOOL_HANDLERS["subagent"] = lambda **kw: run_subagent(kw["prompt"], provider)

    # Team handlers (s09-s11)
    init_team(provider)
    from team import BUS as bus, TEAM as team

    TOOL_HANDLERS["spawn_teammate"] = lambda **kw: team.spawn(kw["name"], kw.get("role", "general"))
    TOOL_HANDLERS["list_teammates"] = lambda **kw: team.list_all()
    TOOL_HANDLERS["send_message"] = lambda **kw: bus.send(kw["to"], "lead", kw["content"])
    TOOL_HANDLERS["read_inbox"] = lambda **kw: bus.read_inbox("lead")
    TOOL_HANDLERS["broadcast"] = lambda **kw: bus.broadcast("lead", kw["content"])
    TOOL_HANDLERS["idle"] = lambda **kw: "Entering idle mode."
    TOOL_HANDLERS["shutdown_teammate"] = lambda **kw: team.send_shutdown(kw["name"])
    TOOL_HANDLERS["shutdown_response"] = lambda **kw: "Shutdown acknowledged."

    # Add team tool definitions
    TOOL_DEFS.extend(TEAM_TOOL_DEFS)


def register_mcp_tools(config_path: str = None) -> list[str]:
    """Load MCP config, start servers, register their tools. Returns errors."""
    from mcp_client import MCP, find_mcp_config

    path = config_path or find_mcp_config()
    if not path:
        return []  # No MCP config found, silently skip

    errors = MCP.load_config(path)

    # Register MCP tools
    mcp_defs = MCP.get_all_tool_defs()
    mcp_handlers = MCP.get_all_tool_handlers()
    TOOL_DEFS.extend(mcp_defs)
    TOOL_HANDLERS.update(mcp_handlers)

    return errors
