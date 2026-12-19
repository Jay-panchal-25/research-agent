import asyncio
import logging
import uuid

from qdrant_client import AsyncQdrantClient, models

from app.config import settings
from app.errors import AppError, ConfigError, StoreError
from app.services import embedding_client

log = logging.getLogger(__name__)
_client: AsyncQdrantClient | None = None
_ready = False
_lock = asyncio.Lock()


def client() -> AsyncQdrantClient:
    """Return the lazily initialized Qdrant async client.

    Returns:
        Configured ``AsyncQdrantClient`` instance.
    """
    global _client
    if _client is None:
        _client = AsyncQdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key or None)
    return _client


async def ensure_collection() -> None:
    """Create the Qdrant collection on first use, detecting vector size from embeddings."""
    global _ready
    if _ready:
        return
    async with _lock:
        if _ready:
            return
        try:
            qdrant_client, collection_name = client(), settings.qdrant_collection
            dimension = len((await embedding_client.embed(["dimension probe"]))[0])
            if not await qdrant_client.collection_exists(collection_name):
                await qdrant_client.create_collection(
                    collection_name=collection_name,
                    vectors_config=models.VectorParams(size=dimension, distance=models.Distance.COSINE),
                )
                log.info("Created Qdrant collection %s (dim=%s)", collection_name, dimension)
            else:
                vectors = (await qdrant_client.get_collection(collection_name)).config.params.vectors
                existing = getattr(vectors, "size", None)
                if existing is not None and existing != dimension:
                    raise ConfigError(
                        f"Qdrant collection '{collection_name}' has dimension {existing} but model "
                        f"'{settings.embedding_model}' returns {dimension}. Delete the collection or set "
                        f"QDRANT_COLLECTION to a new name.")
            for field in ("report_id", "user_id"):
                try:
                    await qdrant_client.create_payload_index(
                        collection_name=collection_name, field_name=field, field_schema=models.PayloadSchemaType.KEYWORD
                    )
                except Exception as error:  # noqa: BLE001
                    log.debug("payload index %s not created: %s", field, str(error)[:100])
        except AppError:
            raise
        except Exception as error:  # noqa: BLE001
            log.error("Qdrant setup failed: %s", str(error)[:200])
            raise StoreError(f"qdrant setup failed: {str(error)[:150]}", code="E_VECTOR") from error
        _ready = True


async def upsert_chunks(report_id: str, user_id: str, url: str, title: str,
                        chunks: list[str], vectors: list[list[float]]) -> None:
    """Store embedded text chunks for a page in Qdrant.

    Args:
        report_id: Report identifier used to scope retrieval.
        user_id: User identifier associated with the chunks.
        url: Source page URL.
        title: Source page title.
        chunks: Text chunks extracted from the page.
        vectors: Embedding vectors corresponding to ``chunks``.
    """
    await ensure_collection()
    points = [
        models.PointStruct(
            id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{report_id}|{url}|{index}")),
            vector=vector,
            payload={"report_id": report_id, "user_id": user_id, "url": url, "title": title,
                     "idx": index, "text": text},
        )
        for index, (text, vector) in enumerate(zip(chunks, vectors))
    ]
    try:
        await client().upsert(collection_name=settings.qdrant_collection, points=points)
    except Exception as error:  # noqa: BLE001
        log.error("Qdrant upsert failed: %s", str(error)[:200])
        raise StoreError(f"qdrant upsert failed: {str(error)[:150]}", code="E_VECTOR") from error


async def search(report_id: str, vector: list[float], limit: int) -> list[dict]:
    """Query Qdrant for the top matching chunks belonging to ``report_id``.

    Args:
        report_id: Report identifier used as a payload filter.
        vector: Query embedding vector.
        limit: Maximum number of chunks to return.

    Returns:
        List of chunk payload dictionaries augmented with similarity ``score``.
    """
    await ensure_collection()
    query_filter = models.Filter(must=[models.FieldCondition(key="report_id", match=models.MatchValue(value=report_id))])
    try:
        response = await client().query_points(
            collection_name=settings.qdrant_collection,
            query=vector,
            query_filter=query_filter,
            limit=limit,
            with_payload=True,
        )
    except Exception as error:  # noqa: BLE001
        log.error("Qdrant search failed: %s", str(error)[:200])
        raise StoreError(f"qdrant search failed: {str(error)[:150]}", code="E_VECTOR") from error
    return [{**(point.payload or {}), "score": point.score} for point in response.points]


async def close() -> None:
    """Close the Qdrant async client if open."""
    global _client
    if _client is not None:
        await _client.close()
        _client = None
