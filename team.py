"""
s09/s10/s11 - Agent Teams, Protocols, and Autonomous Agents.

- MessageBus: JSONL-based inbox system for inter-agent communication
- TeammateManager: Spawn and manage persistent teammate agents
- Protocols: Shutdown handshake and plan approval
- Autonomy: Idle-poll-claim cycle for self-governing agents
"""

import json
import time
import threading
import uuid
from pathlib import Path
from typing import Optional

from providers import Provider

TEAM_DIR = Path(".team")
INBOX_DIR = TEAM_DIR / "inbox"
POLL_INTERVAL = 5   # seconds
IDLE_TIMEOUT = 60   # seconds before auto-shutdown


# ── s09: MessageBus ───────────────────────────────────────────


class MessageBus:
    """Append-only JSONL inbox for each agent."""

    def __init__(self, inbox_dir: Path = INBOX_DIR):
        self.dir = inbox_dir
        self.dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def send(self, to: str, from_: str, content: str, msg_type: str = "message") -> str:
        with self._lock:
            inbox = self.dir / f"{to}.jsonl"
            msg = {
                "from": from_,
                "type": msg_type,
                "content": content,
                "timestamp": time.time(),
            }
            with open(inbox, "a") as f:
                f.write(json.dumps(msg) + "\n")
        return f"Sent {msg_type} to {to}"

    def read_inbox(self, name: str) -> str:
        inbox = self.dir / f"{name}.jsonl"
        if not inbox.exists():
            return ""
        with self._lock:
            lines = inbox.read_text().strip().splitlines()
            inbox.write_text("")  # drain
        if not lines:
            return ""
        messages = []
        for line in lines:
            try:
                msg = json.loads(line)
                messages.append(f"[{msg['type']}] from {msg['from']}: {msg['content']}")
            except json.JSONDecodeError:
                pass
        return "\n".join(messages)

    def broadcast(self, from_: str, content: str, exclude: set = None) -> str:
        exclude = exclude or set()
        sent = []
        for inbox in self.dir.glob("*.jsonl"):
            name = inbox.stem
            if name != from_ and name not in exclude:
                self.send(name, from_, content, "broadcast")
                sent.append(name)
        return f"Broadcast to: {', '.join(sent)}" if sent else "No teammates to broadcast to"


# ── s09: TeammateManager ──────────────────────────────────────


class TeammateManager:
    """Manage persistent teammate agents running in threads."""

    def __init__(self, bus: MessageBus, provider: Provider):
        self.bus = bus
        self.provider = provider
        self.teammates: dict[str, dict] = {}
        self._lock = threading.Lock()
        TEAM_DIR.mkdir(parents=True, exist_ok=True)

    def spawn(self, name: str, role: str = "general") -> str:
        with self._lock:
            if name in self.teammates and self.teammates[name]["status"] != "shutdown":
                return f"Error: Teammate '{name}' already exists"
            self.teammates[name] = {
                "role": role,
                "status": "working",
                "thread": None,
            }

        # Create inbox
        inbox = self.bus.dir / f"{name}.jsonl"
        inbox.touch()

        # Start teammate thread
        thread = threading.Thread(
            target=self._teammate_loop,
            args=(name, role),
            daemon=True,
        )
        self.teammates[name]["thread"] = thread
        thread.start()
        return f"Spawned teammate '{name}' (role: {role})"

    def _teammate_loop(self, name: str, role: str):
        """Main loop for a teammate agent."""
        from tools import TOOL_DEFS, TOOL_HANDLERS, WORKDIR

        # Teammate gets base tools + messaging (no spawn/team management)
        child_tools = [t for t in TOOL_DEFS if t["name"] not in (
            "spawn_teammate", "list_teammates", "subagent"
        )]

        system = (
            f"You are '{name}', role: {role}. "
            f"You are a teammate agent working in: {WORKDIR}\n"
            f"Check your inbox regularly for messages. "
            f"Use send_message to communicate with the lead or other teammates. "
            f"When you have no more work, call the idle tool."
        )
        messages = []

        while True:
            # Check inbox
            inbox = self.bus.read_inbox(name)
            if inbox:
                messages.append({"role": "user", "content": f"<inbox>\n{inbox}\n</inbox>"})
            elif not messages:
                # First iteration, introduce yourself
                messages.append({
                    "role": "user",
                    "content": f"You are '{name}' (role: {role}). Check inbox and wait for tasks.",
                })

            # Update status
            with self._lock:
                if name not in self.teammates:
                    break
                self.teammates[name]["status"] = "working"

            try:
                response = self.provider.chat(
                    messages=messages,
                    tools=child_tools,
                    system=system,
                )
            except Exception:
                break

            assistant_msg = {"role": "assistant", "content": response.text or ""}
            if response.has_tool_calls:
                assistant_msg["tool_calls"] = response.tool_calls
            messages.append(assistant_msg)

            if not response.has_tool_calls:
                # Enter idle phase (s11)
                if not self._idle_poll(name, messages):
                    break  # timeout → shutdown
                continue

            # Execute tools
            should_idle = False
            for tc in response.tool_calls:
                if tc.name == "idle":
                    should_idle = True
                    output = "Entering idle mode."
                elif tc.name == "send_message":
                    to = tc.arguments.get("to", "lead")
                    content = tc.arguments.get("content", "")
                    output = self.bus.send(to, name, content)
                elif tc.name == "read_inbox":
                    output = self.bus.read_inbox(name) or "(inbox empty)"
                elif tc.name == "shutdown_response":
                    output = "Shutdown acknowledged."
                    messages.append({
                        "role": "tool", "tool_call_id": tc.id,
                        "name": tc.name, "content": output,
                    })
                    with self._lock:
                        self.teammates[name]["status"] = "shutdown"
                    return
                else:
                    handler = TOOL_HANDLERS.get(tc.name)
                    if handler:
                        try:
                            output = handler(**tc.arguments)
                        except Exception as e:
                            output = f"Error: {e}"
                    else:
                        output = f"Error: unknown tool '{tc.name}'"

                messages.append({
                    "role": "tool", "tool_call_id": tc.id,
                    "name": tc.name, "content": str(output),
                })

            if should_idle:
                if not self._idle_poll(name, messages):
                    break

            # Context compression for teammates
            if len(messages) > 40:
                messages = messages[-20:]

        with self._lock:
            if name in self.teammates:
                self.teammates[name]["status"] = "shutdown"

    def _idle_poll(self, name: str, messages: list) -> bool:
        """s11: Poll inbox and task board during idle phase."""
        from tasks import TASKS

        with self._lock:
            if name in self.teammates:
                self.teammates[name]["status"] = "idle"

        for _ in range(IDLE_TIMEOUT // POLL_INTERVAL):
            time.sleep(POLL_INTERVAL)

            # Check inbox
            inbox = self.bus.read_inbox(name)
            if inbox:
                messages.append({"role": "user", "content": f"<inbox>\n{inbox}\n</inbox>"})
                return True

            # s11: Scan task board for unclaimed tasks
            unclaimed = TASKS.scan_unclaimed()
            if unclaimed:
                task = unclaimed[0]
                TASKS.claim(task["id"], name)
                messages.append({
                    "role": "user",
                    "content": f"<auto-claimed>Task #{task['id']}: {task['subject']}</auto-claimed>",
                })
                return True

        return False  # timeout → shutdown

    def list_all(self) -> str:
        with self._lock:
            if not self.teammates:
                return "(no teammates)"
            lines = []
            for name, info in self.teammates.items():
                lines.append(f"  {name}: [{info['status']}] role={info['role']}")
            return "\n".join(lines)

    def send_shutdown(self, name: str) -> str:
        """s10: Send shutdown request to teammate."""
        if name not in self.teammates:
            return f"Error: Unknown teammate '{name}'"
        req_id = uuid.uuid4().hex[:8]
        self.bus.send(name, "lead", f"shutdown_request:{req_id}", "shutdown_request")
        return f"Shutdown request sent to {name} (req_id={req_id})"


# ── Singletons (initialized lazily in tools.py) ──
BUS: Optional[MessageBus] = None
TEAM: Optional[TeammateManager] = None


def init_team(provider: Provider):
    global BUS, TEAM
    BUS = MessageBus()
    TEAM = TeammateManager(BUS, provider)


# ── Tool definitions ──
TEAM_TOOL_DEFS = [
    {
        "name": "spawn_teammate",
        "description": "Spawn a persistent teammate agent that runs in background.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Teammate name"},
                "role": {"type": "string", "description": "Role description"},
            },
            "required": ["name"],
        },
    },
    {
        "name": "list_teammates",
        "description": "List all teammates and their status.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "send_message",
        "description": "Send a message to a teammate.",
        "parameters": {
            "type": "object",
            "properties": {
                "to": {"type": "string", "description": "Teammate name"},
                "content": {"type": "string", "description": "Message content"},
            },
            "required": ["to", "content"],
        },
    },
    {
        "name": "read_inbox",
        "description": "Read and drain your inbox messages.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "broadcast",
        "description": "Send a message to all teammates.",
        "parameters": {
            "type": "object",
            "properties": {
                "content": {"type": "string", "description": "Message content"},
            },
            "required": ["content"],
        },
    },
    {
        "name": "idle",
        "description": "Signal that you have no more work and enter idle polling mode.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "shutdown_teammate",
        "description": "Request a teammate to shut down gracefully (s10 protocol).",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Teammate name"},
            },
            "required": ["name"],
        },
    },
    {
        "name": "shutdown_response",
        "description": "Respond to a shutdown request (teammates only).",
        "parameters": {
            "type": "object",
            "properties": {
                "approve": {"type": "boolean", "description": "Approve shutdown"},
            },
            "required": ["approve"],
        },
    },
]
