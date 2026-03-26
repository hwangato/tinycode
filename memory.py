"""
Memory System: Hierarchical memory for the AI coding agent.

Three layers:
  1. Project Instructions (TINYCODE.md) — user-written project rules
  2. Structured Memory (.tinycode/memory/*.md) — LLM-managed memories
     Types: user, feedback, project, reference
  3. Episodic Memory (.tinycode/memory/episodes/) — auto-saved task summaries

The LLM decides what to store/retrieve via memory_save/memory_read/memory_search tools.
MEMORY.md index is always loaded into the system prompt so the LLM can judge relevance.
"""

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

MEMORY_DIR = Path(".tinycode/memory")
EPISODES_DIR = MEMORY_DIR / "episodes"
MEMORY_INDEX = MEMORY_DIR / "MEMORY.md"
PROJECT_INSTRUCTIONS = Path(os.getcwd()).resolve() / "TINYCODE.md"

VALID_TYPES = {"user", "feedback", "project", "reference"}


# ── MemoryStore: Structured memory files ──────────────────────


class MemoryStore:
    """Read/write individual memory .md files with frontmatter."""

    def __init__(self, memory_dir: Path = MEMORY_DIR):
        self.dir = memory_dir
        self.dir.mkdir(parents=True, exist_ok=True)

    def save(self, name: str, description: str, mem_type: str, content: str) -> str:
        """Save or update a memory file and update the index."""
        if mem_type not in VALID_TYPES:
            return f"Error: type must be one of {VALID_TYPES}"
        if not name or not content:
            return "Error: name and content are required"

        # Sanitize filename
        slug = re.sub(r"[^a-z0-9_-]", "_", name.lower().strip())
        filename = f"{mem_type}_{slug}.md"
        filepath = self.dir / filename

        # Write memory file with frontmatter
        file_content = f"""---
name: {name}
description: {description}
type: {mem_type}
updated: {datetime.now().isoformat()}
---

{content}
"""
        filepath.write_text(file_content)

        # Update index
        self._update_index()

        return f"Saved memory '{name}' ({mem_type}) -> {filename}"

    def read(self, name: str) -> str:
        """Read a memory by name (searches all memory files)."""
        for filepath in self.dir.glob("*.md"):
            if filepath.name == "MEMORY.md":
                continue
            meta, body = self._parse_file(filepath)
            if meta.get("name", "").lower() == name.lower():
                return f"[Memory: {meta.get('name', '')} ({meta.get('type', '')})]\n\n{body}"

        # Try fuzzy match on filename
        slug = re.sub(r"[^a-z0-9_-]", "_", name.lower().strip())
        for filepath in self.dir.glob(f"*{slug}*.md"):
            if filepath.name == "MEMORY.md":
                continue
            meta, body = self._parse_file(filepath)
            return f"[Memory: {meta.get('name', '')} ({meta.get('type', '')})]\n\n{body}"

        return f"Error: Memory '{name}' not found"

    def search(self, query: str) -> str:
        """Search memories and episodes by keyword."""
        query_lower = query.lower()
        results = []

        # Search memory files
        for filepath in sorted(self.dir.glob("*.md")):
            if filepath.name == "MEMORY.md":
                continue
            meta, body = self._parse_file(filepath)
            name = meta.get("name", filepath.stem)
            desc = meta.get("description", "")
            mem_type = meta.get("type", "?")

            # Check if query matches name, description, or body
            searchable = f"{name} {desc} {body}".lower()
            if query_lower in searchable:
                preview = body[:150].replace("\n", " ")
                results.append(f"  [{mem_type}] {name}: {preview}...")

        # Search episodes
        episode_results = EPISODES.search(query)
        if episode_results:
            results.append("\n  --- Episodes ---")
            results.append(episode_results)

        if not results:
            return f"No memories found matching '{query}'"

        return "\n".join(results)

    def delete(self, name: str) -> str:
        """Delete a memory by name."""
        for filepath in self.dir.glob("*.md"):
            if filepath.name == "MEMORY.md":
                continue
            meta, _ = self._parse_file(filepath)
            if meta.get("name", "").lower() == name.lower():
                filepath.unlink()
                self._update_index()
                return f"Deleted memory '{name}'"

        # Try slug match
        slug = re.sub(r"[^a-z0-9_-]", "_", name.lower().strip())
        for filepath in self.dir.glob(f"*{slug}*.md"):
            if filepath.name == "MEMORY.md":
                continue
            filepath.unlink()
            self._update_index()
            return f"Deleted memory '{name}'"

        return f"Error: Memory '{name}' not found"

    def get_index(self) -> str:
        """Get the MEMORY.md index content (for system prompt injection)."""
        if MEMORY_INDEX.exists():
            text = MEMORY_INDEX.read_text()
            # Truncate to ~200 lines
            lines = text.splitlines()
            if len(lines) > 200:
                return "\n".join(lines[:200]) + "\n... (truncated)"
            return text
        return ""

    def stats(self) -> str:
        """Get memory statistics."""
        counts = {"user": 0, "feedback": 0, "project": 0, "reference": 0}
        total_size = 0

        for filepath in self.dir.glob("*.md"):
            if filepath.name == "MEMORY.md":
                continue
            meta, body = self._parse_file(filepath)
            mem_type = meta.get("type", "unknown")
            if mem_type in counts:
                counts[mem_type] += 1
            total_size += len(body)

        episode_count = len(list(EPISODES_DIR.glob("*.jsonl"))) if EPISODES_DIR.exists() else 0
        episode_entries = EPISODES.count()

        lines = [
            f"  Memories: {sum(counts.values())}",
        ]
        for t, c in counts.items():
            if c > 0:
                lines.append(f"    {t}: {c}")
        lines.append(f"  Episodes: {episode_entries} entries in {episode_count} file(s)")
        lines.append(f"  Total size: {total_size:,} chars")

        has_instructions = PROJECT_INSTRUCTIONS.exists()
        lines.append(f"  TINYCODE.md: {'found' if has_instructions else 'not found'}")

        return "\n".join(lines)

    def _update_index(self):
        """Rebuild MEMORY.md index from all memory files."""
        entries = []
        for filepath in sorted(self.dir.glob("*.md")):
            if filepath.name == "MEMORY.md":
                continue
            meta, _ = self._parse_file(filepath)
            name = meta.get("name", filepath.stem)
            desc = meta.get("description", "")
            mem_type = meta.get("type", "?")
            entries.append(f"- [{mem_type}] **{name}**: {desc} → `{filepath.name}`")

        index_content = "# Memory Index\n\n"
        if entries:
            index_content += "\n".join(entries) + "\n"
        else:
            index_content += "(no memories saved)\n"

        MEMORY_INDEX.write_text(index_content)

    @staticmethod
    def _parse_file(filepath: Path) -> tuple[dict, str]:
        """Parse a memory file with YAML frontmatter."""
        try:
            text = filepath.read_text()
        except Exception:
            return {}, ""

        match = re.match(r"^---\n(.*?)\n---\n(.*)", text, re.DOTALL)
        if not match:
            return {}, text

        meta = {}
        for line in match.group(1).strip().splitlines():
            if ":" in line:
                key, val = line.split(":", 1)
                meta[key.strip()] = val.strip()
        return meta, match.group(2).strip()


# ── EpisodeStore: Task history ────────────────────────────────


class EpisodeStore:
    """Auto-saved task summaries in JSONL files."""

    def __init__(self, episodes_dir: Path = EPISODES_DIR):
        self.dir = episodes_dir
        self.dir.mkdir(parents=True, exist_ok=True)

    def save(self, task: str, summary: str, files_changed: list[str] = None,
             tools_used: list[str] = None, rounds: int = 0):
        """Save a task episode."""
        today = datetime.now().strftime("%Y-%m-%d")
        filepath = self.dir / f"{today}.jsonl"

        episode = {
            "timestamp": datetime.now().isoformat(),
            "task": task,
            "summary": summary,
            "files_changed": files_changed or [],
            "tools_used": tools_used or [],
            "rounds": rounds,
        }

        with open(filepath, "a") as f:
            f.write(json.dumps(episode, ensure_ascii=False) + "\n")

    def search(self, query: str, limit: int = 5) -> str:
        """Search episodes by keyword."""
        query_lower = query.lower()
        matches = []

        for filepath in sorted(self.dir.glob("*.jsonl"), reverse=True):
            try:
                for line in filepath.read_text().strip().splitlines():
                    ep = json.loads(line)
                    searchable = f"{ep.get('task', '')} {ep.get('summary', '')}".lower()
                    if query_lower in searchable:
                        ts = ep.get("timestamp", "")[:16]
                        task = ep.get("task", "")[:60]
                        matches.append(f"  [{ts}] {task}")
                        if len(matches) >= limit:
                            break
            except Exception:
                continue
            if len(matches) >= limit:
                break

        return "\n".join(matches) if matches else ""

    def recent(self, limit: int = 3) -> str:
        """Get most recent episodes for context injection."""
        episodes = []
        for filepath in sorted(self.dir.glob("*.jsonl"), reverse=True):
            try:
                for line in reversed(filepath.read_text().strip().splitlines()):
                    ep = json.loads(line)
                    episodes.append(ep)
                    if len(episodes) >= limit:
                        break
            except Exception:
                continue
            if len(episodes) >= limit:
                break

        if not episodes:
            return ""

        lines = []
        for ep in episodes:
            ts = ep.get("timestamp", "")[:16]
            task = ep.get("task", "")
            summary = ep.get("summary", "")
            files = ", ".join(ep.get("files_changed", [])[:5])
            lines.append(f"- [{ts}] {task}")
            if summary:
                lines.append(f"  {summary[:200]}")
            if files:
                lines.append(f"  Files: {files}")
        return "\n".join(lines)

    def count(self) -> int:
        total = 0
        for filepath in self.dir.glob("*.jsonl"):
            try:
                total += len(filepath.read_text().strip().splitlines())
            except Exception:
                pass
        return total


# ── ContextBuilder: Assemble system prompt with memory ────────


class ContextBuilder:
    """Build enhanced system prompt with memory layers."""

    def __init__(self, memory: MemoryStore, episodes: EpisodeStore):
        self.memory = memory
        self.episodes = episodes

    def build_system_prompt(self, base_prompt: str) -> str:
        """Enhance the base system prompt with memory context."""
        sections = [base_prompt]

        # Layer 1: Project instructions (TINYCODE.md)
        instructions = self._load_project_instructions()
        if instructions:
            sections.append(
                f"\n[Project Instructions]\n{instructions}"
            )

        # Layer 2: Memory index (always loaded)
        index = self.memory.get_index()
        if index and "(no memories saved)" not in index:
            sections.append(
                f"\n[Memory Index]\n{index}\n"
                "Use memory_read to load full content when relevant. "
                "Use memory_save to store important information for future conversations."
            )

        # Layer 3: Recent episodes
        recent = self.episodes.recent(limit=3)
        if recent:
            sections.append(
                f"\n[Recent Tasks]\n{recent}"
            )

        # Memory instructions
        sections.append("""
[Memory System]
You have a persistent memory system. Use it proactively:
- memory_save: Save user preferences, project decisions, feedback, or reference info
  Types: user (who they are), feedback (how to work), project (what's happening), reference (where to find things)
- memory_read: Read a specific memory by name when you need its full content
- memory_search: Search memories and past tasks by keyword
- memory_delete: Remove outdated or incorrect memories
When the user corrects you or states a preference, save it. When starting a task, check relevant memories.""")

        return "\n".join(sections)

    def _load_project_instructions(self) -> str:
        """Load TINYCODE.md if it exists."""
        if PROJECT_INSTRUCTIONS.exists():
            try:
                text = PROJECT_INSTRUCTIONS.read_text()
                if len(text) > 10_000:
                    text = text[:10_000] + "\n... (truncated)"
                return text
            except Exception:
                pass
        return ""


# ── Episode auto-save helper ──────────────────────────────────


def auto_save_episode(messages: list[dict], provider=None):
    """Extract and save an episode from the conversation.
    Called after a meaningful agent loop completes."""
    # Count tool calls to determine if this was a meaningful interaction
    tool_calls = []
    files_changed = []
    tools_used = set()

    for msg in messages:
        if msg.get("role") == "tool":
            name = msg.get("name", "")
            tools_used.add(name)
            if name in ("write_file", "edit_file"):
                # Try to extract file path from the result
                content = msg.get("content", "")
                for part in content.split():
                    if "." in part and "/" in part or part.endswith((".py", ".js", ".ts", ".md")):
                        files_changed.append(part)

    # Only save if there were significant tool interactions
    if len(tools_used) < 2:
        return

    # Find the original user query
    user_query = ""
    for msg in messages:
        if msg["role"] == "user" and isinstance(msg.get("content"), str):
            user_query = msg["content"]
            break

    if not user_query:
        return

    # Find the last assistant text as summary
    summary = ""
    for msg in reversed(messages):
        if msg["role"] == "assistant" and msg.get("content"):
            summary = msg["content"][:300]
            break

    # Count rounds (assistant messages)
    rounds = sum(1 for m in messages if m["role"] == "assistant")

    EPISODES.save(
        task=user_query[:200],
        summary=summary,
        files_changed=list(set(files_changed))[:10],
        tools_used=sorted(tools_used)[:10],
        rounds=rounds,
    )


# ── Singletons ────────────────────────────────────────────────

MEMORY = MemoryStore()
EPISODES = EpisodeStore()
CONTEXT = ContextBuilder(MEMORY, EPISODES)


# ── Tool definitions ──────────────────────────────────────────

MEMORY_TOOL_DEFS = [
    {
        "name": "memory_save",
        "description": "Save information to persistent memory for future conversations. Use for user preferences, project decisions, feedback, or references.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Short name for this memory"},
                "description": {"type": "string", "description": "One-line description (used to judge relevance later)"},
                "type": {
                    "type": "string",
                    "enum": ["user", "feedback", "project", "reference"],
                    "description": "user=who they are, feedback=how to work, project=what's happening, reference=where to find things",
                },
                "content": {"type": "string", "description": "The memory content to save"},
            },
            "required": ["name", "description", "type", "content"],
        },
    },
    {
        "name": "memory_read",
        "description": "Read a specific memory's full content by name.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Memory name to read"},
            },
            "required": ["name"],
        },
    },
    {
        "name": "memory_search",
        "description": "Search memories and past task history by keyword.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "memory_delete",
        "description": "Delete an outdated or incorrect memory.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Memory name to delete"},
            },
            "required": ["name"],
        },
    },
]

MEMORY_TOOL_HANDLERS = {
    "memory_save": lambda **kw: MEMORY.save(kw["name"], kw["description"], kw["type"], kw["content"]),
    "memory_read": lambda **kw: MEMORY.read(kw["name"]),
    "memory_search": lambda **kw: MEMORY.search(kw["query"]),
    "memory_delete": lambda **kw: MEMORY.delete(kw["name"]),
}
