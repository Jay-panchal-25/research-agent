import asyncio
import logging
import re
import xml.etree.ElementTree as ET

import httpx

from app.config import settings
from app.utils.text import smart_truncate

log = logging.getLogger(__name__)
HEADERS = {"User-Agent": "ResearchAgent/1.0 (academic search)"}


async def _arxiv(client: httpx.AsyncClient, query: str, limit: int) -> list[dict]:
    terms = " AND ".join(f"all:{word}" for word in re.findall(r"\w+", query)[:8])
    response = await client.get(
        "https://export.arxiv.org/api/query",
        params={"search_query": terms, "max_results": limit, "sortBy": "relevance"},
    )
    response.raise_for_status()
    namespaces = {"a": "http://www.w3.org/2005/Atom"}
    results = []
    for entry in ET.fromstring(response.content).findall("a:entry", namespaces):
        title = " ".join((entry.findtext("a:title", "", namespaces)).split())
        abstract = " ".join((entry.findtext("a:summary", "", namespaces)).split())
        page_url = entry.findtext("a:id", "", namespaces)
        pdf_url = next(
            (link.get("href") for link in entry.findall("a:link", namespaces) if link.get("title") == "pdf"),
            None,
        )
        results.append({
            "title": title,
            "url": pdf_url or page_url,
            "snippet": f"[arXiv] {smart_truncate(abstract, 250)}",
            "abstract": abstract,
        })
    return results


async def _semantic_scholar(client: httpx.AsyncClient, query: str, limit: int) -> list[dict]:
    response = await client.get(
        "https://api.semanticscholar.org/graph/v1/paper/search",
        params={"query": query, "limit": limit, "fields": "title,abstract,url,year,openAccessPdf"},
    )
    if response.status_code == 429:
        return []
    response.raise_for_status()
    results = []
    for paper in response.json().get("data", []):
        url = (paper.get("openAccessPdf") or {}).get("url") or paper.get("url")
        if not url or not paper.get("title"):
            continue
        abstract = paper.get("abstract") or ""
        results.append({
            "title": paper["title"],
            "url": url,
            "snippet": f"[SemanticScholar {paper.get('year')}] {smart_truncate(abstract, 250)}",
            "abstract": abstract,
        })
    return results


def _rebuild_abstract(inverted_index: dict | None) -> str:
    if not inverted_index:
        return ""
    positions = {index: word for word, indices in inverted_index.items() for index in indices}
    return " ".join(positions[index] for index in sorted(positions))


async def _openalex(client: httpx.AsyncClient, query: str, limit: int) -> list[dict]:
    params = {
        "search": query,
        "per-page": limit,
        "select": "id,title,publication_year,abstract_inverted_index,open_access,doi",
    }
    if settings.openalex_email:
        params["mailto"] = settings.openalex_email
    response = await client.get("https://api.openalex.org/works", params=params)
    response.raise_for_status()
    results = []
    for work in response.json().get("results", []):
        url = (work.get("open_access") or {}).get("oa_url") or work.get("doi") or work.get("id")
        if not url or not work.get("title"):
            continue
        abstract = _rebuild_abstract(work.get("abstract_inverted_index"))
        results.append({
            "title": work["title"],
            "url": url,
            "snippet": f"[OpenAlex {work.get('publication_year')}] {smart_truncate(abstract, 250)}",
            "abstract": abstract,
        })
    return results


async def academic_search(query: str, limit: int = 4) -> list[dict]:
    """Search arXiv, Semantic Scholar, and OpenAlex in parallel, ignoring individual source failures.

    Args:
        query: Search query string.
        limit: Maximum number of results to request per source.

    Returns:
        Deduplicated list of paper metadata dictionaries with ``title``, ``url``, ``snippet``, and ``abstract``.
    """
    async with httpx.AsyncClient(timeout=15, headers=HEADERS) as client:
        results = await asyncio.gather(
            _arxiv(client, query, limit),
            _semantic_scholar(client, query, limit),
            _openalex(client, query, limit),
            return_exceptions=True,
        )
    merged, seen = [], set()
    for result in results:
        if isinstance(result, Exception):
            log.warning("academic source failed: %s", str(result)[:120])
            continue
        for item in result:
            key = re.sub(r"\W+", "", item["title"].lower())
            if key and key not in seen:
                seen.add(key)
                merged.append(item)
    return merged
