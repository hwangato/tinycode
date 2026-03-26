"""
Tavily Search: Web search and content extraction for the AI agent.

Provides two tools:
  - web_search: Search the web, returns AI-optimized results
  - web_extract: Extract content from a specific URL

Requires TAVILY_API_KEY env var. If not set, tools are not registered.
"""

import os
import json
import httpx

TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")
TAVILY_BASE = "https://api.tavily.com"


def web_search(query: str, max_results: int = 5, search_depth: str = "basic") -> str:
    """Search the web via Tavily API."""
    if not TAVILY_API_KEY:
        return "Error: TAVILY_API_KEY not configured"
    try:
        resp = httpx.post(
            f"{TAVILY_BASE}/search",
            json={
                "api_key": TAVILY_API_KEY,
                "query": query,
                "max_results": max_results,
                "search_depth": search_depth,
                "include_answer": True,
            },
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()

        lines = []
        # AI-generated answer
        if data.get("answer"):
            lines.append(f"Answer: {data['answer']}\n")

        # Individual results
        for i, r in enumerate(data.get("results", []), 1):
            title = r.get("title", "")
            url = r.get("url", "")
            content = r.get("content", "")
            lines.append(f"[{i}] {title}")
            lines.append(f"    {url}")
            if content:
                lines.append(f"    {content[:500]}")
            lines.append("")

        return "\n".join(lines).strip() if lines else "(no results)"
    except Exception as e:
        return f"Error: {e}"


def web_extract(url: str) -> str:
    """Extract content from a URL via Tavily Extract API."""
    if not TAVILY_API_KEY:
        return "Error: TAVILY_API_KEY not configured"
    try:
        resp = httpx.post(
            f"{TAVILY_BASE}/extract",
            json={
                "api_key": TAVILY_API_KEY,
                "urls": [url],
            },
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()

        results = data.get("results", [])
        if not results:
            return "(no content extracted)"

        content = results[0].get("raw_content", "") or results[0].get("text", "")
        return content[:50_000] if content else "(empty content)"
    except Exception as e:
        return f"Error: {e}"


# ── Tool definitions (only registered if API key is set) ──

SEARCH_TOOL_DEFS = [
    {
        "name": "web_search",
        "description": "Search the web and return results with AI-generated answer. Use for finding current information, documentation, solutions.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query"},
                "max_results": {"type": "integer", "description": "Max results (default 5)"},
                "search_depth": {
                    "type": "string",
                    "enum": ["basic", "advanced"],
                    "description": "Search depth (default basic)",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "web_extract",
        "description": "Extract and read the full content of a web page URL.",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "URL to extract content from"},
            },
            "required": ["url"],
        },
    },
]

SEARCH_TOOL_HANDLERS = {
    "web_search": lambda **kw: web_search(
        kw["query"], kw.get("max_results", 5), kw.get("search_depth", "basic")
    ),
    "web_extract": lambda **kw: web_extract(kw["url"]),
}


def is_available() -> bool:
    """Check if Tavily API key is configured."""
    return bool(TAVILY_API_KEY)
