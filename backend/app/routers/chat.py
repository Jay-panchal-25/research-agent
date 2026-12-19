"""Web chat & research report API endpoints for the React frontend."""
import asyncio
import json
import logging
import re
import uuid

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.controller.web_pipeline import get_web_job, start_web_job, stream_web_chat, web_user_key
from app.database import mongo
from app.utils.report import markdown_to_pdf_bytes

router = APIRouter(prefix="/api", tags=["web-chat"])
log = logging.getLogger(__name__)


class ChatRequest(BaseModel):
    session_id: str | None = None
    message: str = Field(..., min_length=1, max_length=4000)


@router.post("/chat")
async def post_chat(payload: ChatRequest):
    """Submit a user message or research query and return a pollable job ID."""
    session_id = (payload.session_id or "").strip() or uuid.uuid4().hex
    job = await start_web_job(session_id, payload.message)
    return {
        "job_id": job["job_id"],
        "session_id": session_id,
        "status": job["status"],
        "stage": job["stage"],
        "stage_label": job["stage_label"],
    }


@router.post("/chat/stream")
async def post_chat_stream(payload: ChatRequest):
    """Stream research stages and answer tokens over Server-Sent Events (SSE)."""
    session_id = (payload.session_id or "").strip() or uuid.uuid4().hex

    async def event_stream():
        async for event in stream_web_chat(session_id, payload.message):
            yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/chat/jobs/{job_id}")
async def get_job_status(job_id: str):
    """Poll the live progress and final result of a web research job."""
    job = get_web_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@router.get("/chat/sessions")
async def list_sessions():
    """List recent web chat sessions for the sidebar."""
    sessions = await mongo.list_web_sessions(limit=30)
    for session in sessions:
        for key in ("created_at", "updated_at"):
            if session.get(key) is not None and hasattr(session[key], "isoformat"):
                session[key] = session[key].isoformat()
    return {"sessions": sessions}


@router.get("/chat/sessions/{session_id}")
async def get_session(session_id: str):
    """Fetch message history and last report info for a web chat session."""
    user_key = web_user_key(session_id)
    conversation = await mongo.get_conversation(user_key)
    messages = await mongo.get_web_messages(session_id)
    for msg in messages:
        if msg.get("created_at") is not None and hasattr(msg["created_at"], "isoformat"):
            msg["created_at"] = msg["created_at"].isoformat()
    return {
        "session_id": session_id,
        "messages": messages,
        "last_report_id": conversation.get("last_report_id"),
        "last_report_title": conversation.get("last_report_title"),
    }


@router.post("/chat/sessions/{session_id}/reset")
async def reset_session(session_id: str):
    """Reset the conversation state and clear messages for a web chat session."""
    user_key = web_user_key(session_id)
    await mongo.unset_conversation(
        user_key, "pending_query", "pending_at", "last_report_id", "last_report_title", "last_query"
    )
    await mongo.clear_web_session(session_id)
    return {"status": "ok", "session_id": session_id}


@router.delete("/chat/sessions/{session_id}")
async def remove_session(session_id: str):
    """Delete a web chat session and its conversation state."""
    user_key = web_user_key(session_id)
    await mongo.unset_conversation(
        user_key, "pending_query", "pending_at", "last_report_id", "last_report_title", "last_query"
    )
    await mongo.delete_web_session(session_id)
    return {"status": "ok", "session_id": session_id}


@router.get("/reports/{report_id}")
async def get_report(report_id: str):
    """Fetch a saved research report by ID."""
    report = await mongo.get_report(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    created_at = report.get("created_at")
    return {
        "report_id": report["report_id"],
        "title": report.get("title", "Research Report"),
        "query": report.get("query", ""),
        "report_markdown": report.get("report_markdown", ""),
        "sources": report.get("sources", []),
        "created_at": created_at.isoformat() if hasattr(created_at, "isoformat") else created_at,
    }


@router.get("/reports/{report_id}/pdf")
async def download_report_pdf(report_id: str):
    """Generate and stream a PDF version of a saved research report."""
    report = await mongo.get_report(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    title = report.get("title") or "Research Report"
    markdown = report.get("report_markdown") or ""
    pdf_bytes = await asyncio.to_thread(markdown_to_pdf_bytes, title, markdown)
    safe_name = (re.sub(r"[^\w\- ]", "", title).strip()[:60] or "research-report") + ".pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )
