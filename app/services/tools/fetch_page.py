import asyncio
import logging
import socket
from urllib.parse import urljoin

import httpx

from app.errors import FetchError
from app.utils.cache import TTLCache
from app.services.tools.pdf_reader import extract_pdf
from app.services.tools.safety import check_url_shape, is_public_ip

log = logging.getLogger(__name__)
MAX_BYTES = 3_000_000
MAX_REDIRECTS = 3
_cache = TTLCache(ttl=3600, max_items=60)


async def assert_public(url: str) -> None:
    """Validate that a URL resolves strictly to public IP addresses (SSRF guard).

    Args:
        url: Target URL to validate.

    Raises:
        FetchError: If the URL is malformed, fails DNS resolution, or resolves to a non-public IP.
    """
    try:
        host, port = check_url_shape(url)
    except ValueError as error:
        raise FetchError(str(error)) from error
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as error:
        raise FetchError("DNS lookup failed") from error
    if not infos or not all(is_public_ip(info[4][0]) for info in infos):
        raise FetchError("blocked: address is not public")


def _extract_html(html: str) -> tuple[str, str]:
    import trafilatura

    text = trafilatura.extract(html, include_comments=False, include_tables=True, favor_recall=True) or ""
    title = ""
    try:
        meta = trafilatura.extract_metadata(html)
        title = (meta.title if meta else "") or ""
    except Exception:  # noqa: BLE001
        pass
    return title, text


async def fetch(url: str) -> dict:
    """Safely download and extract readable text from an HTML page or PDF URL.

    Args:
        url: Target HTTP or HTTPS URL.

    Returns:
        Dictionary containing ``url``, ``title``, and extracted ``text``.

    Raises:
        FetchError: If SSRF checks fail, the request errors, or no readable text is found.
    """
    cached = _cache.get(url)
    if cached:
        return cached
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/pdf;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    try:
        async with httpx.AsyncClient(follow_redirects=False, timeout=httpx.Timeout(15.0), headers=headers) as client:
            current = url
            for _ in range(MAX_REDIRECTS + 1):
                await assert_public(current)
                async with client.stream("GET", current) as response:
                    if response.status_code in (301, 302, 303, 307, 308) and response.headers.get("location"):
                        current = urljoin(current, response.headers["location"])
                        continue
                    if response.status_code >= 400:
                        raise FetchError(f"HTTP {response.status_code}")
                    content_type = response.headers.get("content-type", "").lower()
                    data = bytearray()
                    async for part in response.aiter_bytes():
                        data.extend(part)
                        if len(data) > MAX_BYTES:
                            break
                break
            else:
                raise FetchError("too many redirects")
    except httpx.HTTPError as error:
        raise FetchError(f"{type(error).__name__}: {str(error)[:100]}") from error

    body = bytes(data)
    is_pdf = "pdf" in content_type or current.lower().split("?")[0].endswith(".pdf") or body[:5] == b"%PDF-"
    try:
        if is_pdf:
            title, text = await asyncio.to_thread(extract_pdf, body)
        else:
            title, text = await asyncio.to_thread(_extract_html, body.decode("utf-8", errors="ignore"))
    except Exception as error:  # noqa: BLE001
        raise FetchError(f"parse error: {str(error)[:100]}") from error
    text = text.strip()
    if len(text) < 200:
        raise FetchError("no readable text")
    result = {"url": url, "title": title.strip() or url, "text": text}
    _cache.set(url, result)
    return result
