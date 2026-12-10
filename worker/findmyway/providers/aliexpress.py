"""AliExpress 제휴(Affiliate) API 후보 소스.

- 기본은 키워드 검색(aliexpress.affiliate.product.query).
- ALIEXPRESS_IMAGE_SEARCH=on 이면 공식 이미지 검색(aliexpress.affiliate.image.search)을 먼저 쓰고,
  실패하거나 결과가 없으면 키워드 검색으로 넘어간다. (Advanced API 승인 후에도 이 구 API는 별도 권한이 필요하다.)

⚠ 출시 전 검증 필요 (설계서 "후보 수집 소스" 표의 '확인할 것'):
  아래 요청 파라미터·응답 필드는 공개 문서 기준이며 실제 앱 키로 확인하지 못했다.
  특히 이미지 검색의 파일 업로드 방식(image_file_bytes 멀티파트)과 호출 한도를 키 발급 후 확인할 것.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import logging
import time

import requests
from PIL import Image

from ..config import Config
from ..translate import Query
from .base import CandidateData, Provider, ProviderError

log = logging.getLogger(__name__)

ENDPOINT = "https://api-sg.aliexpress.com/sync"
FIELDS = "product_id,product_title,target_sale_price,product_main_image_url,promotion_link"
IMAGE_MAX_SIDE = 800


def sign(params: dict[str, str], secret: str) -> str:
    """TOP 프로토콜 서명: 키 정렬 → key+value 이어붙임 → HMAC-SHA256 → 대문자 hex. (파일 필드는 서명에서 제외)"""
    base = "".join(f"{k}{params[k]}" for k in sorted(params))
    return hmac.new(secret.encode(), base.encode(), hashlib.sha256).hexdigest().upper()


def encode_image(img: Image.Image) -> bytes:
    im = img.convert("RGB")
    im.thumbnail((IMAGE_MAX_SIDE, IMAGE_MAX_SIDE))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def parse_products(body: dict) -> list[CandidateData]:
    """응답 래퍼 키(…_response)가 메서드마다 다르므로 첫 *_response 를 찾아 products 를 꺼낸다."""
    if "error_response" in body:
        raise ProviderError(f"aliexpress error: {body['error_response'].get('msg')}")
    wrapper = next((v for k, v in body.items() if k.endswith("_response") and isinstance(v, dict)), {})
    result = (wrapper.get("resp_result") or {}).get("result") or {}
    products = (result.get("products") or {}).get("product") or []
    out: list[CandidateData] = []
    for p in products:
        try:
            price = float(p["target_sale_price"])
        except (KeyError, TypeError, ValueError):
            continue
        out.append(CandidateData(
            platform="aliexpress",
            item_id=str(p["product_id"]),
            title_ko=p.get("product_title", ""),
            price=price,
            currency="USD",
            image_url=p.get("product_main_image_url"),
            affiliate_url=p.get("promotion_link"),
        ))
    return out


class AliExpressProvider(Provider):
    name = "aliexpress"

    def __init__(self, cfg: Config):
        if not (cfg.ali_app_key and cfg.ali_app_secret):
            raise ProviderError("ALIEXPRESS_APP_KEY / ALIEXPRESS_APP_SECRET 이 필요합니다")
        self.cfg = cfg

    def _call(self, method: str, extra: dict[str, str], files: dict | None = None) -> list[CandidateData]:
        params = {
            "app_key": self.cfg.ali_app_key,
            "timestamp": str(int(time.time() * 1000)),
            "sign_method": "sha256",
            "method": method,
            "target_currency": "USD",
            "target_language": "KO",
            "tracking_id": self.cfg.ali_tracking_id,
            "fields": FIELDS,
            **extra,
        }
        params["sign"] = sign(params, self.cfg.ali_app_secret)
        try:
            r = requests.post(ENDPOINT, data=params, files=files, timeout=self.cfg.http_timeout)
            r.raise_for_status()
            return parse_products(r.json())
        except (requests.RequestException, ValueError) as e:
            raise ProviderError(f"aliexpress request failed: {e}") from e

    def search_by_image(self, image: Image.Image, limit: int) -> list[CandidateData]:
        return self._call(
            "aliexpress.affiliate.image.search",
            {"shipping_country": "KR", "product_cnt": str(min(limit, 50))},
            files={"image_file_bytes": ("query.jpg", encode_image(image), "image/jpeg")},
        )

    def search_by_keyword(self, query: Query, limit: int) -> list[CandidateData]:
        return self._call(
            "aliexpress.affiliate.product.query",
            {"keywords": query.query_en or query.text_ko, "page_size": str(min(limit, 50)), "ship_to_country": "KR"},
        )

    def search(self, query: Query, image: Image.Image | None, limit: int) -> list[CandidateData]:
        if image is not None and self.cfg.ali_image_search:
            try:
                found = self.search_by_image(image, limit)
                if found:
                    return found
                log.info("aliexpress image search returned nothing; falling back to keywords")
            except ProviderError as e:
                log.warning("aliexpress image search failed (%s); falling back to keywords", e)
        return self.search_by_keyword(query, limit)
