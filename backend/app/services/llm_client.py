import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator

import litellm
from pydantic import BaseModel, ValidationError

from app.utils.budget import get_budget
from app.config import settings
from app.errors import LLMError
from app.utils.text import extract_json

log = logging.getLogger(__name__)
litellm.suppress_debug_info = True
litellm.drop_params = True

_semaphore = asyncio.Semaphore(settings.llm_concurrency)
_NO_RETRY = tuple(getattr(litellm, name) for name in
                  ("BadRequestError", "AuthenticationError", "NotFoundError", "PermissionDeniedError")
                  if hasattr(litellm, name))


def _roles() -> dict[str, str]:
    return {"fast": settings.model_fast, "main": settings.model_main, "strong": settings.model_strong}


def _retry_after(message: str) -> float | None:
    match = re.search(r"try again in (?:(\d+)m)?(\d+(?:\.\d+)?)(ms|s)", message)
    if not match:
        return None
    seconds = float(match.group(2)) / (1000 if match.group(3) == "ms" else 1)
    return seconds + (int(match.group(1)) * 60 if match.group(1) else 0)


def _track(job_id: str | None, response) -> None:
    if not job_id:
        return
    budget = get_budget(job_id)
    budget.llm_calls += 1
    usage = getattr(response, "usage", None)
    budget.tokens += int(getattr(usage, "total_tokens", 0) or 0)


def _is_json_validation_error(error: Exception) -> bool:
    message = str(error).lower()
    return "json_validate_failed" in message or "failed to generate json" in message or "failed to validate json" in message


async def complete(
    role: str,
    system: str,
    user: str,
    *,
    json_mode: bool = False,
    json_schema: type[BaseModel] | None = None,
    max_tokens: int = 1200,
    temperature: float = 0.2,
    job_id: str | None = None,
) -> str:
    """Execute one chat completion with retries, rate-limit backoff, and model fallback.

    Args:
        role: Logical model tier (``"fast"``, ``"main"``, or ``"strong"``).
        system: System prompt text.
        user: User prompt text.
        json_mode: Request JSON object output when ``json_schema`` is omitted.
        json_schema: Optional Pydantic model class used for structured JSON output.
        max_tokens: Maximum tokens to generate.
        temperature: Sampling temperature.
        job_id: Optional job ID for tracking LLM calls and token usage in the budget.

    Returns:
        Generated response content string.
    """
    models = list(
        dict.fromkeys(
            [
                _roles()[role],
                settings.model_fallback,
                settings.model_fast,
                settings.model_main,
                settings.model_strong,
            ]
        )
    )
    last_error: Exception | None = None
    for model in models:
        response_format_override: dict | None | str = "auto"
        for attempt in range(settings.llm_retries):
            kwargs = dict(
                model=model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=90,
            )
            if model.startswith("groq/"):
                kwargs["api_key"] = settings.groq_api_key
            if response_format_override == "none":
                pass
            elif isinstance(response_format_override, dict):
                kwargs["response_format"] = response_format_override
            elif json_schema is not None:
                # Groq's gpt-oss models have browser_search built into their chat template,
                # which requires json_schema (Structured Outputs) mode.
                # Other models (e.g. Qwen, Llama) fail with json_schema due to Groq grammar bugs,
                # and some models fail json_object if they emit <think> tags.
                if "gpt-oss" in model.lower():
                    kwargs["response_format"] = {
                        "type": "json_schema",
                        "json_schema": {
                            "name": json_schema.__name__,
                            "strict": False,
                            "schema": json_schema.model_json_schema(),
                        },
                    }
                else:
                    kwargs["response_format"] = {"type": "json_object"}
            elif json_mode:
                kwargs["response_format"] = {"type": "json_object"}
            try:
                async with _semaphore:
                    response = await litellm.acompletion(**kwargs)
                _track(job_id, response)
                return response.choices[0].message.content or ""
            except litellm.RateLimitError as error:
                last_error = error
                wait = _retry_after(str(error)) or 2 ** (attempt + 1)
                log.warning("Rate limited on %s (wait %.1fs)", model, wait)
                if wait > 45:
                    break  # try the fallback model if wait is too long
                await asyncio.sleep(wait + 0.5)
                if attempt == settings.llm_retries - 1:
                    break
            except Exception as error:  # noqa: BLE001
                last_error = error
                log.warning("LLM error on %s: %s", model, str(error)[:200])
                if _is_json_validation_error(error):
                    # json_validate_failed is a model generation failure; relax response_format on retry
                    if kwargs.get("response_format", {}).get("type") == "json_schema":
                        log.info("Retrying with json_object mode for %s", model)
                        response_format_override = {"type": "json_object"}
                    else:
                        log.info("Retrying without response_format constraint for %s", model)
                        response_format_override = "none"
                    await asyncio.sleep(1)
                    continue
                if _NO_RETRY and isinstance(error, _NO_RETRY):
                    log.error("Non-retryable LLM error on %s (check the API key and model name): %s",
                              model, str(error)[:200])
                    break
                await asyncio.sleep(2**attempt)
    raise LLMError(f"All models failed: {str(last_error)[:200]}")


async def complete_json(
    role: str,
    system: str,
    user: str,
    schema: type[BaseModel],
    *,
    job_id: str | None = None,
    max_tokens: int = 1200,
) -> BaseModel:
    """Request JSON from the LLM, validate against ``schema``, and retry once on parse error.

    Args:
        role: Logical model tier (``"fast"``, ``"main"``, or ``"strong"``).
        system: System prompt text.
        user: User prompt text.
        schema: Pydantic model class to validate the JSON response against.
        job_id: Optional job ID for budget accounting.
        max_tokens: Maximum tokens to generate.

    Returns:
        Validated instance of ``schema``.
    """
    error_message = ""
    system_prompt = system
    if "json" not in system_prompt.lower():
        system_prompt = f"{system_prompt}\n\nReturn a valid JSON object matching the requested schema."
    for _ in range(2):
        prompt = (
            user
            if not error_message
            else f"{user}\n\nYour previous reply was invalid ({error_message}). Reply with valid JSON only."
        )
        raw = await complete(role, system_prompt, prompt, json_schema=schema, max_tokens=max_tokens,
                             temperature=0.0, job_id=job_id)
        try:
            return schema.model_validate(extract_json(raw))
        except (ValueError, ValidationError, json.JSONDecodeError) as error:
            error_message = str(error)[:150]
    raise LLMError(f"Invalid JSON from model: {error_message}")


async def stream(
    role: str,
    system: str,
    user: str,
    *,
    max_tokens: int = 1200,
    temperature: float = 0.2,
    job_id: str | None = None,
) -> AsyncIterator[str]:
    """Stream chat completion text deltas with retries and model fallback."""
    models = list(
        dict.fromkeys(
            [
                _roles()[role],
                settings.model_fallback,
                settings.model_fast,
                settings.model_main,
                settings.model_strong,
            ]
        )
    )
    last_error: Exception | None = None

    for model in models:
        for attempt in range(settings.llm_retries):
            kwargs = dict(
                model=model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=90,
                stream=True,
            )
            if model.startswith("groq/"):
                kwargs["api_key"] = settings.groq_api_key
            try:
                async with _semaphore:
                    response = await litellm.acompletion(**kwargs)
                    if job_id:
                        get_budget(job_id).llm_calls += 1
                    async for chunk in response:
                        choices = getattr(chunk, "choices", None) or []
                        if not choices:
                            continue
                        delta = getattr(choices[0], "delta", None)
                        content = getattr(delta, "content", None) if delta is not None else None
                        if content:
                            yield content
                    return
            except litellm.RateLimitError as error:
                last_error = error
                wait = _retry_after(str(error)) or 2 ** (attempt + 1)
                log.warning("Rate limited on %s during stream (wait %.1fs)", model, wait)
                if wait > 45:
                    break
                await asyncio.sleep(wait + 0.5)
                if attempt == settings.llm_retries - 1:
                    break
            except Exception as error:  # noqa: BLE001
                last_error = error
                log.warning("LLM stream error on %s: %s", model, str(error)[:200])
                if _NO_RETRY and isinstance(error, _NO_RETRY):
                    break
                await asyncio.sleep(2**attempt)

    raise LLMError(f"All models failed during stream: {str(last_error)[:200]}")