#!/usr/bin/env python3
"""
TinyCode - A tiny AI coding agent with rich CLI.

Supports OpenAI-compatible APIs and Google Gemini.
Implements s01-s12 + Tavily search + MCP + skills.sh ecosystem.

Usage:
  python main.py                                    # interactive mode
  python main.py -p openai -m gpt-4o                # OpenAI
  python main.py -p gemini -m gemini-2.0-flash      # Gemini
  python main.py -p openai -m deepseek-chat \\
    --base-url https://api.deepseek.com/v1           # DeepSeek
  echo "list files" | python main.py                # pipe mode
  python main.py --install-skill vercel-labs/agent-skills  # install skills
"""

import argparse
import os
import sys

from dotenv import load_dotenv

load_dotenv(override=True)

from rich.console import Console
from rich.text import Text
from rich.table import Table
from rich.panel import Panel

from prompt_toolkit import PromptSession
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.keys import Keys
from prompt_toolkit.completion import PathCompleter, merge_completers, WordCompleter
from prompt_toolkit.formatted_text import HTML
from prompt_toolkit.styles import Style as PTStyle

from agent import agent_loop, PermissionManager
from providers import create_provider
from tools import WORKDIR, TOOL_DEFS, register_provider_tools, register_mcp_tools
from skills import SKILL_LOADER
from todo import TODO
from tasks import TASKS
from background import BG
from compact import auto_compact
from memory import MEMORY, EPISODES, CONTEXT, auto_save_episode

console = Console()

BANNER = r"""[bold cyan]
  ╔╦╗╦╔╗╔╦ ╦  ╔═╗╔═╗╔╦╗╔═╗
   ║ ║║║║╚╦╝  ║  ║ ║ ║║║╣
   ╩ ╩╝╚╝ ╩   ╚═╝╚═╝═╩╝╚═╝
[/][dim]  AI Coding Agent • s01-s12 + Search + MCP + Skills[/]"""

SYSTEM_PROMPT = """You are TinyCode, a fast AI coding agent working in: {cwd}

Rules:
- Use tools to accomplish tasks. Act, don't just explain.
- Read files before editing them.
- Be concise in your responses.
- When creating files, use write_file. When modifying, use edit_file.
- Run bash commands to test, build, install dependencies, etc.
- If a task has multiple steps, create a todo list first, then execute.
- For long-running commands, use background_run instead of bash.
- For subtasks that would bloat context, delegate to a subagent.
- Use task_create/task_update for complex multi-step projects.
- For parallel isolated work, create worktrees.
- Use web_search to find information online when needed.

Available skills (invoke with /skill-name):
{skills}
"""

# Built-in slash commands (skills are added dynamically)
BUILTIN_COMMANDS = {
    "/help":         "Show available commands",
    "/clear":        "Clear conversation history",
    "/compact":      "Compress history (LLM summarize)",
    "/model":        "Show current model info",
    "/tools":        "List available tools",
    "/perms":        "Show permission settings",
    "/todo":         "Show current todo list",
    "/tasks":        "Show task board",
    "/bg":           "Show background tasks",
    "/team":         "Show teammate status",
    "/skills":       "List available skills",
    "/skill-add":    "Install skills from GitHub (e.g. /skill-add owner/repo)",
    "/skill-remove": "Remove an installed skill",
    "/mcp":          "Show MCP server status",
    "/memory":       "Show memory stats and index",
    "/remember":     "Ask Agent to remember something (e.g. /remember I prefer pytest)",
    "/forget":       "Delete a memory (e.g. /forget memory-name)",
    "/quit":         "Exit TinyCode",
}


# ── Argument parsing ──────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(
        description="TinyCode - AI Coding Agent",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "-p", "--provider",
        default=os.getenv("TINYCODE_PROVIDER", "openai"),
        choices=["openai", "gemini"],
        help="LLM provider (default: openai)",
    )
    parser.add_argument(
        "-m", "--model",
        default=os.getenv("TINYCODE_MODEL"),
        help="Model name (e.g. gpt-4o, gemini-2.0-flash)",
    )
    parser.add_argument(
        "--base-url",
        default=os.getenv("TINYCODE_BASE_URL") or os.getenv("OPENAI_BASE_URL"),
        help="API base URL (for OpenAI-compatible providers)",
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help="API key (or set OPENAI_API_KEY / GEMINI_API_KEY env var)",
    )
    parser.add_argument(
        "--max-rounds",
        type=int,
        default=int(os.getenv("TINYCODE_MAX_ROUNDS", "30")),
        help="Max agent loop rounds per query (default: 30)",
    )
    parser.add_argument(
        "--mcp-config",
        default=None,
        help="Path to MCP config file (default: auto-detect mcp.json)",
    )
    parser.add_argument(
        "--install-skill",
        metavar="SOURCE",
        default=None,
        help="Install skill(s) from GitHub (owner/repo) or local path, then exit",
    )
    parser.add_argument(
        "--install-skill-global",
        action="store_true",
        help="Install skills globally (~/.tinycode/skills/)",
    )
    return parser.parse_args()


def resolve_config(args):
    provider = args.provider
    api_key = args.api_key
    model = args.model
    base_url = args.base_url

    if provider == "gemini":
        api_key = api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        model = model or "gemini-2.0-flash"
        if not api_key:
            console.print("[yellow]Error: Set GEMINI_API_KEY or use --api-key[/]")
            sys.exit(1)
    else:
        api_key = api_key or os.getenv("OPENAI_API_KEY")
        model = model or "gpt-4o"
        if not api_key:
            console.print("[yellow]Error: Set OPENAI_API_KEY or use --api-key[/]")
            sys.exit(1)

    return provider, api_key, model, base_url


# ── Slash command handlers ────────────────────────────────────

def cmd_help():
    # Built-in commands
    table = Table(title="Commands", show_header=False, border_style="dim", padding=(0, 2))
    table.add_column(style="cyan bold")
    table.add_column(style="dim")
    for cmd, desc in BUILTIN_COMMANDS.items():
        table.add_row(cmd, desc)
    table.add_row("", "")
    table.add_row("Esc+Enter", "New line in input")
    table.add_row("Ctrl+C", "Interrupt generation")
    table.add_row("Ctrl+D", "Exit")
    console.print(table)

    # Skill commands
    skill_names = SKILL_LOADER.list_names()
    if skill_names:
        console.print()
        table2 = Table(title="Skills (use as /skill-name [args])", show_header=False,
                       border_style="dim", padding=(0, 2))
        table2.add_column(style="green bold")
        table2.add_column(style="dim")
        for name in skill_names:
            skill = SKILL_LOADER.skills[name]
            desc = skill.description
            if len(desc) > 60:
                desc = desc[:57] + "..."
            table2.add_row(f"/{name}", desc)
        console.print(table2)


def cmd_tools():
    table = Table(title="Available Tools", border_style="dim")
    table.add_column("Tool", style="cyan bold", no_wrap=True)
    table.add_column("Description")
    categories = {
        "Base": ["bash", "read_file", "write_file", "edit_file", "list_files"],
        "Search": ["web_search", "web_extract"],
        "Planning": ["todo", "task_create", "task_update", "task_list", "task_get"],
        "Agent": ["subagent", "load_skill"],
        "Memory": ["memory_save", "memory_read", "memory_search", "memory_delete"],
        "Background": ["background_run", "check_background"],
        "Team": ["spawn_teammate", "list_teammates", "send_message", "read_inbox",
                 "broadcast", "idle", "shutdown_teammate", "shutdown_response"],
        "Worktree": ["worktree_create", "worktree_run", "worktree_status",
                     "worktree_list", "worktree_remove", "worktree_events"],
    }
    known_names = set()
    for names in categories.values():
        known_names.update(names)

    for category, names in categories.items():
        for t in TOOL_DEFS:
            if t["name"] in names:
                table.add_row(f"[dim]{category}[/] {t['name']}", t["description"])

    # MCP tools (dynamic)
    for t in TOOL_DEFS:
        if t["name"].startswith("mcp__"):
            table.add_row(f"[dim]MCP[/] {t['name']}", t["description"])

    console.print(table)


def cmd_model(provider_name, model, base_url):
    console.print(f"  [cyan]Provider:[/] {provider_name}")
    console.print(f"  [cyan]Model:[/]    {model}")
    if base_url:
        console.print(f"  [cyan]Base URL:[/] {base_url}")
    console.print(f"  [cyan]Workdir:[/]  {WORKDIR}")
    console.print(f"  [cyan]Tools:[/]    {len(TOOL_DEFS)}")


def cmd_perms(perm_mgr):
    console.print("  [cyan]Always allowed:[/]")
    for t in sorted(perm_mgr.always_allow):
        console.print(f"    - {t}")


def cmd_compact(history, provider, system):
    if len(history) < 4:
        console.print("  [dim]History too short to compact.[/]")
        return
    console.print("  [dim]Compacting history...[/]")
    result = auto_compact(history, provider, system)
    history[:] = result
    console.print(f"  [green]Compacted to {len(result)} messages.[/]")


def cmd_todo():
    output = TODO.render()
    console.print(Panel(output, title="Todo", border_style="cyan", padding=(0, 1)))


def cmd_tasks():
    output = TASKS.list_all()
    console.print(Panel(output, title="Task Board", border_style="cyan", padding=(0, 1)))


def cmd_bg():
    output = BG.check()
    console.print(Panel(output, title="Background Tasks", border_style="cyan", padding=(0, 1)))


def cmd_team():
    try:
        from team import TEAM
        if TEAM:
            output = TEAM.list_all()
        else:
            output = "(team not initialized)"
    except Exception:
        output = "(team not initialized)"
    console.print(Panel(output, title="Team", border_style="cyan", padding=(0, 1)))


def cmd_skills():
    names = SKILL_LOADER.list_names()
    if not names:
        console.print("  [dim]No skills installed.[/]")
        console.print("  [dim]Install with: /skill-add owner/repo[/]")
        console.print("  [dim]Or add SKILL.md to: .tinycode/skills/ or ~/.tinycode/skills/[/]")
    else:
        table = Table(title=f"Installed Skills ({len(names)})", border_style="dim")
        table.add_column("Skill", style="green bold")
        table.add_column("Description")
        table.add_column("Location", style="dim")
        for name in names:
            skill = SKILL_LOADER.skills[name]
            desc = skill.description
            if len(desc) > 50:
                desc = desc[:47] + "..."
            loc = str(skill.skill_dir.parent.name)
            table.add_row(f"/{name}", desc, loc)
        console.print(table)


def cmd_skill_add(args_str: str):
    """Install skills from source."""
    parts = args_str.strip().split()
    if not parts:
        console.print("  [yellow]Usage: /skill-add owner/repo [-g][/]")
        return
    source = parts[0]
    global_install = "-g" in parts or "--global" in parts
    console.print(f"  [dim]Installing from {source}...[/]")
    result = SKILL_LOADER.install(source, global_install=global_install)
    if result.startswith("Error"):
        console.print(f"  [red]{result}[/]")
    else:
        console.print(f"  [green]{result}[/]")


def cmd_skill_remove(args_str: str):
    """Remove an installed skill."""
    name = args_str.strip()
    if not name:
        console.print("  [yellow]Usage: /skill-remove skill-name[/]")
        return
    result = SKILL_LOADER.remove(name)
    if result.startswith("Error"):
        console.print(f"  [red]{result}[/]")
    else:
        console.print(f"  [green]{result}[/]")


def cmd_memory():
    """Show memory stats and index."""
    stats = MEMORY.stats()
    console.print(Panel(stats, title="Memory", border_style="magenta", padding=(0, 1)))
    index = MEMORY.get_index()
    if index and "(no memories saved)" not in index:
        console.print(Panel(index, title="Memory Index", border_style="dim", padding=(0, 1)))


def cmd_remember(args_str: str, history: list, provider, system: str, perm_mgr, max_rounds: int):
    """Ask the Agent to remember something."""
    if not args_str:
        console.print("  [yellow]Usage: /remember <what to remember>[/]")
        return
    content = (
        f"The user explicitly asks you to remember the following. "
        f"Save it to memory using memory_save with the appropriate type "
        f"(user/feedback/project/reference):\n\n{args_str}"
    )
    history.append({"role": "user", "content": content})
    agent_loop(provider, history, system=system, max_rounds=max_rounds, permissions=perm_mgr)
    console.print()


def cmd_forget(args_str: str):
    """Delete a memory."""
    if not args_str:
        console.print("  [yellow]Usage: /forget <memory-name>[/]")
        return
    result = MEMORY.delete(args_str.strip())
    if result.startswith("Error"):
        console.print(f"  [red]{result}[/]")
    else:
        console.print(f"  [green]{result}[/]")


def cmd_mcp(args_str: str = ""):
    """Show MCP status or restart."""
    from mcp_client import MCP

    subcmd = args_str.strip()
    if subcmd == "restart":
        result = MCP.restart()
        console.print(Panel(result, title="MCP Restart", border_style="cyan", padding=(0, 1)))
    else:
        output = MCP.status()
        console.print(Panel(output, title="MCP Servers", border_style="cyan", padding=(0, 1)))


# ── Prompt toolkit setup ──────────────────────────────────────

def create_prompt_session():
    history_file = os.path.expanduser("~/.tinycode_history")

    bindings = KeyBindings()

    @bindings.add(Keys.Escape, Keys.Enter)
    def _(event):
        event.current_buffer.insert_text("\n")

    # Build completer with all commands + skill names
    all_commands = list(BUILTIN_COMMANDS.keys())
    for name in SKILL_LOADER.list_names():
        all_commands.append(f"/{name}")

    slash_completer = WordCompleter(all_commands, sentence=True)
    path_completer = PathCompleter(expanduser=True)
    completer = merge_completers([slash_completer, path_completer])

    style = PTStyle.from_dict({"prompt": "#00cc00 bold"})

    return PromptSession(
        history=FileHistory(history_file),
        key_bindings=bindings,
        completer=completer,
        complete_while_typing=False,
        style=style,
        multiline=False,
    )


# ── Main ──────────────────────────────────────────────────────

def main():
    args = parse_args()

    # ── Skill install mode (run and exit) ──
    if args.install_skill:
        result = SKILL_LOADER.install(args.install_skill, global_install=args.install_skill_global)
        if result.startswith("Error"):
            console.print(f"[red]{result}[/]")
            sys.exit(1)
        else:
            console.print(f"[green]{result}[/]")
            sys.exit(0)

    provider_name, api_key, model, base_url = resolve_config(args)

    provider = create_provider(
        provider=provider_name,
        api_key=api_key,
        model=model,
        base_url=base_url,
    )

    # Register provider-dependent tools (subagent, team)
    register_provider_tools(provider)

    # Register MCP tools
    mcp_errors = register_mcp_tools(args.mcp_config)

    base_system = SYSTEM_PROMPT.format(
        cwd=WORKDIR,
        skills=SKILL_LOADER.get_descriptions(),
    )
    # Enhance system prompt with memory layers
    system = CONTEXT.build_system_prompt(base_system)
    is_tty = sys.stdin.isatty()

    # ── Pipe mode ──
    if not is_tty:
        query = sys.stdin.read().strip()
        if not query:
            return
        messages = [{"role": "user", "content": query}]
        agent_loop(provider, messages, system=system, max_rounds=args.max_rounds)
        return

    # ── Interactive mode ──
    console.print(BANNER)
    console.print()
    console.print(f"  [dim]Provider: {provider_name} | Model: {model}[/]")
    console.print(f"  [dim]Workdir:  {WORKDIR}[/]")
    console.print(f"  [dim]Tools:    {len(TOOL_DEFS)}[/]")

    # Show search status
    from search import is_available as tavily_available
    if tavily_available():
        console.print(f"  [dim]Search:   Tavily enabled[/]")

    # Show skill count
    skill_count = len(SKILL_LOADER.list_names())
    if skill_count:
        console.print(f"  [dim]Skills:   {skill_count} loaded[/]")

    # Show memory status
    mem_count = sum(1 for _ in MEMORY.dir.glob("*.md") if _.name != "MEMORY.md")
    ep_count = EPISODES.count()
    if mem_count or ep_count:
        console.print(f"  [dim]Memory:   {mem_count} memories, {ep_count} episodes[/]")

    # Show MCP status
    from mcp_client import MCP
    if MCP.connections:
        mcp_tools = sum(len(c.tools) for c in MCP.connections.values())
        console.print(f"  [dim]MCP:      {len(MCP.connections)} server(s), {mcp_tools} tools[/]")
    for err in mcp_errors:
        console.print(f"  [yellow]MCP: {err}[/]")

    if base_url:
        console.print(f"  [dim]Base URL: {base_url}[/]")
    console.print(f"  [dim]Type /help for commands, Esc+Enter for newline[/]")
    console.print()

    session = create_prompt_session()
    history: list[dict] = []
    perm_mgr = PermissionManager()

    while True:
        try:
            query = session.prompt(HTML("<prompt>tinycode &gt; </prompt>"))
        except KeyboardInterrupt:
            continue
        except EOFError:
            console.print("[dim]Bye![/]")
            break

        query = query.strip()
        if not query:
            continue

        # ── Slash commands ──
        if query.startswith("/"):
            parts = query.split(None, 1)
            cmd = parts[0].lower()
            cmd_args = parts[1] if len(parts) > 1 else ""

            # Built-in commands
            if cmd in ("/quit", "/exit", "/q"):
                console.print("[dim]Bye![/]")
                break
            elif cmd == "/help":
                cmd_help()
            elif cmd == "/clear":
                history.clear()
                perm_mgr = PermissionManager()
                console.print("  [dim]History and permissions cleared.[/]")
            elif cmd == "/tools":
                cmd_tools()
            elif cmd == "/model":
                cmd_model(provider_name, model, base_url)
            elif cmd == "/perms":
                cmd_perms(perm_mgr)
            elif cmd == "/compact":
                cmd_compact(history, provider, system)
            elif cmd == "/todo":
                cmd_todo()
            elif cmd == "/tasks":
                cmd_tasks()
            elif cmd == "/bg":
                cmd_bg()
            elif cmd == "/team":
                cmd_team()
            elif cmd == "/skills":
                cmd_skills()
            elif cmd == "/skill-add":
                cmd_skill_add(cmd_args)
            elif cmd == "/skill-remove":
                cmd_skill_remove(cmd_args)
            elif cmd == "/mcp":
                cmd_mcp(cmd_args)
            elif cmd == "/memory":
                cmd_memory()
            elif cmd == "/remember":
                cmd_remember(cmd_args, history, provider, system, perm_mgr, args.max_rounds)
            elif cmd == "/forget":
                cmd_forget(cmd_args)
            else:
                # ── Check if it's a skill invocation ──
                skill_name = cmd.lstrip("/")
                content = SKILL_LOADER.invoke(skill_name, cmd_args)
                if content is not None:
                    # Inject skill content as user message
                    history.append({"role": "user", "content": content})
                    console.print(f"  [green]Loaded skill: {skill_name}[/]")
                    agent_loop(
                        provider, history, system=system,
                        max_rounds=args.max_rounds, permissions=perm_mgr,
                    )
                    console.print()
                else:
                    console.print(f"  [yellow]Unknown command: {cmd}[/]")
                    console.print(f"  [dim]Type /help for available commands[/]")
            continue

        # ── Regular query ──
        history.append({"role": "user", "content": query})

        pre_len = len(history)
        agent_loop(
            provider,
            history,
            system=system,
            max_rounds=args.max_rounds,
            permissions=perm_mgr,
        )

        # Auto-save episode if the conversation was meaningful
        if len(history) > pre_len + 2:
            try:
                auto_save_episode(history[pre_len - 1:])
            except Exception:
                pass

        # Rebuild system prompt (memory may have been updated)
        system = CONTEXT.build_system_prompt(base_system)

        console.print()


if __name__ == "__main__":
    main()
