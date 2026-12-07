import hashlib
import hmac
import logging

from fastapi import HTTPException
from pydantic import ValidationError

from app.config import settings
from app.database import mongo
from app.logging_config import mask
from app.model.whatsapp import WAMessage, WebhookPayload
from app.services import whatsapp_client

log = logging.getLogger(__name__)


def valid_signature(body: bytes, header: str) -> bool:
    """Validate WhatsApp / Meta Webhook ``X-Hub-Signature-256`` header.

    Args:
        body: Raw HTTP request body bytes.
        header: Signature header value sent by Meta.

    Returns:
        True if the HMAC-SHA256 digest matches ``meta_app_secret``.
    """
    if not header.startswith("sha256="):
        return False
    expected = hmac.new(settings.meta_app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header[len("sha256="):], expected)


def verify_challenge(mode: str | None, token: str | None, challenge: str | None) -> str:
    """Verify the webhook setup handshake with Meta.

    Args:
        mode: ``hub.mode`` query parameter.
        token: ``hub.verify_token`` query parameter.
        challenge: ``hub.challenge`` query parameter to echo back.

    Returns:
        The challenge string if verification succeeds.
    """
    if mode == "subscribe" and token and challenge and hmac.compare_digest(token, settings.wa_verify_token):
        log.info("Webhook verified by Meta")
        return challenge
    log.warning("Webhook verification rejected (mode=%s)", mode)
    raise HTTPException(status_code=403, detail="Verification failed")


async def handle_message(message: WAMessage, arq_pool) -> None:
    """Allowlist, deduplicate, and enqueue an incoming WhatsApp message into ARQ.

    Args:
        message: Parsed incoming WhatsApp message model.
        arq_pool: Active ARQ Redis connection pool.
    """
    if message.sender not in settings.allowed_numbers_set:
        log.info("Ignored message from non-allowlisted number %s", mask(message.sender))
        return

    if not await mongo.mark_message_seen(message.id):
        log.info("Duplicate message %s ignored", message.id)
        return

    try:
        if message.type != "text" or message.text is None or not message.text.body.strip():
            await whatsapp_client.send_text(
                message.sender,
                "I can only read text messages for now. Send me a question as text."
            )
            return

        job = await arq_pool.enqueue_job(
            "run_research",
            {"id": message.id, "from": message.sender, "text": message.text.body},
            _job_id=message.id,
        )
        if job is None:
            log.info("Job %s already queued (same message id)", message.id)
        else:
            log.info("Queued job %s from %s", message.id, mask(message.sender))
    except Exception as error:
        # Forget this id so Meta's retry can be processed instead of dropped as duplicate
        try:
            await mongo.unmark_message(message.id)
        except Exception:  # noqa: BLE001
            log.exception("Could not unmark message %s after failure", message.id)
        log.error("Failed to handle message %s: %s", message.id, str(error)[:200])
        raise


async def process_webhook(body: bytes, signature_header: str, arq_pool) -> dict:
    """Validate a webhook request, parse its payload, and dispatch all messages.

    Args:
        body: Raw HTTP request body bytes.
        signature_header: Value of the ``X-Hub-Signature-256`` header.
        arq_pool: Active ARQ Redis connection pool.

    Returns:
        Status dictionary (``{"status": "ok"}`` or ``{"status": "ignored"}``).
    """
    if not valid_signature(body, signature_header):
        log.warning("Rejected webhook POST with invalid signature (check META_APP_SECRET)")
        raise HTTPException(status_code=401, detail="Invalid signature")

    try:
        payload = WebhookPayload.model_validate_json(body)
    except ValidationError as error:
        log.warning("Unparseable webhook payload ignored: %s", str(error)[:200])
        return {"status": "ignored"}

    failures = 0
    for message in payload.all_messages():
        try:
            await handle_message(message, arq_pool)
        except Exception:  # noqa: BLE001
            failures += 1
            log.exception("Error while handling message %s", message.id)

    if failures:
        # Non-2xx makes Meta retry delivery; already-queued messages are deduplicated
        raise HTTPException(status_code=500, detail="processing failed")

    return {"status": "ok"}
