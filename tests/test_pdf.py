import base64

import pymupdf
import pytest

from ecourts_api.pdf import extract_text, package_pdf


def make_pdf(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def test_extract_text():
    pages = extract_text(make_pdf("Order dated 01-01-2024"))
    assert "Order dated 01-01-2024" in pages[0]


def test_small_pdf_is_inline():
    data = make_pdf("small")
    out = package_pdf(data, "k")
    assert out["delivery"] == "inline"
    assert base64.b64decode(out["content_base64"]) == data


def test_large_pdf_goes_to_s3():
    class Store:
        def put(self, key, data):
            return f"https://signed/{key}"

    out = package_pdf(b"x" * 300, "orders/9.pdf", store=Store(), inline_limit=100)
    assert out == {"delivery": "s3_presigned_url", "url": "https://signed/orders/9.pdf"}


def test_large_pdf_without_store_fails_loudly():
    with pytest.raises(ValueError, match="too large"):
        package_pdf(b"x" * 300, "k", inline_limit=100)
