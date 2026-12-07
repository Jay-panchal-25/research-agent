"""Pure text helpers (no heavy imports, easy to reason about)."""
import json
import re
from urllib.parse import urlparse


def extract_json(raw: str) -> dict:
    """Extract and parse the first JSON object from a raw LLM response string.

    Args:
        raw: Raw model output, possibly wrapped in markdown code fences.

    Returns:
        Parsed JSON object as a dictionary.

    Raises:
        ValueError: If no JSON object delimiters are found.
    """
    cleaned = raw.strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.I)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object found")
    return json.loads(cleaned[start : end + 1])


def norm(text: str) -> str:
    """Normalize quotes, dashes, whitespace, and casing for string comparison.

    Args:
        text: Input string to normalize.

    Returns:
        Normalized lowercase string.
    """
    text = re.sub("[\u201c\u201d\u2018\u2019\"'`]", "", text)
    text = re.sub("[\u2013\u2014]", "-", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def quote_in_text(quote: str, text: str) -> bool:
    """Check whether a quote appears verbatim (after normalization) in source text.

    Args:
        quote: Extracted verbatim quote candidate.
        text: Source passage text to verify against.

    Returns:
        True if the normalized quote is at least 20 characters and occurs in ``text``.
    """
    normalized_quote = norm(quote)
    return len(normalized_quote) >= 20 and normalized_quote in norm(text)


def domain_of(url: str) -> str:
    """Extract the normalized hostname (without leading ``www.``) from a URL.

    Args:
        url: Target URL string.

    Returns:
        Lowercase domain string.
    """
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


_HIGH = ("arxiv.org", "nature.com", "science.org", "who.int", "nih.gov", "acm.org", "ieee.org",
         "springer.com", "sciencedirect.com", "openalex.org", "semanticscholar.org", "pubmed",
         "oecd.org", "worldbank.org", "un.org", "europa.eu")
_LOW = ("medium.com", "blogspot.", "quora.com", "reddit.com", "pinterest.", "facebook.com", "tiktok.com")


def credibility(url: str) -> float:
    """Assign a heuristic credibility score between 0.0 and 1.0 based on domain.

    Args:
        url: Source URL.

    Returns:
        Credibility score (0.9 for academic/gov, 0.85 for curated scholarly domains,
        0.6 for Wikipedia, 0.3 for UGC/social platforms, 0.5 otherwise).
    """
    domain = domain_of(url)
    if domain.endswith((".gov", ".edu")) or ".gov." in domain or ".edu." in domain or ".ac." in domain:
        return 0.9
    if any(high_domain in domain for high_domain in _HIGH):
        return 0.85
    if "wikipedia.org" in domain:
        return 0.6
    if any(low_domain in domain for low_domain in _LOW):
        return 0.3
    return 0.5


def chunk_text(text: str, size: int, overlap: int, max_chunks: int) -> list[str]:
    """Split text into overlapping chunks preferring paragraph or sentence boundaries.

    Args:
        text: Source document text.
        size: Target maximum characters per chunk.
        overlap: Character overlap between consecutive chunks.
        max_chunks: Maximum number of chunks to return.

    Returns:
        List of non-trivial text chunks longer than 80 characters.
    """
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    chunks: list[str] = []
    start_index = 0
    while start_index < len(text) and len(chunks) < max_chunks:
        end = min(start_index + size, len(text))
        if end < len(text):
            window = text[start_index:end]
            cut = max(window.rfind("\n\n"), window.rfind(". "), window.rfind("\n"))
            if cut > size * 0.5:
                end = start_index + cut + 1
        piece = text[start_index:end].strip()
        if len(piece) > 80:
            chunks.append(piece)
        if end >= len(text):
            break
        start_index = max(end - overlap, start_index + 1)
    return chunks


CITE_RE = re.compile(r"\[(\d{1,3}(?:\s*[,;]\s*\d{1,3})*)\]")


def finalize_citations(text: str, sources: list[dict]) -> tuple[str, list[dict]]:
    """Drop invalid ``[n]`` markers and renumber cited sources sequentially from 1.

    Args:
        text: Report markdown containing ``[n]`` citation markers.
        sources: Candidate source dictionaries, each with an ``n`` index key.

    Returns:
        Tuple of ``(renumbered_text, used_sources)``.
    """
    valid = {source["n"]: source for source in sources}
    order: list[int] = []
    for match in CITE_RE.finditer(text):
        for citation_num in map(int, re.findall(r"\d+", match.group(1))):
            if citation_num in valid and citation_num not in order:
                order.append(citation_num)
    if not order:
        order = [source["n"] for source in sources]
    newnum = {old: index + 1 for index, old in enumerate(order)}

    def replace_citation(match):
        nums = [
            newnum[citation_num]
            for citation_num in map(int, re.findall(r"\d+", match.group(1)))
            if citation_num in newnum
        ]
        return "".join(f"[{num}]" for num in dict.fromkeys(nums))

    text = CITE_RE.sub(replace_citation, text)
    references = [{**valid[old], "n": newnum[old]} for old in order]
    return text, references


def references_md(references: list[dict]) -> str:
    """Format used source dictionaries into a markdown references list.

    Args:
        references: Renumbered source dictionaries with ``n``, ``title``, and ``url``.

    Returns:
        Newline-separated markdown reference lines.
    """
    return "\n".join(f"[{ref['n']}] {ref['title']} - {ref['url']}" for ref in references)


def smart_truncate(text: str, limit: int) -> str:
    """Truncate text at the nearest sentence boundary before ``limit`` when possible.

    Args:
        text: The text to truncate.
        limit: Maximum character length.

    Returns:
        The truncated text, cut at a ``". "`` boundary when possible,
        otherwise a hard cut at ``limit``.
    """
    if len(text) <= limit:
        return text
    cut = text.rfind(". ", 0, limit)
    return text[: cut + 1] if cut > limit * 0.5 else text[:limit]


def extract_title(markdown: str, fallback: str) -> str:
    """Extract the top-level ``# `` heading from markdown, falling back to ``fallback``.

    Args:
        markdown: Markdown report text.
        fallback: Fallback title when no H1 heading is present.

    Returns:
        Title string capped at 120 characters.
    """
    for line in markdown.splitlines():
        if line.startswith("# "):
            return smart_truncate(line[2:].strip(), 120) or fallback
    return smart_truncate(fallback, 120)


def md_to_whatsapp(markdown: str) -> str:
    """Convert standard Markdown headings and emphasis to WhatsApp formatting syntax.

    Args:
        markdown: Standard Markdown text.

    Returns:
        WhatsApp-formatted text.
    """
    formatted = re.sub(r"^#{1,6}\s*(.+)$", r"*\1*", markdown, flags=re.M)
    formatted = re.sub(r"\*\*(.+?)\*\*", r"*\1*", formatted)
    formatted = re.sub(r"__(.+?)__", r"_\1_", formatted)
    return formatted.strip()


def _balance_markers(text: str) -> str:
    """Ensure formatting markers (*, _) are properly balanced so WhatsApp renders them cleanly."""
    for marker in ("*", "_", "~"):
        if text.count(marker) % 2 != 0:
            text += marker
    return text


def clean_whatsapp_text(text: str, max_chars: int = 1500) -> str:
    """Format markdown for WhatsApp and truncate cleanly without unclosed markers.

    Args:
        text: Markdown text to format.
        max_chars: Maximum character length for the WhatsApp message.

    Returns:
        Formatted, cleanly truncated WhatsApp-safe text.
    """
    formatted = md_to_whatsapp(text).strip()
    if len(formatted) <= max_chars:
        return _balance_markers(formatted)
    # Cut at the last clean sentence or paragraph boundary before max_chars
    cut = -1
    for separator in ("\n\n", ".\n", ". ", "\n"):
        index = formatted.rfind(separator, 0, max_chars)
        if index > max_chars * 0.5:
            cut = index + len(separator)
            break
    if cut == -1:
        index = formatted.rfind(" ", 0, max_chars)
        cut = index if index > 0 else max_chars
    trimmed = formatted[:cut].strip()
    return _balance_markers(trimmed)


def wrap_untrusted(source_index: int, url: str, text: str) -> str:
    """Wrap web text in ``<untrusted_source>`` tags to mitigate prompt injection.

    Args:
        source_index: 1-based source index referenced by the extractor or follow-up prompt.
        url: Source URL attribute.
        text: Untrusted page passage text.

    Returns:
        XML-delimited untrusted source block.
    """
    safe_text = text.replace("</untrusted_source", "</ untrusted_source")
    safe_url = url.replace(chr(34), "%22")
    return f'<untrusted_source id="{source_index}" url="{safe_url}">\n{safe_text}\n</untrusted_source>'


def mask_phone(phone: str) -> str:
    """Mask all but the last four digits of a phone number for safe display.

    Args:
        phone: Full phone number string.

    Returns:
        Masked phone string.
    """
    return f"***{phone[-4:]}" if len(phone) > 4 else "***"
