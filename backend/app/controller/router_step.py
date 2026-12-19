"""Router step: classify user intent and research depth."""
import logging

from app.database import mongo
from app.errors import LLMError
from app.model.research import RouterOut
from app.services import llm_client
from app.utils.prompt import render

log = logging.getLogger(__name__)


async def determine_intent(phone: str, query: str, job_id: str, skip_clarify: bool) -> tuple[str, str, str]:
    """Determine user intent, research depth, and an optional clarifying question.

    Args:
        phone: Sender's phone number used to load conversation context.
        query: User's incoming message or clarified query text.
        job_id: Current job identifier for LLM budget tracking.
        skip_clarify: Whether to disallow returning a ``clarify`` intent.

    Returns:
        Tuple of ``(intent, depth, clarifying_question)``.
    """
    conversation = await mongo.get_conversation(phone)
    has_previous_report = bool(conversation.get("last_report_id"))
    last_report_summary = (
        f'"{conversation.get("last_report_title", "")}" (original request: {conversation.get("last_query", "")})'
        if has_previous_report else "none"
    )
    system = render("router", last_report=last_report_summary, skip_clarify=str(skip_clarify).lower())
    try:
        router_output = await llm_client.complete_json(
            "fast", system, query, RouterOut, job_id=job_id, max_tokens=400
        )
    except LLMError as error:
        log.warning("Router failed (%s); defaulting to deep research", error.detail)
        router_output = RouterOut(intent="research", depth="deep")

    intent = router_output.intent
    if intent == "followup" and not has_previous_report:
        intent = "research"
    if intent == "clarify" and (skip_clarify or not router_output.clarifying_question.strip()):
        intent = "research"

    log.info("Routed: intent=%s depth=%s", intent, router_output.depth)
    return intent, router_output.depth, router_output.clarifying_question.strip()
