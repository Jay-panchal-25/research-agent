"""Directly test the async research pipeline without needing a live WhatsApp token."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings
from app.controller import pipeline
from app.database import mongo, qdrant
from app.logging_config import setup_logging

setup_logging("INFO")


async def main():
    loop = asyncio.get_running_loop()
    orig_handler = loop.get_exception_handler()

    def _handler(event_loop, context):
        message = context.get("message", "")
        exception = context.get("exception")
        if "SSL" in message or (exception and "Event loop is closed" in str(exception)):
            return
        if orig_handler:
            orig_handler(event_loop, context)
        else:
            event_loop.default_exception_handler(context)

    loop.set_exception_handler(_handler)

    await mongo.init_indexes()

    # Mock WhatsApp sending so we don't fail on expired WhatsApp tokens during local test
    async def mock_send_text(phone, text):
        print(f"\n[MOCK WHATSAPP TEXT to {phone}]:\n{text}\n")
        return {"messages": [{"id": "mock_id"}]}

    async def mock_send_doc(phone, pdf_bytes, filename, caption=""):
        print(f"\n[MOCK WHATSAPP PDF to {phone}]: file={filename} size={len(pdf_bytes)} bytes caption={caption}\n")
        return {"messages": [{"id": "mock_doc_id"}]}

    async def mock_notify(phone, text):
        print(f"\n[MOCK NOTIFY to {phone}]: {text}\n")

    async def mock_mark_read(message_id):
        print(f"[MOCK MARK READ]: {message_id}")

    pipeline.whatsapp_client.send_text = mock_send_text
    pipeline.whatsapp_client.send_document = mock_send_doc
    pipeline.whatsapp_client.notify = mock_notify
    pipeline.whatsapp_client.mark_read = mock_mark_read

    phone = next(iter(sorted(settings.allowed_numbers_set)), "15551234567")
    test_msg = {
        "id": "wamid.LOCALTEST001",
        "from": phone,
        "text": "What is Python asyncio?"
    }

    print("=== Testing handle_research_job ===")
    await pipeline.handle_research_job(test_msg)
    print("=== Pipeline Completed Successfully ===")

    await qdrant.close()
    await mongo.close()
    await asyncio.sleep(0.25)


if __name__ == "__main__":
    asyncio.run(main())
