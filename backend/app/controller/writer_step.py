"""Writer step: synthesize verified evidence into a cited report and WhatsApp summary."""
import logging
from collections.abc import Awaitable, Callable

from app.config import settings
from app.errors import LLMError
from app.services import llm_client
from app.utils.budget import get_budget
from app.utils.prompt import render
from app.utils.text import (
    clean_whatsapp_text,
    domain_of,
    extract_title,
    finalize_citations,
    references_md,
    smart_truncate,
)

log = logging.getLogger(__name__)

NO_EVIDENCE = (
    "🤔 I searched across multiple web and academic sources, but couldn't find solid, "
    "verifiable evidence to answer that specific question. "
    "Could you try rephrasing it or adding a bit more detail?"
)


async def write_report(
    query: str,
    brief: str,
    verified: list[dict],
    critique: dict,
    depth: str,
    job_id: str,
    on_token: Callable[[str], Awaitable[None]] | None = None,
) -> dict:
    """Write the cited markdown report and prepare the WhatsApp summary reply.

    Args:
        query: Original user research question.
        brief: Planner-generated research brief.
        verified: Verified evidence dictionaries to cite in the report.
        critique: Critic output dictionary containing gaps and contradictions.
        depth: Requested research depth (``quick`` or ``deep``).
        job_id: Current job identifier for budget and LLM accounting.

    Returns:
        Dictionary containing ``reply``, ``report``, ``sources``, ``title``, and ``send_pdf``.
    """
    budget = get_budget(job_id)
    if not verified:
        log.warning("No verified evidence found for query; returning polite fallback response")
        return {"reply": NO_EVIDENCE, "send_pdf": False}

    verified = verified[: settings.writer_max_evidence]
    order: dict[str, int] = {}
    sources: list[dict] = []
    for item in verified:
        if item["url"] not in order:
            order[item["url"]] = len(order) + 1
            sources.append({
                "n": order[item["url"]],
                "url": item["url"],
                "title": smart_truncate(item.get("title") or domain_of(item["url"]), 140),
            })

    evidence_block = "\n".join(
        f"[{order[item['url']]}] ({item.get('verified', 'unchecked')}) {item['claim']} - quote: \"{smart_truncate(item['quote'], 220)}\""
        for item in verified
    )

    limits = []
    if budget.degraded:
        limits.append("research was cut short (" + ", ".join(budget.reasons) + ")")
    limits += [f"gap: {gap}" for gap in critique.get("gaps", [])[:3]]
    if any(item.get("verified") in ("partial", "unchecked") for item in verified):
        limits.append("some claims are only partly supported or could not be fully checked")
    limitations = "; ".join(limits) or "sources are web pages and papers that were not independently reviewed"
    contradictions = "; ".join(critique.get("contradictions", [])[:3]) or "none identified"

    if depth == "quick":
        structure = 'Start with "# <short title>", then a direct answer in 1-3 short paragraphs. No other sections.'
        length = "100-250 words"
    else:
        structure = (
            'Structure: "# <title>", "## Executive summary" (4-6 sentences), 2-5 thematic "##" sections, '
            '"## Contradictions and caveats" (only if any), "## Limitations".'
        )
        length = "600-1200 words"

    system = render(
        "writer",
        query=query,
        brief=brief,
        structure=structure,
        contradictions=contradictions,
        limitations=limitations,
        length=length,
        evidence=evidence_block,
    )
    if on_token is not None:
        parts: list[str] = []
        async for delta in llm_client.stream("strong", system, "Write the report.", max_tokens=3000, job_id=job_id):
            parts.append(delta)
            await on_token(delta)
        report = "".join(parts)
    else:
        report = await llm_client.complete("strong", system, "Write the report.", max_tokens=3000, job_id=job_id)
    report = report.strip()
    if not report:
        raise LLMError("writer returned an empty report")

    report, references = finalize_citations(report, sources)
    report_markdown = f"{report}\n\n## References\n{references_md(references)}"
    title = extract_title(report_markdown, query)
    log.info("Report written: %d chars, %d sources", len(report_markdown), len(references))

    if depth == "quick":
        return {
            "reply": clean_whatsapp_text(report_markdown, max_chars=1200),
            "report": report_markdown,
            "sources": references,
            "title": title,
            "send_pdf": False,
        }

    try:
        summary = await llm_client.complete("fast", render("summary"), smart_truncate(report, 6000), max_tokens=800, job_id=job_id)
        summary = summary.strip()
    except LLMError as error:
        log.warning("Summary generation failed (%s); using report opening", error.detail)
        budget.record_error(error)
        summary = ""

    if not summary:
        summary = clean_whatsapp_text(report, max_chars=900) + "\n\n📄 _Full cited report attached as PDF._"
    else:
        summary = clean_whatsapp_text(summary, max_chars=1400)

    return {
        "reply": summary,
        "report": report_markdown,
        "sources": references,
        "title": title,
        "send_pdf": True,
    }
