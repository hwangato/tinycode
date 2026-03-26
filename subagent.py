"""
s04 - Subagent: Spawn child agents with isolated context.

The child agent gets a fresh messages[], runs its own agent loop,
and returns only a text summary. The full child context is discarded.
"""

from providers import Provider

SUBAGENT_SYSTEM = """You are a sub-agent. Complete the given task using tools, then provide a concise summary of what you did and found. Be efficient."""


def run_subagent(prompt: str, provider: Provider, max_rounds: int = 20) -> str:
    """Run a subagent with isolated context. Returns summary text only."""
    from tools import TOOL_DEFS, TOOL_HANDLERS

    child_tools = [t for t in TOOL_DEFS if t["name"] not in ("subagent", "spawn_teammate")]
    sub_messages = [{"role": "user", "content": prompt}]

    for _ in range(max_rounds):
        try:
            response = provider.chat(
                messages=sub_messages,
                tools=child_tools,
                system=SUBAGENT_SYSTEM,
            )
        except Exception as e:
            return f"Subagent error: {e}"

        assistant_msg = {"role": "assistant", "content": response.text or ""}
        if response.has_tool_calls:
            assistant_msg["tool_calls"] = response.tool_calls
        sub_messages.append(assistant_msg)

        if not response.has_tool_calls:
            break

        for tc in response.tool_calls:
            handler = TOOL_HANDLERS.get(tc.name)
            if not handler:
                output = f"Error: unknown tool '{tc.name}'"
            else:
                try:
                    output = handler(**tc.arguments)
                except Exception as e:
                    output = f"Error: {e}"

            sub_messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "name": tc.name,
                "content": str(output)[:50_000],
            })

    # Return only the final text — full context discarded
    return response.text if response.text else "(subagent completed with no summary)"


# ── Tool definition ──
# Note: handler is set dynamically in tools.py since it needs provider reference
SUBAGENT_TOOL_DEFS = [
    {
        "name": "subagent",
        "description": "Spawn a sub-agent with fresh context to handle a subtask. Returns only a text summary. Use for tasks that would bloat the main context (reading many files, exploring, etc.).",
        "parameters": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Task description for the sub-agent"},
            },
            "required": ["prompt"],
        },
    },
]
