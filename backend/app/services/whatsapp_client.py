import asyncio
import logging

import httpx

from app.config import settings
from app.errors import WhatsAppError
from app.logging_config import mask
from app.utils.text import smart_truncate

log = logging.getLogger(__name__)
MAX_LEN = 4000  # WhatsApp text limit is 4096


def _base() -> str:
    return f"https://graph.facebook.com/{settings.wa_api_version}/{settings.wa_phone_number_id}"


def _headers() -> dict:
    return {"Authorization": f"Bearer {settings.wa_access_token}"}


def chunk_text(text: str, limit: int = MAX_LEN) -> list[str]:
    """Split text into chunks within WhatsApp's per-message length limit.

    Args:
        text: Message text to split.
        limit: Maximum character length per chunk.

    Returns:
        List of message chunks ordered sequentially.
    """
    chunks: list[str] = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = text.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        chunks.append(text)
    return chunks


def _to_error(response: httpx.Response) -> WhatsAppError:
    wa_code, message = None, response.text[:300]
    try:
        error_payload = response.json().get("error", {})
        wa_code, message = error_payload.get("code"), error_payload.get("message", message)
    except ValueError:
        pass
    whatsapp_error = WhatsAppError(
        f"HTTP {response.status_code} code={wa_code}: {message}",
        status=response.status_code,
        wa_code=wa_code,
    )
    if whatsapp_error.is_token_error:
        log.error("WhatsApp access token is invalid or expired. Generate a new one in Meta > WhatsApp > API Setup "
                  "and update WA_ACCESS_TOKEN in .env, then restart the API and worker.")
    return whatsapp_error


async def _post(path: str, *, json: dict | None = None, data: dict | None = None,
                files: dict | None = None) -> dict:
    """POST to the Graph API. Retries network errors, 429 and 5xx; raises WhatsAppError otherwise."""
    url = f"{_base()}/{path}"
    last_error: WhatsAppError | None = None
    for attempt in range(3):
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.post(url, headers=_headers(), json=json, data=data, files=files)
        except httpx.HTTPError as error:
            last_error = WhatsAppError(f"network error: {type(error).__name__}: {str(error)[:150]}")
            log.warning("WhatsApp request failed (attempt %d/3): %s", attempt + 1, last_error.detail)
            await asyncio.sleep(2**attempt)
            continue
        if response.status_code < 400:
            try:
                return response.json()
            except ValueError as error:
                raise WhatsAppError(f"non-JSON success response: {response.text[:100]}") from error
        last_error = _to_error(response)
        if response.status_code in (429, 500, 502, 503, 504) and attempt < 2:
            log.warning("WhatsApp API %s, retrying (attempt %d/3)", response.status_code, attempt + 1)
            await asyncio.sleep(2**attempt)
            continue
        raise last_error
    raise last_error or WhatsAppError("unknown WhatsApp error")


async def send_text(recipient: str, text: str) -> None:
    """Send a text message (automatically split into chunks if needed) via WhatsApp.

    Args:
        recipient: Recipient phone number.
        text: Message body to send.
    """
    parts = chunk_text(text.strip() or "(empty)")
    for part in parts:
        await _post("messages", json={"messaging_product": "whatsapp", "to": recipient, "type": "text",
                                      "text": {"body": part}})
    log.info("Sent %d text message(s) to %s", len(parts), mask(recipient))


async def send_document(recipient: str, data: bytes, filename: str, caption: str = "") -> None:
    """Upload a PDF document and send it to a WhatsApp user.

    Args:
        recipient: Recipient phone number.
        data: Raw PDF bytes to upload.
        filename: Attachment filename displayed in WhatsApp.
        caption: Optional document caption text.
    """
    media = await _post("media", data={"messaging_product": "whatsapp", "type": "application/pdf"},
                        files={"file": (filename, data, "application/pdf")})
    media_id = media.get("id")
    if not media_id:
        raise WhatsAppError(f"media upload returned no id: {str(media)[:150]}")
    document = {"id": media_id, "filename": filename}
    if caption:
        document["caption"] = smart_truncate(caption, 1000)
    await _post("messages", json={"messaging_product": "whatsapp", "to": recipient, "type": "document", "document": document})
    log.info("Sent document %s (%d bytes) to %s", filename, len(data), mask(recipient))


async def mark_read(message_id: str) -> None:
    """Send a best-effort read receipt for an incoming WhatsApp message.

    Args:
        message_id: Incoming WhatsApp message ID.
    """
    try:
        await _post("messages", json={"messaging_product": "whatsapp", "status": "read", "message_id": message_id})
    except WhatsAppError as error:  # a failed read receipt must never fail a job
        log.warning("mark_read failed: %s", error.detail)


async def notify(recipient: str, text: str) -> None:
    """Send a best-effort progress message without raising on failure.

    Args:
        recipient: Recipient phone number.
        text: Progress update text.
    """
    try:
        await send_text(recipient, text)
    except Exception as error:  # noqa: BLE001
        log.warning("Progress message not delivered: %s", str(error)[:150])
