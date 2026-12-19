import logging

from app.config import settings
from app.database import qdrant
from app.services import embedding_client
from app.utils.text import chunk_text

log = logging.getLogger(__name__)


async def index_page(report_id: str, user_id: str, url: str, title: str, text: str) -> int:
    """Chunk page text, compute embeddings, and upsert chunks into Qdrant.

    Args:
        report_id: Report identifier used to scope indexed chunks.
        user_id: User identifier associated with the report.
        url: Source page URL.
        title: Source page title.
        text: Extracted page text.

    Returns:
        Number of chunks stored in Qdrant.
    """
    chunks = chunk_text(text, settings.chunk_size, settings.chunk_overlap, settings.max_chunks_per_page)
    if not chunks:
        return 0
    vectors = await embedding_client.embed(chunks)
    await qdrant.upsert_chunks(report_id, user_id, url, title, chunks, vectors)
    return len(chunks)


async def retrieve(report_id: str, query: str, limit: int | None = None) -> list[dict]:
    """Perform semantic search over chunks indexed for a specific report.

    Args:
        report_id: Report identifier to filter chunks by.
        query: Search query text.
        limit: Maximum number of chunks to return; defaults to ``settings.retrieve_k``.

    Returns:
        List of matching chunk dictionaries ordered by similarity score.
    """
    vector = (await embedding_client.embed([query]))[0]
    return await qdrant.search(report_id, vector, limit or settings.retrieve_k)
