"""Critic step: evaluate evidence sufficiency and identify knowledge gaps."""
import logging

from app.errors import LLMError
from app.model.research import CritiqueOut
from app.services import llm_client
from app.utils.budget import get_budget
from app.utils.prompt import render
from app.utils.text import domain_of, smart_truncate

log = logging.getLogger(__name__)


async def critique_evidence(
    query: str, brief: str, sub_questions: list[str], evidence: list[dict], depth: str, job_id: str
) -> tuple[list[str], dict]:
    """Evaluate evidence sufficiency and identify follow-up questions for gaps.

    Args:
        query: Original user research question.
        brief: Planner-generated research brief.
        sub_questions: Sub-questions investigated so far.
        evidence: Extracted evidence items collected so far.
        depth: Requested research depth (``quick`` or ``deep``).
        job_id: Current job identifier for budget and LLM accounting.

    Returns:
        Tuple of ``(pending_followup_questions, critique_dict)``.
    """
    budget = get_budget(job_id)
    source_count = len({item["url"] for item in evidence})
    log.info("Critic: %d findings from %d sources", len(evidence), source_count)

    if not evidence or budget.exhausted() or len(evidence) >= 8:
        return [], {}

    items = sorted(evidence, key=lambda item: item.get("credibility", 0), reverse=True)[:40]
    digest = "\n".join(
        f"- {domain_of(item['url'])}: {smart_truncate(item['claim'], 200)}" for item in items
    ) or "(no evidence found)"
    system = render(
        "critic",
        query=query,
        brief=brief,
        sub_questions="\n".join(f"- {question}" for question in sub_questions),
        digest=digest,
    )
    try:
        critique = await llm_client.complete_json(
            "strong", system, "Review the evidence.", CritiqueOut, job_id=job_id, max_tokens=700
        )
    except LLMError as error:
        log.warning("Critic failed (%s); continuing without critique", error.detail)
        budget.record_error(error)
        return [], {}

    follow_ups = [question.strip() for question in critique.follow_up_questions if question.strip()][:2]
    can_loop = (
        depth == "deep"
        and len(evidence) < 8
        and not critique.sufficient
        and follow_ups
        and not budget.exhausted()
    )
    pending = follow_ups if can_loop else []
    if pending:
        log.info("Critic found gaps; researching %d follow-up question(s)", len(pending))
    return pending, critique.model_dump()
