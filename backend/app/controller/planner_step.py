"""Planner step: decompose a research query into focused sub-questions."""
import logging

from app.config import settings
from app.model.research import PlanOut
from app.services import llm_client, whatsapp_client
from app.utils.prompt import render

log = logging.getLogger(__name__)


async def plan_sub_questions(query: str, depth: str, job_id: str, phone: str) -> tuple[str, list[str]]:
    """Break a research query into focused sub-questions and notify the user.

    Args:
        query: User's research question.
        depth: Requested research depth (``quick`` or ``deep``).
        job_id: Current job identifier for LLM budget tracking.
        phone: Recipient phone number for sending progress notifications.

    Returns:
        Tuple of ``(research_brief, sub_questions)``.
    """
    system = render("planner", depth=depth, max_q=settings.max_sub_questions)
    plan = await llm_client.complete_json(
        "strong", system, query, PlanOut, job_id=job_id, max_tokens=600
    )
    limit = 2 if depth == "quick" else settings.max_sub_questions
    questions = list(dict.fromkeys(question.strip() for question in plan.sub_questions if question.strip()))[:limit]
    if not questions:
        questions = [query]

    log.info("Planned %d sub-questions (depth=%s)", len(questions), depth)
    if not phone.startswith("web:"):
        if depth == "deep":
            await whatsapp_client.notify(
                phone,
                "🔎 On it! Researching across web articles, docs, and papers for you. This will take about a minute... ⏳",
            )
        else:
            await whatsapp_client.notify(phone, "⚡ Looking that up for you right now...")

    return plan.brief, questions
