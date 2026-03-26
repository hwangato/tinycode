"""
TinyCode - Agent Loop
Core while-loop with rich UI, permission system, context compression,
background notifications, and todo nag.
"""

import sys
import time
import threading
from typing import Optional

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.syntax import Syntax
from rich.text import Text
from rich.live import Live
from rich.spinner import Spinner

from providers import Provider, LLMResponse, CancelFlag
from tools import TOOL_DEFS, TOOL_HANDLERS
from compact import micro_compact, should_auto_compact, auto_compact
from background import BG
from todo import TODO

console = Console()

# Tools that are safe (read-only) and don't need permission
AUTO_ALLOW_TOOLS = {"read_file", "list_files", "todo", "task_list", "task_get",
                    "load_skill", "check_background", "list_teammates",
                    "web_search", "web_extract",
                    "read_inbox", "idle", "worktree_list", "worktree_events",
                    "memory_save", "memory_read", "memory_search", "memory_delete"}


class PermissionManager:
    """Manages tool execution permissions."""

    def __init__(self):
        self.always_allow: set[str] = set(AUTO_ALLOW_TOOLS)

    def check(self, tool_name: str, args: dict) -> bool:
        if tool_name in self.always_allow:
            return True

        console.print()
        panel = _build_tool_panel(tool_name, args, pending=True)
        console.print(panel)

        try:
            text = Text()
            text.append("  Allow? ", style="bold")
            text.append("[y]es ", style="green")
            text.append("/ [n]o ", style="red")
            text.append("/ [a]lways ", style="cyan")
            console.print(text, end="")
            choice = input().strip().lower()
        except (EOFError, KeyboardInterrupt):
            console.print()
            return False

        if choice in ("a", "always"):
            self.always_allow.add(tool_name)
            return True
        elif choice in ("y", "yes", ""):
            return True
        else:
            return False


def agent_loop(
    provider: Provider,
    messages: list[dict],
    system: str = "",
    max_rounds: int = 50,
    permissions: Optional[PermissionManager] = None,
):
    if permissions is None:
        permissions = PermissionManager()

    round_count = 0
    rounds_since_todo = 0  # s03: nag counter

    while round_count < max_rounds:
        round_count += 1
        cancel = CancelFlag()

        # ── s06: Micro-compact old tool results ──
        micro_compact(messages)

        # ── s06: Auto-compact if token threshold exceeded ──
        if should_auto_compact(messages):
            console.print("  [dim]Auto-compacting context...[/]")
            messages[:] = auto_compact(messages, provider, system)

        # ── s08: Inject background task notifications ──
        bg_notifs = BG.format_notifications()
        if bg_notifs:
            messages.append({"role": "user", "content": bg_notifs})
            console.print(Panel(
                Text(bg_notifs, style="dim"),
                title="background results",
                title_align="left",
                border_style="blue",
                padding=(0, 1),
            ))

        # ── s03: Todo nag reminder ──
        if rounds_since_todo >= 3 and TODO.items:
            if messages and messages[-1]["role"] == "user":
                content = messages[-1].get("content", "")
                if isinstance(content, str):
                    messages[-1]["content"] = (
                        f"<reminder>Update your todos:\n{TODO.render()}</reminder>\n\n"
                        + content
                    )

        # ── Spinner + Streaming ──
        collected_text = []
        first_token = threading.Event()
        spinner_done = threading.Event()

        def on_text(chunk: str):
            if not first_token.is_set():
                first_token.set()
            collected_text.append(chunk)

        def show_spinner():
            with Live(
                Spinner("dots", text="Thinking...", style="cyan"),
                console=console,
                refresh_per_second=10,
                transient=True,
            ) as live:
                while not first_token.is_set() and not spinner_done.is_set():
                    time.sleep(0.05)

        spinner_thread = threading.Thread(target=show_spinner, daemon=True)
        spinner_thread.start()

        # ── Call LLM ──
        try:
            response: LLMResponse = provider.chat(
                messages=messages,
                tools=TOOL_DEFS,
                system=system,
                on_text=on_text,
                cancel=cancel,
            )
        except KeyboardInterrupt:
            cancel.cancel()
            spinner_done.set()
            first_token.set()
            spinner_thread.join(timeout=1)
            console.print("\n[dim italic]  Interrupted[/]")
            partial = "".join(collected_text)
            if partial:
                messages.append({"role": "assistant", "content": partial})
            return
        except Exception as e:
            spinner_done.set()
            first_token.set()
            spinner_thread.join(timeout=1)
            console.print(f"\n[red]  API Error: {e}[/]")
            return
        finally:
            spinner_done.set()
            first_token.set()

        spinner_thread.join(timeout=1)

        # ── Handle interruption ──
        if response.interrupted:
            partial = response.text or "".join(collected_text)
            if partial:
                messages.append({"role": "assistant", "content": partial})
            console.print("\n[dim italic]  Interrupted[/]")
            return

        # ── Render assistant text as Markdown ──
        if response.text:
            console.print()
            try:
                md = Markdown(response.text)
                console.print(md)
            except Exception:
                console.print(response.text)

        # ── Append assistant message ──
        assistant_msg = {"role": "assistant", "content": response.text or ""}
        if response.has_tool_calls:
            assistant_msg["tool_calls"] = response.tool_calls
        messages.append(assistant_msg)

        # ── No tool calls → done ──
        if not response.has_tool_calls:
            return

        # ── Execute tools ──
        used_todo = False
        for tc in response.tool_calls:
            if tc.name == "todo":
                used_todo = True

            handler = TOOL_HANDLERS.get(tc.name)
            if not handler:
                output = f"Error: unknown tool '{tc.name}'"
                _print_tool_result(tc.name, output, success=False)
                messages.append({
                    "role": "tool", "tool_call_id": tc.id,
                    "name": tc.name, "content": output,
                })
                continue

            # ── Permission check ──
            if not permissions.check(tc.name, tc.arguments):
                output = "Error: permission denied by user"
                _print_tool_result(tc.name, output, success=False)
                messages.append({
                    "role": "tool", "tool_call_id": tc.id,
                    "name": tc.name, "content": output,
                })
                continue

            # Show tool panel for auto-allowed tools
            if tc.name in permissions.always_allow:
                panel = _build_tool_panel(tc.name, tc.arguments, pending=False)
                console.print()
                console.print(panel)

            # ── Execute ──
            try:
                with console.status(f"  Running {tc.name}...", spinner="dots"):
                    output = handler(**tc.arguments)
            except KeyboardInterrupt:
                output = "Error: interrupted by user"
            except Exception as e:
                output = f"Error: {e}"

            success = not str(output).startswith("Error")
            _print_tool_result(tc.name, str(output), success=success)

            messages.append({
                "role": "tool", "tool_call_id": tc.id,
                "name": tc.name, "content": str(output),
            })

        # s03: Track todo usage
        rounds_since_todo = 0 if used_todo else rounds_since_todo + 1

    console.print(f"\n[yellow]  Reached max {max_rounds} rounds[/]")


# ── UI Helpers ─────────────────────────────────────────────────


def _build_tool_panel(name: str, args: dict, pending: bool = False) -> Panel:
    style = "yellow" if pending else "cyan"
    title_prefix = "? " if pending else ""

    if name == "bash":
        cmd = args.get("command", "")
        content = Syntax(cmd, "bash", theme="monokai", word_wrap=True)
        title = f"{title_prefix}bash"
    elif name == "write_file":
        path = args.get("path", "")
        body = args.get("content", "")
        ext = path.rsplit(".", 1)[-1] if "." in path else ""
        lang_map = {
            "py": "python", "js": "javascript", "ts": "typescript",
            "tsx": "tsx", "jsx": "jsx", "rs": "rust", "go": "go",
            "java": "java", "c": "c", "cpp": "cpp", "h": "c",
            "html": "html", "css": "css", "json": "json", "yaml": "yaml",
            "yml": "yaml", "toml": "toml", "md": "markdown", "sh": "bash",
            "sql": "sql", "rb": "ruby", "swift": "swift",
        }
        lang = lang_map.get(ext, "text")
        lines = body.splitlines()
        if len(lines) > 40:
            display = "\n".join(lines[:35]) + f"\n... ({len(lines) - 35} more lines)"
        else:
            display = body
        content = Syntax(display, lang, theme="monokai", word_wrap=True)
        title = f"{title_prefix}write {path}"
    elif name == "edit_file":
        path = args.get("path", "")
        old = args.get("old_text", "")
        new = args.get("new_text", "")
        diff_text = ""
        for line in old.splitlines():
            diff_text += f"- {line}\n"
        for line in new.splitlines():
            diff_text += f"+ {line}\n"
        content = Syntax(diff_text.rstrip(), "diff", theme="monokai", word_wrap=True)
        title = f"{title_prefix}edit {path}"
    elif name == "read_file":
        path = args.get("path", "")
        limit = args.get("limit")
        extra = f" (limit={limit})" if limit else ""
        content = Text(f"{path}{extra}", style="dim")
        title = f"{title_prefix}read"
    elif name == "list_files":
        path = args.get("path", ".")
        content = Text(path, style="dim")
        title = f"{title_prefix}ls"
    elif name == "subagent":
        prompt = args.get("prompt", "")
        content = Text(prompt[:200] + ("..." if len(prompt) > 200 else ""), style="dim")
        title = f"{title_prefix}subagent"
    elif name == "background_run":
        cmd = args.get("command", "")
        content = Syntax(cmd, "bash", theme="monokai", word_wrap=True)
        title = f"{title_prefix}background"
    elif name == "spawn_teammate":
        n = args.get("name", "")
        r = args.get("role", "general")
        content = Text(f"name={n}, role={r}", style="dim")
        title = f"{title_prefix}spawn"
    elif name == "send_message":
        to = args.get("to", "")
        msg = args.get("content", "")
        content = Text(f"to={to}: {msg[:200]}", style="dim")
        title = f"{title_prefix}message"
    elif name.startswith("worktree_"):
        content = Text(str(args), style="dim")
        title = f"{title_prefix}{name.replace('_', ' ')}"
    elif name.startswith("task_"):
        content = Text(str(args), style="dim")
        title = f"{title_prefix}{name.replace('_', ' ')}"
    elif name == "todo":
        items = args.get("items", [])
        lines = []
        for item in items:
            marker = {"pending": "[ ]", "in_progress": "[>]", "completed": "[x]"}.get(
                item.get("status", "pending"), "[?]")
            lines.append(f"{marker} {item.get('id', '?')}: {item.get('text', '')}")
        content = Text("\n".join(lines) if lines else "(empty)", style="dim")
        title = f"{title_prefix}todo"
    elif name == "web_search":
        query = args.get("query", "")
        content = Text(query, style="dim")
        title = f"{title_prefix}search"
    elif name == "web_extract":
        url = args.get("url", "")
        content = Text(url, style="dim")
        title = f"{title_prefix}extract"
    elif name == "memory_save":
        mem_name = args.get("name", "")
        mem_type = args.get("type", "")
        desc = args.get("description", "")
        content = Text(f"[{mem_type}] {mem_name}: {desc}", style="dim")
        title = f"{title_prefix}memory save"
    elif name == "memory_read":
        content = Text(args.get("name", ""), style="dim")
        title = f"{title_prefix}memory read"
    elif name == "memory_search":
        content = Text(args.get("query", ""), style="dim")
        title = f"{title_prefix}memory search"
    elif name == "memory_delete":
        content = Text(args.get("name", ""), style="dim")
        title = f"{title_prefix}memory delete"
    elif name.startswith("mcp__"):
        parts = name.split("__", 2)
        server = parts[1] if len(parts) > 1 else "?"
        tool = parts[2] if len(parts) > 2 else name
        content = Text(str(args)[:200], style="dim")
        title = f"{title_prefix}mcp:{server}/{tool}"
    else:
        content = Text(str(args)[:200], style="dim")
        title = f"{title_prefix}{name}"

    return Panel(
        content,
        title=title,
        title_align="left",
        border_style=style,
        padding=(0, 1),
    )


def _print_tool_result(name: str, output: str, success: bool = True, max_lines: int = 30):
    style = "green" if success else "red"
    lines = output.splitlines()

    if len(lines) <= 3 and len(output) < 200:
        console.print(f"  [dim]{output}[/]")
    else:
        display_lines = lines[:max_lines]
        if len(lines) > max_lines:
            display_lines.append(f"... ({len(lines) - max_lines} more lines)")
        result_text = "\n".join(display_lines)
        console.print(Panel(
            Text(result_text, style="dim"),
            title=f"{'ok' if success else 'error'}",
            title_align="left",
            border_style=style,
            padding=(0, 1),
        ))
