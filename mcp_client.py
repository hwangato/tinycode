"""
MCP Client: Connect to MCP (Model Context Protocol) servers.

Manages subprocess-based MCP servers, discovers their tools,
and forwards tool calls. Uses JSON-RPC 2.0 over stdio.

Configuration via mcp.json:
{
  "mcpServers": {
    "name": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"],
      "env": {}
    }
  }
}
"""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Optional


class MCPConnection:
    """Manages a single MCP server subprocess."""

    def __init__(self, name: str, command: str, args: list[str], env: dict = None):
        self.name = name
        self.command = command
        self.args = args
        self.env = env or {}
        self.process: Optional[subprocess.Popen] = None
        self.tools: list[dict] = []
        self._id_counter = 0
        self._lock = threading.Lock()
        self._read_buffer = ""

    def start(self) -> bool:
        """Start the MCP server subprocess and initialize."""
        full_env = dict(os.environ)
        # Resolve env vars like ${VAR}
        for k, v in self.env.items():
            if v.startswith("${") and v.endswith("}"):
                var_name = v[2:-1]
                v = os.getenv(var_name, "")
            full_env[k] = v

        try:
            self.process = subprocess.Popen(
                [self.command] + self.args,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=full_env,
                text=True,
                bufsize=0,
            )
        except FileNotFoundError:
            return False
        except Exception:
            return False

        # Initialize handshake
        resp = self._request("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "tinycode", "version": "1.0.0"},
        })
        if resp is None:
            self.close()
            return False

        # Send initialized notification
        self._notify("notifications/initialized", {})

        # Discover tools
        resp = self._request("tools/list", {})
        if resp and "tools" in resp:
            self.tools = resp["tools"]

        return True

    def call_tool(self, tool_name: str, arguments: dict) -> str:
        """Call a tool on the MCP server."""
        resp = self._request("tools/call", {
            "name": tool_name,
            "arguments": arguments,
        })
        if resp is None:
            return f"Error: MCP server '{self.name}' did not respond"

        if "error" in resp:
            return f"Error: {resp['error']}"

        # Extract content from response
        content_parts = resp.get("content", [])
        texts = []
        for part in content_parts:
            if isinstance(part, dict):
                if part.get("type") == "text":
                    texts.append(part.get("text", ""))
                elif part.get("type") == "resource":
                    texts.append(json.dumps(part, indent=2))
            elif isinstance(part, str):
                texts.append(part)
        return "\n".join(texts) if texts else "(no output)"

    def _next_id(self) -> int:
        with self._lock:
            self._id_counter += 1
            return self._id_counter

    def _request(self, method: str, params: dict) -> Optional[dict]:
        """Send a JSON-RPC request and wait for response."""
        if not self.process or self.process.poll() is not None:
            return None

        req_id = self._next_id()
        msg = json.dumps({
            "jsonrpc": "2.0",
            "id": req_id,
            "method": method,
            "params": params,
        })

        try:
            self.process.stdin.write(msg + "\n")
            self.process.stdin.flush()

            # Read response (with timeout)
            return self._read_response(req_id, timeout=30)
        except (BrokenPipeError, OSError):
            return None

    def _notify(self, method: str, params: dict):
        """Send a JSON-RPC notification (no response expected)."""
        if not self.process or self.process.poll() is not None:
            return
        msg = json.dumps({
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
        })
        try:
            self.process.stdin.write(msg + "\n")
            self.process.stdin.flush()
        except (BrokenPipeError, OSError):
            pass

    def _read_response(self, req_id: int, timeout: float = 30) -> Optional[dict]:
        """Read lines from stdout until we get a response matching req_id."""
        deadline = time.time() + timeout

        while time.time() < deadline:
            if self.process.poll() is not None:
                return None

            try:
                line = self._readline(timeout=1.0)
                if not line:
                    continue

                # Try to parse as JSON-RPC
                data = json.loads(line)

                # Skip notifications (no id)
                if "id" not in data:
                    continue

                if data.get("id") == req_id:
                    if "error" in data:
                        return {"error": data["error"].get("message", str(data["error"]))}
                    return data.get("result", {})
            except json.JSONDecodeError:
                continue
            except Exception:
                continue

        return None

    def _readline(self, timeout: float = 1.0) -> Optional[str]:
        """Read a line from stdout with timeout."""
        import select

        if self.process.stdout is None:
            return None

        try:
            ready, _, _ = select.select([self.process.stdout], [], [], timeout)
            if ready:
                line = self.process.stdout.readline()
                if line:
                    return line.strip()
        except (ValueError, OSError):
            pass
        return None

    def close(self):
        """Shut down the MCP server."""
        if self.process and self.process.poll() is None:
            try:
                self._request("shutdown", {})
                self._notify("exit", {})
                self.process.terminate()
                self.process.wait(timeout=5)
            except Exception:
                try:
                    self.process.kill()
                except Exception:
                    pass

    @property
    def is_alive(self) -> bool:
        return self.process is not None and self.process.poll() is None


class MCPManager:
    """Manage multiple MCP server connections."""

    def __init__(self):
        self.connections: dict[str, MCPConnection] = {}

    def load_config(self, config_path: str) -> list[str]:
        """Load MCP config and start all servers. Returns list of errors."""
        path = Path(config_path)
        if not path.exists():
            return [f"Config not found: {config_path}"]

        try:
            config = json.loads(path.read_text())
        except json.JSONDecodeError as e:
            return [f"Invalid JSON in {config_path}: {e}"]

        servers = config.get("mcpServers", {})
        errors = []

        for name, server_config in servers.items():
            command = server_config.get("command", "")
            args = server_config.get("args", [])
            env = server_config.get("env", {})

            if not command:
                errors.append(f"Server '{name}': missing 'command'")
                continue

            conn = MCPConnection(name, command, args, env)
            if conn.start():
                self.connections[name] = conn
            else:
                errors.append(f"Server '{name}': failed to start ({command})")

        return errors

    def get_all_tool_defs(self) -> list[dict]:
        """Get aggregated tool definitions from all servers, with prefixed names."""
        defs = []
        for server_name, conn in self.connections.items():
            for tool in conn.tools:
                prefixed_name = f"mcp__{server_name}__{tool['name']}"
                defs.append({
                    "name": prefixed_name,
                    "description": f"[MCP:{server_name}] {tool.get('description', '')}",
                    "parameters": tool.get("inputSchema", {
                        "type": "object", "properties": {}
                    }),
                })
        return defs

    def get_all_tool_handlers(self) -> dict:
        """Get handler map for all MCP tools."""
        handlers = {}
        for server_name, conn in self.connections.items():
            for tool in conn.tools:
                prefixed_name = f"mcp__{server_name}__{tool['name']}"
                original_name = tool["name"]
                # Closure to capture current conn and name
                def make_handler(c, n):
                    return lambda **kw: c.call_tool(n, kw)
                handlers[prefixed_name] = make_handler(conn, original_name)
        return handlers

    def status(self) -> str:
        """Return status of all MCP connections."""
        if not self.connections:
            return "(no MCP servers configured)"
        lines = []
        for name, conn in self.connections.items():
            alive = "connected" if conn.is_alive else "disconnected"
            tool_count = len(conn.tools)
            lines.append(f"  {name}: [{alive}] {tool_count} tools")
            for tool in conn.tools:
                lines.append(f"    - mcp__{name}__{tool['name']}: {tool.get('description', '')[:60]}")
        return "\n".join(lines)

    def restart(self, name: str = None) -> str:
        """Restart one or all MCP servers."""
        targets = [name] if name else list(self.connections.keys())
        results = []
        for n in targets:
            conn = self.connections.get(n)
            if not conn:
                results.append(f"  {n}: not found")
                continue
            conn.close()
            if conn.start():
                results.append(f"  {n}: restarted ({len(conn.tools)} tools)")
            else:
                results.append(f"  {n}: restart failed")
        return "\n".join(results)

    def close_all(self):
        """Close all MCP connections."""
        for conn in self.connections.values():
            conn.close()
        self.connections.clear()


# ── Singleton ──
MCP = MCPManager()


def find_mcp_config() -> Optional[str]:
    """Find MCP config file: mcp.json in project or ~/.tinycode/mcp.json global."""
    candidates = [
        Path("mcp.json"),
        Path(".tinycode/mcp.json"),
        Path.home() / ".tinycode" / "mcp.json",
    ]
    for p in candidates:
        if p.exists():
            return str(p)
    return None
