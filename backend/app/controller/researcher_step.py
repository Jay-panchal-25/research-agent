"""Researcher step: parallel autonomous search, fetch, indexing, and claim extraction."""
import asyncio
import logging

from app.config import settings
from app.errors import EmbeddingError, FetchError, LLMError, classify
from app.model.research import Action, ExtractOut
from app.services import llm_client
from app.services.tools.academic import academic_search
from app.services.tools.fetch_page import fetch
from app.services.tools.retrieve import index_page, retrieve
from app.services.tools.web_search import web_search
from app.utils.budget import get_budget
from app.utils.prompt import render
from app.utils.text import credibility, norm, quote_in_text, smart_truncate, wrap_untrusted

log = logging.getLogger(__name__)


def format_search_results(kind: str, query: str, rows: list[dict]) -> str:
    """Format search results into a concise history entry for the researcher loop.

    Args:
        kind: Search tool name (``search`` or ``academic``).
        query: Search query string executed.
        rows: Result dictionaries returned by the search tool.

    Returns:
        Formatted multi-line summary string.
    """
    if not rows:
        return f"{kind.upper()} '{query}': no results."
    lines = [f"{kind.upper()} '{query}' results:"]
    for row in rows[:8]:
        lines.append(f"- {smart_truncate(row['title'], 90)} | {row['url']} | {smart_truncate(row['snippet'], 140)}")
    return "\n".join(lines)


async def read_pages(
    urls: list[str], seen: dict, read_urls: set, budget, report_id: str, user_id: str
) -> str:
    """Fetch and index a batch of URLs concurrently, falling back to abstracts on fetch error.

    Args:
        urls: Candidate URLs to download and index.
        seen: Search result metadata keyed by URL.
        read_urls: Mutable set tracking URLs already attempted in this sub-question.
        budget: Active job ``Budget`` tracker.
        report_id: Unique identifier of the report being researched.
        user_id: User identifier associated with the indexed chunks.

    Returns:
        Newline-joined status summary for each URL.
    """
    async def read_one(url: str) -> str:
        if not budget.take_fetch():
            return f"SKIPPED {url}: page-fetch budget used up"
        read_urls.add(url)
        meta = seen.get(url, {})
        try:
            page = await fetch(url)
            title, text = page["title"], page["text"]
        except FetchError as error:
            abstract = meta.get("abstract") or ""
            if len(abstract) < 200:
                return f"FAILED {url}: {error.detail}"
            log.info("Fetch failed (%s); indexing the abstract instead: %s", error.detail, url)
            title, text = meta.get("title") or url, abstract
        chunk_count = await index_page(report_id, user_id, url, title, text)
        return f"READ {url} -> '{smart_truncate(title, 80)}' ({chunk_count} chunks indexed)"

    results = await asyncio.gather(*(read_one(url) for url in urls), return_exceptions=True)
    lines = []
    for url, result in zip(urls, results):
        if isinstance(result, BaseException):
            if isinstance(result, asyncio.CancelledError):
                raise result
            log.warning("Reading %s failed: %s", url, repr(result)[:200])
            if isinstance(result, (EmbeddingError, LLMError)):
                budget.record_error(result)
            lines.append(f"FAILED {url}: {type(result).__name__}")
        else:
            lines.append(result)
    return "\n".join(lines)


async def research_sub_question(
    phone: str, report_id: str, question: str, job_id: str
) -> list[dict]:
    """Search, fetch, index, and extract quote-grounded claims for one sub-question.

    Args:
        phone: User's phone number associated with indexed chunks.
        report_id: Unique identifier of the report being researched.
        question: Focused sub-question to investigate.
        job_id: Current job identifier for budget and LLM accounting.

    Returns:
        List of extracted evidence dictionaries grounded in verbatim quotes.
    """
    budget = get_budget(job_id)
    seen: dict[str, dict] = {}
    read_urls: set[str] = set()
    history: list[str] = []

    for step in range(settings.researcher_max_steps):
        if budget.exhausted():
            log.info("Budget exhausted; stopping research for %r", question[:60])
            break
        system = render(
            "researcher_step",
            question=question,
            steps_left=settings.researcher_max_steps - step,
            history="\n".join(history[-6:]) or "(nothing yet)",
        )
        try:
            action = await llm_client.complete_json(
                "fast", system, "Choose the next action.", Action, job_id=job_id, max_tokens=300
            )
        except LLMError as error:
            log.warning("Action step failed for %r: %s", question[:60], error.detail)
            budget.record_error(error)
            break

        detail = action.query[:60] if action.query else ",".join(action.urls)[:100]
        log.info("Step %d for %r -> %s %s", step + 1, question[:40], action.action, detail)

        if action.action == "finish":
            break
        if action.action in ("search", "academic"):
            if not action.query.strip():
                history.append("Invalid action: empty query.")
                continue
            if not budget.take_search():
                history.append("Search budget used up.")
                break
            search_fn = web_search if action.action == "search" else academic_search
            try:
                rows = await search_fn(action.query)
            except Exception as error:  # noqa: BLE001
                log.warning("%s failed: %s", action.action, str(error)[:150])
                rows = []
            for row in rows:
                seen.setdefault(row["url"], row)
            history.append(format_search_results(action.action, action.query, rows))
        elif action.action == "read":
            urls = [url for url in dict.fromkeys(action.urls) if url in seen and url not in read_urls][:3]
            if not urls:
                history.append("Invalid action: read only URLs shown in earlier results that are not read yet.")
                continue
            result = await read_pages(urls, seen, read_urls, budget, report_id, phone)
            history.append(result)

    # Safety net: if model never read anything, auto-read top 2 results
    if not read_urls and seen and not budget.exhausted():
        log.info("No pages read by agent; auto-reading top results for %r", question[:60])
        await read_pages(list(seen)[:2], seen, read_urls, budget, report_id, phone)

    chunks = (await retrieve(report_id, question))[:5]
    if not chunks:
        log.info("No indexed material for %r", question[:60])
        return []

    passages = "\n\n".join(
        wrap_untrusted(index + 1, chunk.get("url", ""), smart_truncate(chunk.get("text", ""), 1000))
        for index, chunk in enumerate(chunks)
    )
    if len(passages) > 5000:
        passages = smart_truncate(passages, 5000)

    try:
        extract_output = await llm_client.complete_json(
            "main", render("extractor", question=question), passages, ExtractOut, job_id=job_id, max_tokens=700
        )
    except LLMError as error:
        log.warning("Extraction failed for %r: %s", question[:60], error.detail)
        budget.record_error(error)
        return []

    evidence: list[dict] = []
    dropped = 0
    seen_quotes: set[str] = set()
    for item in extract_output.items[:8]:
        if not 1 <= item.source <= len(chunks):
            dropped += 1
            continue
        chunk = chunks[item.source - 1]
        if not quote_in_text(item.quote, chunk.get("text", "")):
            dropped += 1
            continue
        key = norm(item.quote)
        if key in seen_quotes:
            continue
        seen_quotes.add(key)
        evidence.append({
            "claim": item.claim.strip(),
            "quote": item.quote.strip(),
            "url": chunk.get("url", ""),
            "title": chunk.get("title", "") or chunk.get("url", ""),
            "sub_question": question,
            "report_id": report_id,
            "credibility": credibility(chunk.get("url", "")),
        })

    log.info("Extracted %d evidence items for %r (%d rejected)", len(evidence), question[:50], dropped)
    return evidence


async def run_parallel_research(
    questions: list[str], phone: str, report_id: str, job_id: str
) -> list[dict]:
    """Research all sub-questions concurrently using ``asyncio.gather``.

    Args:
        questions: List of sub-questions to investigate in parallel.
        phone: User's phone number associated with indexed chunks.
        report_id: Unique identifier of the report being researched.
        job_id: Current job identifier for budget and LLM accounting.

    Returns:
        Combined list of evidence dictionaries gathered across all workers.
    """
    async def safe_worker(question: str) -> list[dict]:
        try:
            return await research_sub_question(phone, report_id, question, job_id)
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001
            classified_error = classify(error)
            log.error(
                "Researcher worker failed for %r [%s]: %s",
                question[:60],
                classified_error.code,
                classified_error.detail,
            )
            get_budget(job_id).record_error(error)
            return []

    results = await asyncio.gather(*(safe_worker(question) for question in questions))
    all_evidence = []
    for result in results:
        all_evidence.extend(result)
    return all_evidence
