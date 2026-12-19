import logging
from datetime import datetime, timedelta, timezone

from pymongo import AsyncMongoClient, ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.config import settings

log = logging.getLogger(__name__)
_client: AsyncMongoClient | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def get_db():
    """Return the lazily initialized MongoDB database handle.

    Returns:
        The configured ``AsyncMongoClient`` database instance.
    """
    global _client
    if _client is None:
        _client = AsyncMongoClient(settings.mongodb_uri)
    return _client[settings.mongodb_db]


async def init_indexes() -> None:
    """Ensure required MongoDB collections and TTL/unique indexes exist."""
    db = get_db()
    await db.messages.create_index("message_id", unique=True)
    await db.messages.create_index("created_at", expireAfterSeconds=7 * 24 * 3600)
    await db.conversations.create_index("phone", unique=True)
    await db.reports.create_index("report_id", unique=True)
    await db.evidence.create_index("report_id")
    await db.usage.create_index([("phone", 1), ("day", 1)], unique=True)
    await db.usage.create_index("created_at", expireAfterSeconds=3 * 24 * 3600)
    await db.web_sessions.create_index("session_id", unique=True)
    await db.web_sessions.create_index("updated_at")
    await db.web_messages.create_index([("session_id", 1), ("created_at", 1)])


# ---------- webhook dedupe ----------
async def mark_message_seen(message_id: str) -> bool:
    """Record a message ID for deduplication.

    Args:
        message_id: Incoming WhatsApp message identifier.

    Returns:
        True if the message had not been seen before; False if duplicate.
    """
    try:
        await get_db().messages.insert_one({"message_id": message_id, "created_at": _now()})
        return True
    except DuplicateKeyError:
        return False


async def unmark_message(message_id: str) -> None:
    """Remove a message ID from the deduplication store so retries can reprocess it.

    Args:
        message_id: Incoming WhatsApp message identifier.
    """
    await get_db().messages.delete_one({"message_id": message_id})


# ---------- conversation state (per phone number) ----------
async def get_conversation(phone: str) -> dict:
    """Fetch stored conversation state for a phone number.

    Args:
        phone: User's phone number.

    Returns:
        Conversation document dict, or an empty dict if none exists.
    """
    return await get_db().conversations.find_one({"phone": phone}) or {}


async def update_conversation(phone: str, **fields) -> None:
    """Upsert conversation state fields for a phone number.

    Args:
        phone: User's phone number.
        **fields: Field names and values to set on the conversation document.
    """
    await get_db().conversations.update_one({"phone": phone}, {"$set": fields}, upsert=True)


async def unset_conversation(phone: str, *names: str) -> None:
    """Remove specified fields from a user's conversation document.

    Args:
        phone: User's phone number.
        *names: Field names to unset.
    """
    await get_db().conversations.update_one({"phone": phone}, {"$unset": {name: "" for name in names}})


async def try_start_job(phone: str, job_id: str) -> bool:
    """Acquire the per-user active-job lock (re-entrant for ARQ retries of the same job).

    Stale locks older than 25 minutes are ignored.

    Args:
        phone: User's phone number.
        job_id: Current job identifier.

    Returns:
        True if the lock was acquired; False if another active job holds it.
    """
    cutoff = _now() - timedelta(minutes=25)
    try:
        await get_db().conversations.find_one_and_update(
            {"phone": phone, "$or": [{"running_since": None}, {"running_since": {"$lt": cutoff}},
                                     {"running_job": job_id}]},
            {"$set": {"running_since": _now(), "running_job": job_id}},
            upsert=True,
        )
        return True
    except DuplicateKeyError:  # row exists and is locked by another job
        return False


async def finish_job(phone: str) -> None:
    """Release the per-user active-job lock.

    Args:
        phone: User's phone number.
    """
    await get_db().conversations.update_one({"phone": phone}, {"$set": {"running_since": None, "running_job": None}})


async def check_and_incr_usage(phone: str, limit: int) -> bool:
    """Increment the user's daily research count and verify it is within ``limit``.

    Args:
        phone: User's phone number.
        limit: Maximum allowed research requests per UTC day.

    Returns:
        True if usage after incrementing is at or below ``limit``.
    """
    day = _now().strftime("%Y-%m-%d")
    document = await get_db().usage.find_one_and_update(
        {"phone": phone, "day": day},
        {"$inc": {"count": 1}, "$setOnInsert": {"created_at": _now()}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    return document["count"] <= limit


# ---------- reports and evidence ----------
async def save_report(document: dict) -> None:
    """Insert or replace a generated research report document.

    Args:
        document: Report payload containing ``report_id`` and report fields.
    """
    document = {**document, "created_at": _now()}
    await get_db().reports.replace_one({"report_id": document["report_id"]}, document, upsert=True)


async def get_report(report_id: str) -> dict | None:
    """Retrieve a saved research report by its ID.

    Args:
        report_id: Unique report identifier.

    Returns:
        Report document dict, or None if not found.
    """
    return await get_db().reports.find_one({"report_id": report_id})


async def save_evidence(items: list[dict]) -> None:
    """Persist verified evidence items in MongoDB.

    Args:
        items: List of evidence dictionaries to insert.
    """
    if items:
        await get_db().evidence.insert_many([dict(item) for item in items])  # copies: insert_many adds _id


# ---------- web sessions & messages ----------
async def upsert_web_session(session_id: str, title: str | None = None, last_report_id: str | None = None) -> None:
    """Create or update a web chat session metadata document."""
    now = _now()
    set_fields: dict = {"updated_at": now}
    if title is not None:
        set_fields["title"] = title
    if last_report_id is not None:
        set_fields["last_report_id"] = last_report_id
    await get_db().web_sessions.update_one(
        {"session_id": session_id},
        {"$set": set_fields, "$setOnInsert": {"created_at": now}},
        upsert=True,
    )


async def list_web_sessions(limit: int = 30) -> list[dict]:
    """Return recent web chat sessions ordered by most recently updated."""
    cursor = get_db().web_sessions.find({}, {"_id": 0}).sort("updated_at", -1).limit(limit)
    return await cursor.to_list(length=limit)


async def add_web_message(session_id: str, role: str, content: str, metadata: dict | None = None) -> dict:
    """Append a user or assistant message to a web chat session."""
    doc = {
        "session_id": session_id,
        "role": role,
        "content": content,
        "metadata": metadata or {},
        "created_at": _now(),
    }
    await get_db().web_messages.insert_one(dict(doc))
    return doc


async def get_web_messages(session_id: str, limit: int = 100) -> list[dict]:
    """Retrieve ordered messages for a web chat session."""
    cursor = get_db().web_messages.find({"session_id": session_id}, {"_id": 0}).sort("created_at", 1).limit(limit)
    return await cursor.to_list(length=limit)


async def clear_web_session(session_id: str) -> None:
    """Delete all messages for a web chat session and clear its last report reference."""
    await get_db().web_messages.delete_many({"session_id": session_id})
    await get_db().web_sessions.update_one(
        {"session_id": session_id},
        {"$set": {"updated_at": _now(), "title": "New Research"}, "$unset": {"last_report_id": ""}},
    )


async def delete_web_session(session_id: str) -> None:
    """Delete a web chat session and all its messages."""
    await get_db().web_messages.delete_many({"session_id": session_id})
    await get_db().web_sessions.delete_one({"session_id": session_id})


async def close() -> None:
    """Close the MongoDB client connection if open."""
    global _client
    if _client is not None:
        await _client.close()
        _client = None
