import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from arq import create_pool
from arq.connections import RedisSettings
from arq.worker import create_worker
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.errors import AppError, classify
from app.logging_config import setup_logging
from app.routers import chat, health, webhook
from app.database import mongo
from app.utils.response import error_response
from app import worker as worker_module

setup_logging(settings.log_level)
log = logging.getLogger("app.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage FastAPI startup and shutdown for Redis, MongoDB, and the in-process ARQ worker.

    Args:
        app: FastAPI application instance.
    """
    try:
        app.state.arq = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    except Exception:
        log.critical("Cannot connect to Redis at %s. Is `docker compose up -d` running?", settings.redis_url)
        raise
    try:
        await mongo.init_indexes()
    except Exception:
        log.critical("Cannot connect to MongoDB at %s. Is `docker compose up -d` running?", settings.mongodb_uri)
        raise

    # Run the arq worker loop in-process (same event loop as uvicorn) instead of a
    # separate `arq app.worker.WorkerSettings` process. Same queue, same job function,
    # same retry/timeout behavior as app/worker.py — just hosted here for one-command startup.
    app.state.arq_worker = create_worker(worker_module.WorkerSettings, handle_signals=False)
    app.state.arq_worker_task = asyncio.create_task(app.state.arq_worker.async_run())
    log.info("In-process arq worker started")

    log.info("API started")
    yield

    app.state.arq_worker_task.cancel()
    try:
        await app.state.arq_worker_task
    except asyncio.CancelledError:
        pass
    await app.state.arq_worker.close()

    await app.state.arq.aclose()
    await mongo.close()
    log.info("API stopped")


app = FastAPI(title="Research Agent", lifespan=lifespan)

origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()] or ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=origins != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(webhook.router)
app.include_router(chat.router)

_STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
if _STATIC_DIR.is_dir():
    _assets_dir = _STATIC_DIR / "assets"
    if _assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=_assets_dir), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        candidate = _STATIC_DIR / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(_STATIC_DIR / "index.html")


@app.exception_handler(Exception)
async def unhandled(request: Request, error: Exception):
    """Handle unexpected exceptions and return a standardized error response.

    Args:
        request: Incoming FastAPI request.
        error: Unhandled exception instance.

    Returns:
        ``JSONResponse`` containing an ``error_response`` payload.
    """
    classified_error = classify(error)
    log.error(
        "Unhandled error on %s %s [%s]: %s",
        request.method,
        request.url.path,
        classified_error.code,
        classified_error.detail,
        exc_info=error,
    )
    return JSONResponse(
        status_code=500,
        content=error_response(classified_error.user_message, data={"code": classified_error.code}),
    )


@app.exception_handler(AppError)
async def app_error(request: Request, error: AppError):
    """Handle application ``AppError`` exceptions and return a standardized error response.

    Args:
        request: Incoming FastAPI request.
        error: Raised ``AppError`` instance.

    Returns:
        ``JSONResponse`` containing an ``error_response`` payload.
    """
    log.error("%s on %s %s: %s", error.code, request.method, request.url.path, error.detail)
    return JSONResponse(status_code=500, content=error_response(error.user_message, data={"code": error.code}))