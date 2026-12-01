"""e2e 테스트용 워커 실행기.

쿠팡·네이버 실제 페이지는 수집이 막히거나 네트워크가 없을 수 있으므로,
이 호스트로 가는 HTTP 요청만 가짜 상품 페이지로 바꿔 끼우고 나머지(큐·파이프라인·DB)는 실제 코드로 돌린다.

    python -m tests.e2e_worker
"""
from __future__ import annotations

import io
import json

import requests
from PIL import Image, ImageDraw

from findmyway import main


def product_image() -> bytes:
    im = Image.new("RGB", (240, 240), (240, 240, 240))
    d = ImageDraw.Draw(im)
    d.ellipse((30, 30, 170, 190), fill=(200, 40, 40))
    d.rectangle((100, 110, 220, 220), fill=(30, 60, 180))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


PAGES = {
    "/vp/products/1001": ("[무료배송] 접이식 수납박스 대형 30L - 쿠팡!", 32900),
    "/vp/products/1002": ("나이키 에어맥스 운동화 270", 129000),
    "/vp/products/1003": ("종합 비타민 90정 영양제", 25900),
    "/vp/products/1004": ("원목 책상 120x60cm 서재용", 99000),
}


class _Raw(io.BytesIO):
    """urllib3 HTTPResponse.read 시그니처(decode_content)를 흉내 낸다."""

    def read(self, amt=None, decode_content=None):  # noqa: ARG002
        return super().read(amt)


class FakeResponse:
    def __init__(self, url: str, status: int, text: str = "", body: bytes = b""):
        self.url, self.status_code, self.text = url, status, text
        self.raw = _Raw(body)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def fake_get(self_or_url, url=None, **kwargs):
    u = url if url is not None else self_or_url
    if u.startswith("https://img.example/"):
        return FakeResponse(u, 200, body=product_image())
    if u.startswith("https://www.coupang.com/"):
        path = u.split("coupang.com", 1)[1].split("?")[0]
        if path in PAGES:
            title, price = PAGES[path]
            ld = {"@context": "https://schema.org", "@type": "Product", "name": title,
                  "image": ["https://img.example/p.png"],
                  "offers": {"@type": "Offer", "price": f"{price:,}", "priceCurrency": "KRW",
                             "shippingDetails": {"shippingRate": {"value": 0}}}}
            html = f'<html><head><script type="application/ld+json">{json.dumps(ld, ensure_ascii=False)}</script></head></html>'
            return FakeResponse(u, 200, text=html)
        return FakeResponse(u, 404)
    raise requests.ConnectionError(f"e2e: unexpected network access to {u}")


requests.Session.get = lambda self, url, **kw: fake_get(url, **kw)  # type: ignore[method-assign]
requests.get = lambda url, **kw: fake_get(url, **kw)  # type: ignore[assignment]

if __name__ == "__main__":
    main.main()
