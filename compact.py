"""
s06 - Context Compression: Three-layer strategy to manage context window.

Layer 1: Micro-compact — replace old tool results with placeholders every turn.
Layer 2: Auto-compact — when estimated tokens > threshold, summarize via LLM.
Layer 3: Manual compact — agent or user triggers summarization on demand.
"""

import json
import time
from pathlib import Path

KEEP_RECENT = 3        # tool results to keep in full
TOKEN_THRESHOLD = 40000  # estimated tokens before auto-compact
TRANSCRIPT_DIR = Path(".transcripts")


def estimate_tokens(messages: list[dict]) -> int:
    """Rough token estimate: ~4 chars per token."""
    total = 0
    for msg in messages:
        content = msg.get("content", "")
        if isinstance(content, str):
            total += len(content) // 4
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict):
                    total += len(json.dumps(part, default=str)) // 4
    return total


def micro_compact(messages: list[dict]) -> list[dict]:
    """Layer 1: Replace old tool results with short placeholders."""
    tool_results = []
    for i, msg in enumerate(messages):
        if msg["role"] == "tool":
            tool_results.append((i, msg))

    if len(tool_results) <= KEEP_RECENT:
        return messages

    for _, msg in tool_results[:-KEEP_RECENT]:
        content = msg.get("content", "")
        if len(content) > 200:
            name = msg.get("name", "tool")
            msg["content"] = f"[Previous {name} result truncated]"

    return messages


def auto_compact(messages: list[dict], provider, system: str = "") -> list[dict]:
    """Layer 2/3: Summarize conversation via LLM, save transcript to disk."""
    # Save full transcript
    TRANSCRIPT_DIR.mkdir(exist_ok=True)
    transcript_path = TRANSCRIPT_DIR / f"transcript_{int(time.time())}.jsonl"
    with open(transcript_path, "w") as f:
        for msg in messages:
            f.write(json.dumps(msg, default=str) + "\n")

    # Build summary request
    # Truncate messages for summary to avoid exceeding context
    msg_dump = json.dumps(messages, default=str)
    if len(msg_dump) > 80000:
        msg_dump = msg_dump[:80000] + "... (truncated)"

    summary_messages = [
        {
            "role": "user",
            "content": (
                "Summarize this conversation for continuity. Include:\n"
                "- Key decisions and context\n"
                "- Files created/modified and their purposes\n"
                "- Current state and pending tasks\n"
                "- Important errors or issues encountered\n\n"
                "Conversation:\n" + msg_dump
            ),
        }
    ]

    try:
        response = provider.chat(
            messages=summary_messages,
            tools=[],
            system="You are a conversation summarizer. Be concise but complete.",
        )
        summary = response.text
    except Exception as e:
        return messages  # keep original on failure

    if not summary:
        return messages

    return [
        {"role": "user", "content": f"[Previous conversation summary]\n\n{summary}"},
        {"role": "assistant", "content": "Understood. I have the context from our previous conversation. How can I continue helping?"},
    ]


def should_auto_compact(messages: list[dict]) -> bool:
    """Check if auto-compact should trigger."""
    return estimate_tokens(messages) > TOKEN_THRESHOLD
