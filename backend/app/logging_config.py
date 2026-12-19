import contextvars
import logging
import sys

# Set per webhook request / per job so every log line can be traced back to one message.
job_ctx: contextvars.ContextVar[str] = contextvars.ContextVar("job_id", default="-")

_NOISY = ("httpx", "httpcore", "LiteLLM", "litellm", "LiteLLM Router", "LiteLLM Proxy", "pymongo",
          "qdrant_client", "urllib3", "asyncio", "trafilatura", "htmldate", "courlan", "primp",
          "ddgs", "fontTools", "PIL", "hpack", "charset_normalizer")
_ARQ = ("arq", "arq.worker", "arq.connections", "arq.jobs")


def mask(phone: str) -> str:
    """Mask all but the last four digits of a phone number before logging.

    Args:
        phone: Phone number string.

    Returns:
        Redacted phone number string.
    """
    return f"***{phone[-4:]}" if len(phone) > 4 else "***"


class _ContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.job = job_ctx.get()
        return True


def setup_logging(level: str | int = "INFO") -> None:
    """Configure structured stdout logging with per-job context filtering (idempotent).

    The ARQ CLI reconfigures logging after importing the worker module, so the worker
    invokes this again in its startup hook.

    Args:
        level: Log level name or integer severity.
    """
    if isinstance(level, str):
        resolved = logging.getLevelName(level.strip().upper())
        level = resolved if isinstance(resolved, int) else logging.INFO
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(_ContextFilter())
    log_format = "%(asctime)s | %(levelname)-5s | %(filename)s:%(lineno)-3d | [%(job)s] %(message)s"
    datefmt = "%Y-%m-%d %H:%M:%S"
    handler.setFormatter(logging.Formatter(log_format, datefmt=datefmt))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    for name in _ARQ:  # drop ARQ's own handlers so its lines are not printed twice
        arq_logger = logging.getLogger(name)
        arq_logger.handlers = []
        arq_logger.propagate = True
    for name in _NOISY:
        logging.getLogger(name).setLevel(logging.WARNING)
