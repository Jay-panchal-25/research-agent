"""Web-facing research pipeline orchestrator with live step progress & SSE token streaming.

Reuses the core pipeline steps (router, planner, parallel researchers, critic,
verifier, writer, chat, followup) while keeping the WhatsApp flow untouched.
"""
import asyncio
import logging
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime, timezone

from app.controller.critic_step import critique_evidence
from app.controller.pipeline import NO_REPORT, PENDING_TTL_MIN, _age_minutes, _chat_step, _followup_step
from app.controller.planner_step import plan_sub_questions
from app.controller.researcher_step import run_parallel_research
from app.controller.router_step import determine_intent
from app.controller.verifier_step import verify_claims
from app.controller.writer_step import write_report
from app.database import mongo
from app.errors import AppError, classify
from app.logging_config import job_ctx
from app.services import llm_client
from app.services.tools.retrieve import retrieve
from app.utils.budget import drop_budget, get_budget
from app.utils.prompt import render
from app.utils.text import domain_of, smart_truncate, wrap_untrusted

log = logging.getLogger(__name__)

# In-memory registry of recent web research jobs for status polling.
_web_jobs: dict[str, dict] = {}
_web_tasks: dict[str, asyncio.Task] = {}


def web_user_key(session_id: str) -> str:
    """Map a web session ID to an isolated Mongo/Qdrant user key."""
    return f"web:{session_id}"


def get_web_job(job_id: str) -> dict | None:
    """Return the current state dictionary for a web job, or None if unknown."""
    return _web_jobs.get(job_id)


def _set_stage(
    job_id: str,
    stage: str,
    stage_label: str,
    queue: asyncio.Queue | None = None,
    **extra,
) -> None:
    job = _web_jobs.get(job_id)
    if job is not None:
        job["stage"] = stage
        job["stage_label"] = stage_label
        job.update(extra)
    if queue is not None and stage not in ("done", "error"):
        queue.put_nowait(
            {
                "type": "stage",
                "job_id": job_id,
                "stage": stage,
                "stage_label": stage_label,
                "intent": (job or {}).get("intent"),
                "depth": (job or {}).get("depth"),
                "sub_questions": (job or {}).get("sub_questions", []),
            }
        )


async def _stream_chat_step(
    query: str, job_id: str, on_token: Callable[[str], Awaitable[None]] | None
) -> dict:
    if on_token is None:
        return await _chat_step(query, job_id)
    now_str = datetime.now(timezone.utc).astimezone().strftime("%A, %B %d, %Y (%Y-%m-%d)")
    system = render("chat") + f"\n\nCurrent local date: {now_str}."
    parts: list[str] = []
    async for delta in llm_client.stream("fast", system, query, max_tokens=300, job_id=job_id):
        parts.append(delta)
        await on_token(delta)
    reply = "".join(parts).strip() or "Hi! Send me a research question."
    return {"reply": reply}


async def _stream_followup_step(
    user_key: str, query: str, job_id: str, on_token: Callable[[str], Awaitable[None]] | None
) -> dict:
    if on_token is None:
        return await _followup_step(user_key, query, job_id)

    conversation = await mongo.get_conversation(user_key)
    report_id = conversation.get("last_report_id")
    report = await mongo.get_report(report_id) if report_id else None
    if not report:
        await on_token(NO_REPORT)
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

    parts: list[str] = []
    async for delta in llm_client.stream("main", system, user, max_tokens=700, job_id=job_id):
        parts.append(delta)
        await on_token(delta)
    answer = "".join(parts).strip()

    cited = sorted({int(num) for num in re.findall(r"\[(\d{1,2})\]", answer) if 1 <= int(num) <= len(chunks)})
    if cited:
        sources_block = "\n\nSources:\n" + "\n".join(
            f"[{num}] {domain_of(chunks[num - 1].get('url', ''))} - {chunks[num - 1].get('url', '')}"
            for num in cited
        )
        answer += sources_block
        await on_token(sources_block)
    return {"reply": answer}


async def start_web_job(session_id: str, message: str, queue: asyncio.Queue | None = None) -> dict:
    """Create a web job, persist the user message, and launch it asynchronously."""
    job_id = f"web-{uuid.uuid4().hex[:16]}"
    clean_message = message.strip()
    _web_jobs[job_id] = {
        "job_id": job_id,
        "session_id": session_id,
        "status": "running",
        "stage": "queued",
        "stage_label": "Starting research...",
        "intent": None,
        "depth": None,
        "sub_questions": [],
        "reply": None,
        "report_id": None,
        "report_markdown": None,
        "title": None,
        "sources": [],
        "needs_clarification": False,
        "has_pdf": False,
        "error": None,
    }

    await mongo.upsert_web_session(session_id, title=smart_truncate(clean_message, 60))
    await mongo.add_web_message(session_id, "user", clean_message)

    task = asyncio.create_task(_run_web_job(job_id, session_id, clean_message, queue))
    _web_tasks[job_id] = task
    task.add_done_callback(lambda _t: _web_tasks.pop(job_id, None))
    return _web_jobs[job_id]


async def stream_web_chat(session_id: str, message: str) -> AsyncIterator[dict]:
    """Start a web job and yield live stage, token, and completion events."""
    queue: asyncio.Queue = asyncio.Queue()
    job = await start_web_job(session_id, message, queue=queue)
    yield {
        "type": "stage",
        "job_id": job["job_id"],
        "session_id": session_id,
        "stage": job["stage"],
        "stage_label": job["stage_label"],
    }
    while True:
        event = await queue.get()
        if event is None:
            break
        yield event


async def _run_web_job(
    job_id: str, session_id: str, text: str, queue: asyncio.Queue | None = None
) -> None:
    user_key = web_user_key(session_id)
    token = job_ctx.set(job_id[-8:])

    async def on_token(delta: str) -> None:
        if queue is not None and delta:
            queue.put_nowait({"type": "token", "delta": delta})

    try:
        conversation = await mongo.get_conversation(user_key)
        query, skip_clarify, used_pending = text, False, False
        pending = conversation.get("pending_query")
        if pending:
            if _age_minutes(conversation.get("pending_at", datetime.now(timezone.utc))) <= PENDING_TTL_MIN:
                query = f"{pending}\n\nUser's clarification: {text}"
                skip_clarify, used_pending = True, True
            else:
                log.info("Ignoring stale pending question for web session %s", session_id)

        report_id = uuid.uuid4().hex
        get_budget(job_id)

        _set_stage(job_id, "routing", "Analyzing intent and research depth...", queue)
        intent, depth, clarifying_question = await determine_intent(user_key, query, job_id, skip_clarify)
        _set_stage(job_id, "routing", f"Intent: {intent} ({depth})", queue, intent=intent, depth=depth)

        if intent == "chat":
            result = await _stream_chat_step(query, job_id, on_token if queue is not None else None)
            await _finalize_web_result(job_id, session_id, user_key, query, report_id, result, intent, depth, queue)
            return

        if intent == "clarify":
            await on_token(clarifying_question)
            result = {"reply": clarifying_question, "needs_clarification": True}
            await _finalize_web_result(job_id, session_id, user_key, query, report_id, result, intent, depth, queue)
            return

        if intent == "followup":
            _set_stage(job_id, "followup", "Searching report context for follow-up...", queue)
            result = await _stream_followup_step(user_key, query, job_id, on_token if queue is not None else None)
            await _finalize_web_result(job_id, session_id, user_key, query, report_id, result, intent, depth, queue)
            return

        if not await mongo.try_start_job(user_key, job_id):
            err_msg = "Another research job is already running in this session. Please wait for it to finish."
            _set_stage(
                job_id,
                "error",
                "Another research job is already running in this session.",
                status="error",
                error=err_msg,
            )
            if queue is not None:
                queue.put_nowait({"type": "error", "error": err_msg})
            return

        try:
            _set_stage(job_id, "planning", "Planning research brief and sub-questions...", queue)
            brief, sub_questions = await plan_sub_questions(query, depth, job_id, user_key)
            _set_stage(
                job_id,
                "researching",
                f"Researching {len(sub_questions)} sub-questions across web & academic sources...",
                queue,
                sub_questions=sub_questions,
            )

            evidence = await run_parallel_research(sub_questions, user_key, report_id, job_id)

            _set_stage(job_id, "critiquing", "Evaluating evidence coverage and gaps...", queue)
            pending_followups, critique_data = await critique_evidence(
                query, brief, sub_questions, evidence, depth, job_id
            )
            if pending_followups:
                _set_stage(
                    job_id,
                    "researching",
                    f"Investigating {len(pending_followups)} follow-up questions...",
                    queue,
                    sub_questions=sub_questions + pending_followups,
                )
                evidence.extend(await run_parallel_research(pending_followups, user_key, report_id, job_id))

            _set_stage(
                job_id, "verifying", f"Verifying {len(evidence)} claims against verbatim source quotes...", queue
            )
            verified = await verify_claims(evidence, job_id)

            _set_stage(job_id, "writing", "Synthesizing cited research report...", queue)
            result = await write_report(
                query, brief, verified, critique_data, depth, job_id, on_token=on_token if queue is not None else None
            )

            await _finalize_web_result(job_id, session_id, user_key, query, report_id, result, intent, depth, queue)

            if used_pending:
                await mongo.unset_conversation(user_key, "pending_query", "pending_at")
        finally:
            try:
                await mongo.finish_job(user_key)
            except Exception:  # noqa: BLE001
                log.exception("Could not release job lock for web session %s", session_id)

    except asyncio.CancelledError:
        _set_stage(job_id, "error", "Research job cancelled.", status="error", error="Research job cancelled.")
        if queue is not None:
            queue.put_nowait({"type": "error", "error": "Research job cancelled."})
        raise
    except Exception as error:  # noqa: BLE001
        classified = classify(error)
        log.error("Web job %s failed [%s]: %s", job_id, classified.code, classified.detail, exc_info=error)
        err_text = f"{classified.user_message} ({classified.code})"
        _set_stage(job_id, "error", "Research failed", status="error", error=err_text)
        await mongo.add_web_message(
            session_id,
            "assistant",
            f"Sorry, I encountered an error: {classified.user_message}",
            metadata={"error": classified.code},
        )
        if queue is not None:
            queue.put_nowait({"type": "error", "error": err_text})
    finally:
        if queue is not None:
            queue.put_nowait(None)
        drop_budget(job_id)
        job_ctx.reset(token)


async def _finalize_web_result(
    job_id: str,
    session_id: str,
    user_key: str,
    query: str,
    report_id: str,
    result: dict,
    intent: str,
    depth: str,
    queue: asyncio.Queue | None = None,
) -> None:
    reply = (result.get("reply") or "").strip()
    if not reply:
        raise AppError("Pipeline finished without a reply")

    if result.get("needs_clarification"):
        await mongo.update_conversation(user_key, pending_query=query, pending_at=datetime.now(timezone.utc))
        await mongo.add_web_message(
            session_id,
            "assistant",
            reply,
            metadata={"intent": intent, "needs_clarification": True},
        )
        _set_stage(
            job_id,
            "done",
            "Clarification requested",
            status="done",
            reply=reply,
            needs_clarification=True,
        )
        if queue is not None:
            queue.put_nowait(
                {
                    "type": "done",
                    "job_id": job_id,
                    "session_id": session_id,
                    "reply": reply,
                    "needs_clarification": True,
                    "sources": [],
                    "has_pdf": False,
                }
            )
        return

    report_markdown = result.get("report")
    sources = result.get("sources", [])
    title = result.get("title") or smart_truncate(query, 80)
    saved_report_id = None

    if report_markdown:
        saved_report_id = report_id
        await mongo.save_report({
            "report_id": report_id,
            "phone": user_key,
            "query": query,
            "title": title,
            "report_markdown": report_markdown,
            "sources": sources,
        })
        await mongo.update_conversation(
            user_key, last_report_id=report_id, last_report_title=title, last_query=query
        )
        await mongo.upsert_web_session(session_id, title=title, last_report_id=report_id)

    assistant_content = report_markdown if report_markdown else reply
    metadata = {
        "intent": intent,
        "depth": depth,
        "report_id": saved_report_id,
        "title": title if saved_report_id else None,
        "sources": sources,
        "has_pdf": bool(saved_report_id),
        "summary": reply if (report_markdown and depth == "deep") else None,
    }
    await mongo.add_web_message(session_id, "assistant", assistant_content, metadata=metadata)

    _set_stage(
        job_id,
        "done",
        "Research complete",
        status="done",
        reply=assistant_content,
        report_id=saved_report_id,
        report_markdown=report_markdown,
        title=title if saved_report_id else None,
        sources=sources,
        has_pdf=bool(saved_report_id),
    )
    if queue is not None:
        queue.put_nowait(
            {
                "type": "done",
                "job_id": job_id,
                "session_id": session_id,
                "reply": assistant_content,
                "report_id": saved_report_id,
                "title": title if saved_report_id else None,
                "sources": sources,
                "has_pdf": bool(saved_report_id),
                "needs_clarification": False,
            }
        )
