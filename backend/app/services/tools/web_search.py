import asyncio
import logging

from app.utils.cache import TTLCache
from app.utils.text import smart_truncate

log = logging.getLogger(__name__)
_cache = TTLCache(ttl=3600)
_semaphore = asyncio.Semaphore(1)  # serialize searches to avoid triggering DuckDuckGo / backend rate limits


async def web_search(query: str, max_results: int = 8) -> list[dict]:
    """Run a cached DuckDuckGo web search, returning empty results on error.

    Args:
        query: Search query string.
        max_results: Maximum number of search hits to request.

    Returns:
        List of result dictionaries with ``title``, ``url``, and ``snippet`` keys.
    """
    key = query.strip().lower()
    cached = _cache.get(key)
    if cached is not None:
        return cached

    def _run_search(search_text: str):
        from ddgs import DDGS
        return list(DDGS(timeout=10).text(search_text, max_results=max_results))

    search_query = query
    words = query.strip().split()
    if len(words) > 6:
        search_query = " ".join(words[:6])

    rows = []
    queries_to_try = [search_query]
    if len(words) > 4 and search_query != " ".join(words[:4]):
        queries_to_try.append(" ".join(words[:4]))

    async with _semaphore:
        for attempt, candidate_query in enumerate(queries_to_try):
            try:
                rows = await asyncio.to_thread(_run_search, candidate_query)
                await asyncio.sleep(0.4)
                if rows:
                    break
            except Exception as error:  # noqa: BLE001
                if attempt < len(queries_to_try) - 1:
                    await asyncio.sleep(0.5)
                else:
                    log.warning("web_search failed for %r: %s", candidate_query, str(error)[:150])
    results = [
        {
            "title": row.get("title", "") or row.get("href", ""),
            "url": row["href"],
            "snippet": smart_truncate(row.get("body") or "", 300),
        }
        for row in rows if row.get("href")
    ]
    _cache.set(key, results)
    return results
