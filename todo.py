"""
s03 - TodoWrite: In-memory task planning with nag reminder.
Prevents multi-step drift by tracking visible progress.
"""

import json


class TodoManager:
    """Maintains a flat task list with pending/in_progress/completed states."""

    def __init__(self):
        self.items: list[dict] = []

    def update(self, items: list[dict]) -> str:
        """Replace the full todo list. Only one task may be in_progress."""
        validated = []
        in_progress_count = 0
        for item in items:
            status = item.get("status", "pending")
            if status not in ("pending", "in_progress", "completed"):
                status = "pending"
            if status == "in_progress":
                in_progress_count += 1
            validated.append({
                "id": item.get("id", str(len(validated))),
                "text": item.get("text", ""),
                "status": status,
            })
        if in_progress_count > 1:
            raise ValueError("Only one task can be in_progress at a time")
        self.items = validated
        return self.render()

    def render(self) -> str:
        if not self.items:
            return "(no todos)"
        lines = []
        for item in self.items:
            marker = {
                "pending": "[ ]",
                "in_progress": "[>]",
                "completed": "[x]",
            }.get(item["status"], "[?]")
            lines.append(f"{marker} {item['id']}: {item['text']}")
        return "\n".join(lines)


# ── Singleton ──
TODO = TodoManager()

# ── Tool definition ──
TODO_TOOL_DEFS = [
    {
        "name": "todo",
        "description": "Update your todo list to track progress. Send the full list each time. Only one item may be in_progress.",
        "parameters": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "text": {"type": "string"},
                            "status": {
                                "type": "string",
                                "enum": ["pending", "in_progress", "completed"],
                            },
                        },
                        "required": ["id", "text", "status"],
                    },
                },
            },
            "required": ["items"],
        },
    },
]

TODO_TOOL_HANDLERS = {
    "todo": lambda **kw: TODO.update(kw["items"]),
}
