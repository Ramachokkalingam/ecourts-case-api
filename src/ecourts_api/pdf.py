"""Court order PDFs: read text, and return them without breaking Lambda's 6 MB limit.

A synchronous Lambda response (request plus response) is capped at 6 MB, and
base64 grows a file by a third. So anything that would encode past the inline
limit goes to S3, and the API returns a presigned link instead.
"""

from __future__ import annotations

import base64

INLINE_LIMIT_CHARS = 4_500_000  # leaves room for the JSON around it under 6 MB


def extract_text(pdf_bytes: bytes) -> list[str]:
    """Return the text of each page. Scanned PDFs come back as empty strings."""
    import pymupdf

    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        return [page.get_text() for page in doc]


def package_pdf(pdf_bytes: bytes, key: str, store=None, inline_limit: int = INLINE_LIMIT_CHARS):
    encoded_len = 4 * ((len(pdf_bytes) + 2) // 3)
    if encoded_len <= inline_limit:
        return {
            "delivery": "inline",
            "content_base64": base64.b64encode(pdf_bytes).decode("ascii"),
        }
    if store is None:
        raise ValueError("PDF too large to return inline and no S3 store is configured")
    return {"delivery": "s3_presigned_url", "url": store.put(key, pdf_bytes)}
