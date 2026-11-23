import logging
import time

from tavily import TavilyClient
from app.core.config import settings

logger = logging.getLogger(__name__)

# Reuse the client instead of creating it for every search.
_tavily_client = (
    TavilyClient(api_key=settings.tavily_api_key)
    if settings.tavily_api_key
    else None
)


def search_market(query: str):

    if not _tavily_client:
        logger.warning("Tavily API key is missing")
        return "", []

    start = time.perf_counter()

    try:
        result = _tavily_client.search(
            query=query,
            search_depth="basic",
            max_results=3
        )

        items = result.get("results", [])

        context = "\n".join(
            f"Source: {x.get('url')}\n"
            f"Title: {x.get('title')}\n"
            f"Content: {x.get('content', '')}"
            for x in items
        )

        sources = [
            {
                "title": x.get("title"),
                "url": x.get("url"),
                "content": x.get("content", "")[:500]
            }
            for x in items
        ]
    
        logger.info(
            "Market search completed in %.2f seconds. Results: %d",
            time.perf_counter() - start,
            len(items)
        )

        return context, sources

    except Exception:
        logger.exception("Market search failed")
        return "Market search unavailable.", []