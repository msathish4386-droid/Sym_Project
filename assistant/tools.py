"""
Optional web search (Tavily), offered only when the policy documents had no answer.

Results are returned as links, never merged into a policy answer, and the UI labels
them as "not from school policy" so they cannot be mistaken for an official answer.
"""
import logging

import requests
from django.conf import settings

logger = logging.getLogger("suchitra")


class ToolError(Exception):
    pass


def web_search_enabled() -> bool:
    return bool(settings.TAVILY_API_KEY)


def web_search(query: str, max_results: int = 5) -> list[dict]:
    if not web_search_enabled():
        raise ToolError("Web search is not configured.")
    try:
        response = requests.post(
            "https://api.tavily.com/search",
            json={"query": query[:400], "max_results": max_results, "search_depth": "basic"},
            headers={"Authorization": f"Bearer {settings.TAVILY_API_KEY}"},
            timeout=15,
        )
        response.raise_for_status()
        results = response.json().get("results", [])
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Web search failed: %s", exc.__class__.__name__)
        raise ToolError("Web search is unavailable right now.") from exc
    return [
        {"title": str(r.get("title", ""))[:200], "url": str(r.get("url", "")), "snippet": str(r.get("content", ""))[:300]}
        for r in results
        if str(r.get("url", "")).startswith(("https://", "http://"))
    ]
