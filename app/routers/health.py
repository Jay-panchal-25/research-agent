import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.database import mongo

router = APIRouter()
log = logging.getLogger(__name__)


@router.get("/health")
async def health():
    """Return basic liveness status for the API process.

    Returns:
        Dictionary indicating ``{"status": "ok"}``.
    """
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(request: Request):
    """Verify connectivity to Redis and MongoDB and report readiness.

    Args:
        request: Incoming FastAPI request providing access to ``app.state.arq``.

    Returns:
        ``JSONResponse`` with status 200 when healthy or 503 when degraded.
    """
    checks: dict[str, str] = {}
    try:
        await request.app.state.arq.ping()
        checks["redis"] = "ok"
    except Exception as error:  # noqa: BLE001
        checks["redis"] = f"error: {type(error).__name__}"
        log.error("Redis health check failed: %s", error)
    try:
        await mongo.get_db().command("ping")
        checks["mongodb"] = "ok"
    except Exception as error:  # noqa: BLE001
        checks["mongodb"] = f"error: {type(error).__name__}"
        log.error("MongoDB health check failed: %s", error)
    all_ok = all(status == "ok" for status in checks.values())
    return JSONResponse(status_code=200 if all_ok else 503, content={"status": "ok" if all_ok else "degraded", **checks})
