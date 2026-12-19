"""Pure async Python Research Pipeline orchestrator.

Router -> Planner -> Parallel Researchers (asyncio.gather) -> Critic -> Verifier -> Writer -> Deliver.
"""
import asyncio
import logging
import re
import uuid
from datetime import datetime, timezone

from app.config import settings
from app.controller.critic_step import critique_evidence
from app.controller.planner_step import plan_sub_questions
from app.controller.researcher_step import run_parallel_research
from app.controller.router_step import determine_intent
from app.controller.verifier_step import verify_claims
from app.controller.writer_step import write_report
from app.database import mongo
from app.errors import AppError, WhatsAppError, classify
from app.logging_config import job_ctx, mask
from app.services import llm_client, whatsapp_client
from app.services.tools.retrieve import retrieve
from app.utils.budget import drop_budget, get_budget
from app.utils.prompt import render
from app.utils.report import markdown_to_pdf_bytes
from app.utils.text import domain_of, smart_truncate, wrap_untrusted

log = logging.getLogger(__name__)

PENDING_TTL_MIN = 30
NO_REPORT = (
    "💡 I don't have a recent research report in this conversation to refer to. "
    "Send me any research question first, and I'll create a cited report for you!"
)
HELP = (
    "👋 *Hi there! I'm your AI Deep Research Assistant.*\n\n"
    "Send me any topic or question, and I will:\n"
    "• 🔍 Research across current web articles and academic papers\n"
    "• 🛡️ Verify claims against verbatim source quotes\n"
    "• 📊 Send you an executive summary and a cited PDF report!\n\n"
    "💡 *Try asking:*\n"
    '• "Compare RAG vs Fine-tuning for medical domain LLMs"\n'
    '• "What is the state of solid-state batteries in 2026?"\n\n'
    "💬 _After you get a report, feel free to ask follow-up questions about it!_\n\n"
    "⚙️ *Commands:*\n"
    "• /help - Show this message\n"
    "• /reset - Forget the last report and start fresh"
)


def _age_minutes(timestamp: datetime) -> float:
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - timestamp).total_seconds() / 60


async def _chat_step(query: str, job_id: str) -> dict:
    now_str = datetime.now(timezone.utc).astimezone().strftime("%A, %B %d, %Y (%Y-%m-%d)")
    system = render("chat") + f"\n\nCurrent local date: {now_str}."
    reply = await llm_client.complete("fast", system, query, max_tokens=300, job_id=job_id)
    return {"reply": reply.strip() or "Hi! Send me a research question."}


async def _followup_step(phone: str, query: str, job_id: str) -> dict:
    conversation = await mongo.get_conversation(phone)
    report_id = conversation.get("last_report_id")
    report = await mongo.get_report(report_id) if report_id else None
    if not report:
        return {"reply": NO_REPORT}

    chunks: list[dict] = []
    try:
        chunks = await retrieve(report_id, query, 6)
    except Exception as error:  # noqa: BLE001
        log.warning("Follow-up retrieval failed (%s); answering from the report text only", str(error)[:150])

    passages = "\n\n".join(
        wrap_untrusted(index + 1, chunk.get("url", ""), chunk.get("text", ""))
        for index, chunk in enumerate(chunks)
    )
    system = render(
        "followup",
        query=report.get("query", ""),
        report=smart_truncate(report.get("report_markdown", ""), 3500),
    )
    user = f"{passages}\n\nQuestion: {query}" if passages else f"Question: {query}"
    answer = (await llm_client.complete("main", system, user, max_tokens=700, job_id=job_id)).strip()

    cited = sorted({int(num) for num in re.findall(r"\[(\d{1,2})\]", answer) if 1 <= int(num) <= len(chunks)})
    if cited:
        answer += "\n\nSources:\n" + "\n".join(
            f"[{num}] {domain_of(chunks[num - 1].get('url', ''))} - {chunks[num - 1].get('url', '')}"
            for num in cited
        )
    return {"reply": answer}


async def run_research_pipeline(phone: str, text: str, message_id: str) -> None:
    """Execute the end-to-end research pipeline for a single incoming user message.

    Args:
        phone: Sender's phone number.
        text: Stripped incoming message text.
        message_id: Unique WhatsApp message ID used as the job and budget identifier.
    """
    conversation = await mongo.get_conversation(phone)
    query, skip_clarify, used_pending = text, False, False
    pending = conversation.get("pending_query")
    if pending:
        if _age_minutes(conversation.get("pending_at", datetime.now(timezone.utc))) <= PENDING_TTL_MIN:
            query = f"{pending}\n\nUser's clarification: {text}"
            skip_clarify, used_pending = True, True
        else:
            log.info("Ignoring stale pending question")

    report_id = uuid.uuid4().hex
    get_budget(message_id)

    # 1. Router
    intent, depth, clarifying_question = await determine_intent(phone, query, message_id, skip_clarify)

    if intent == "chat":
        await deliver_result(phone, query, report_id, await _chat_step(query, message_id))
        return
    if intent == "clarify":
        await deliver_result(phone, query, report_id, {"reply": clarifying_question, "needs_clarification": True})
        return
    if intent == "followup":
        await deliver_result(phone, query, report_id, await _followup_step(phone, query, message_id))
        return

    # Intent is research: check rate limits and acquire single-job lock
    if not await mongo.check_and_incr_usage(phone, settings.max_messages_per_day):
        log.warning("Daily limit reached for %s", mask(phone))
        await whatsapp_client.send_text(
            phone, f"Daily limit of {settings.max_messages_per_day} messages reached. Try again tomorrow."
        )
        return

    if not await mongo.try_start_job(phone, message_id):
        log.info("User %s already has an active research job", mask(phone))
        await whatsapp_client.send_text(
            phone, "⏳ I'm currently working on your research report. Give me just a minute to finish it up for you!"
        )
        return

    try:
        # 2. Planner
        brief, sub_questions = await plan_sub_questions(query, depth, message_id, phone)

        # 3. Parallel Researchers
        evidence = await run_parallel_research(sub_questions, phone, report_id, message_id)

        # 4. Critic (optional second loop for deep research when evidence is thin)
        pending_followups, critique_data = await critique_evidence(
            query, brief, sub_questions, evidence, depth, message_id
        )
        if pending_followups:
            evidence.extend(await run_parallel_research(pending_followups, phone, report_id, message_id))

        # 5. Verifier
        verified = await verify_claims(evidence, message_id)

        # 6. Writer
        result = await write_report(query, brief, verified, critique_data, depth, message_id)

        # 7. Deliver & Persist
        await deliver_result(phone, query, report_id, result)

        if used_pending:
            await mongo.unset_conversation(phone, "pending_query", "pending_at")
    finally:
        try:
            await mongo.finish_job(phone)
        except Exception:  # noqa: BLE001
            log.exception("Could not release job lock for %s", mask(phone))


async def deliver_result(phone: str, query: str, report_id: str, result: dict) -> None:
    """Send the WhatsApp reply, persist the report, and attach a PDF when requested.

    Args:
        phone: Recipient phone number.
        query: Research query associated with the result.
        report_id: Unique identifier of the generated report.
        result: Pipeline output dictionary produced by the terminal step.
    """
    reply = (result.get("reply") or "").strip()
    if not reply:
        raise AppError("Pipeline finished without a reply")
    await whatsapp_client.send_text(phone, reply)

    if result.get("needs_clarification"):
        await mongo.update_conversation(phone, pending_query=query, pending_at=datetime.now(timezone.utc))
        return

    report = result.get("report")
    if not report:
        return

    title = result.get("title") or smart_truncate(query, 80)
    try:
        await mongo.save_report({
            "report_id": report_id,
            "phone": phone,
            "query": query,
            "title": title,
            "report_markdown": report,
            "sources": result.get("sources", []),
        })
        await mongo.update_conversation(
            phone, last_report_id=report_id, last_report_title=title, last_query=query
        )
    except Exception:  # noqa: BLE001
        log.exception("Could not save the report; follow-up questions will not work for it")

    if result.get("send_pdf"):
        try:
            pdf = await asyncio.to_thread(markdown_to_pdf_bytes, title, report)
            name = (re.sub(r"[^\w\- ]", "", title).strip()[:60] or "report") + ".pdf"
            await whatsapp_client.send_document(phone, pdf, name, caption=title)
        except (AppError, OSError) as error:
            log.error("PDF delivery failed: %s", getattr(error, "detail", error))
            await whatsapp_client.notify(phone, "I could not attach the PDF, so here is the full report:")
            await whatsapp_client.notify(phone, report)


async def report_job_failure(phone: str, message_id: str, error: BaseException) -> None:
    """Log a job failure and send a safe reference message to the WhatsApp user.

    Args:
        phone: Recipient phone number.
        message_id: WhatsApp message ID for constructing the error reference.
        error: Exception raised during job execution.
    """
    classified_error = classify(error)
    ref = f"{classified_error.code}-{message_id[-6:]}"
    log.error("Job failed [%s] %s", ref, classified_error.detail, exc_info=error)
    if isinstance(classified_error, WhatsAppError) and classified_error.is_token_error:
        return
    try:
        await whatsapp_client.send_text(phone, f"Sorry: {classified_error.user_message}\n\nReference: {ref}")
    except Exception as send_error:  # noqa: BLE001
        log.error("Could not deliver the error message to the user: %s", str(send_error)[:200])


async def handle_research_job(message: dict) -> None:
    """Run a queued research job from the ARQ worker without propagating exceptions.

    Args:
        message: Job payload containing ``id``, ``from``, and ``text`` keys.
    """
    phone, text, message_id = message["from"], message["text"].strip(), message["id"]
    token = job_ctx.set(message_id[-8:])
    started = asyncio.get_running_loop().time()
    try:
        log.info("Job started for %s (%d chars)", mask(phone), len(text))
        normalized_text = text.lower()
        if normalized_text in ("/help", "help", "/start"):
            await whatsapp_client.send_text(phone, HELP)
            return
        if normalized_text == "/reset":
            await mongo.unset_conversation(
                phone, "pending_query", "pending_at", "last_report_id", "last_report_title", "last_query"
            )
            await whatsapp_client.send_text(
                phone, "✨ All clear! I've reset your session and forgotten previous reports. What would you like to explore next?"
            )
            return

        await whatsapp_client.mark_read(message_id)
        await run_research_pipeline(phone, text, message_id)

        log.info(
            "Job finished in %.1fs | %s",
            asyncio.get_running_loop().time() - started,
            get_budget(message_id).summary(),
        )
    except asyncio.CancelledError:
        log.warning("Job cancelled (worker shutdown or timeout)")
        raise
    except Exception as error:  # noqa: BLE001
        await report_job_failure(phone, message_id, error)
    finally:
        drop_budget(message_id)
        job_ctx.reset(token)
