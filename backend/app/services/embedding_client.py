import asyncio
import logging

import litellm

from app.config import settings
from app.errors import EmbeddingError

log = logging.getLogger(__name__)
_semaphore = asyncio.Semaphore(1)  # gate embedding calls sequentially to avoid Gemini free-tier 15 RPM limits


async def embed(texts: list[str]) -> list[list[float]]:
    """Embed texts via the configured embedding API with batching and rate-limit backoff.

    Args:
        texts: List of text strings to embed.

    Returns:
        List of embedding vectors corresponding to ``texts``.

    Raises:
        EmbeddingError: If the API repeatedly fails or rejects the request.
    """
    embeddings: list[list[float]] = []
    for start_index in range(0, len(texts), settings.embedding_batch):
        batch = texts[start_index : start_index + settings.embedding_batch]
        last_error: Exception | None = None
        for attempt in range(5):
            try:
                async with _semaphore:
                    response = await litellm.aembedding(
                        model=settings.embedding_model,
                        input=batch,
                        api_key=settings.embedding_api_key,
                        timeout=60,
                    )
                    await asyncio.sleep(0.5)  # brief pause between batches to stay under RPM
                vectors = [item["embedding"] if isinstance(item, dict) else item.embedding for item in response.data]
                if len(vectors) != len(batch):
                    raise EmbeddingError(f"API returned {len(vectors)} vectors for {len(batch)} inputs")
                embeddings.extend(vectors)
                break
            except EmbeddingError:
                raise
            except litellm.RateLimitError as error:
                last_error = error
                # Gemini free tier resets on a 60s window; back off sufficiently to let the window reset
                wait = 20 * (attempt + 1)
                log.warning("Embedding API rate limited, waiting %ss (attempt %d)", wait, attempt + 1)
                await asyncio.sleep(wait)
            except Exception as error:  # noqa: BLE001
                last_error = error
                log.warning("Embedding API error (attempt %d): %s", attempt + 1, str(error)[:200])
                if isinstance(error, getattr(litellm, "BadRequestError", ())) or isinstance(
                    error, getattr(litellm, "AuthenticationError", ())
                ):
                    break  # retrying cannot fix a bad request or a bad key
                await asyncio.sleep(2**attempt)
        else:
            raise EmbeddingError(f"embedding API failed after retries: {str(last_error)[:200]}")
        if len(embeddings) < start_index + len(batch):  # broke out of the loop on a non-retryable error
            raise EmbeddingError(f"embedding API rejected the request: {str(last_error)[:200]}")
    return embeddings
