from app.utils.text import smart_truncate

MAX_PAGES = 40


def extract_pdf(data: bytes) -> tuple[str, str]:
    """Extract the document title and text from PDF bytes (up to ``MAX_PAGES`` pages).

    Args:
        data: Raw PDF file bytes.

    Returns:
        Tuple of ``(title, extracted_text)``.
    """
    import pymupdf

    document = pymupdf.open(stream=data, filetype="pdf")
    try:
        title = (document.metadata or {}).get("title") or ""
        pages = [document[page_index].get_text() for page_index in range(min(len(document), MAX_PAGES))]
    finally:
        document.close()
    text = "\n".join(pages)
    if not title:
        fallback_line = next((line.strip() for line in text.splitlines() if len(line.strip()) > 10), "PDF document")
        title = smart_truncate(fallback_line, 120)
    return title, text
