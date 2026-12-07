"""Verifier step: batch-verify extracted claims against verbatim source quotes."""
import logging

from app.database import mongo
from app.errors import LLMError
from app.model.research import VerifyOut
from app.services import llm_client
from app.utils.budget import get_budget
from app.utils.prompt import render
from app.utils.text import norm

log = logging.getLogger(__name__)


async def verify_claims(evidence: list[dict], job_id: str) -> list[dict]:
    """Verify each claim against its verbatim source quote using the LLM.

    Args:
        evidence: List of extracted claim dictionaries with ``claim``, ``quote``, and ``url``.
        job_id: Current job identifier for budget and LLM accounting.

    Returns:
        Deduplicated evidence items that passed verification (not marked ``"no"``),
        sorted by source credibility.
    """
    budget = get_budget(job_id)
    items, seen = [], set()
    for item in evidence:
        key = (item["url"], norm(item["quote"]))
        if key not in seen:
            seen.add(key)
            items.append(item)
    if not items:
        return []

    # Prioritize top high-credibility claims
    items = sorted(items, key=lambda item: item.get("credibility", 0), reverse=True)[:18]
    system = render("verifier")
    verified: list[dict] = []
    rejected = 0
    batch_size = 12

    for start in range(0, len(items), batch_size):
        batch = items[start : start + batch_size]
        verdicts: dict[int, str] = {}
        if not budget.exhausted():
            text = "\n".join(
                f"{index}. CLAIM: {item['claim']}\n   QUOTE: {item['quote']}"
                for index, item in enumerate(batch)
            )
            try:
                verify_output = await llm_client.complete_json(
                    "main", system, text, VerifyOut, job_id=job_id, max_tokens=600
                )
                verdicts = {verdict_item.id: verdict_item.verdict for verdict_item in verify_output.verdicts}
            except LLMError as error:
                log.warning("Verifier batch failed (%s); keeping quote-checked claims unverified", error.detail)
                budget.record_error(error)
        for index, item in enumerate(batch):
            verdict = verdicts.get(index, "unchecked")
            if verdict == "no":
                rejected += 1
                continue
            verified.append({**item, "verified": verdict})

    verified.sort(key=lambda item: item.get("credibility", 0), reverse=True)
    log.info("Verifier: kept %d, rejected %d of %d", len(verified), rejected, len(items))
    try:
        await mongo.save_evidence(verified)
    except Exception:  # noqa: BLE001
        log.exception("Could not save evidence to MongoDB")
    return verified
