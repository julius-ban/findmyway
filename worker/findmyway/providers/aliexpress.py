"""AliExpress 제휴(Affiliate) API 후보 소스.

⚠ 출시 전 검증 필요 (설계서 "후보 수집 소스" 표의 '확인할 것'):
  - 이미지 검색 지원 여부와 호출 한도 → 여기서는 키워드 검색(aliexpress.affiliate.product.query)만 쓴다.
  - 아래 요청·응답 필드는 공개 문서 기준이며 실제 앱 키로 확인하지 못했다.
"""
from __future__ import annotations

import hashlib
import hmac
import time

import requests
from PIL import Image

from ..config import Config
from ..translate import Query
from .base import CandidateData, Provider, ProviderError

ENDPOINT = "https://api-sg.aliexpress.com/sync"


def sign(params: dict[str, str], secret: str) -> str:
    """TOP 프로토콜 서명: 키 정렬 → key+value 이어붙임 → HMAC-SHA256 → 대문자 hex."""
    base = "".join(f"{k}{params[k]}" for k in sorted(params))
    return hmac.new(secret.encode(), base.encode(), hashlib.sha256).hexdigest().upper()


class AliExpressProvider(Provider):
    name = "aliexpress"

    def __init__(self, cfg: Config):
        if not (cfg.ali_app_key and cfg.ali_app_secret):
            raise ProviderError("ALIEXPRESS_APP_KEY / ALIEXPRESS_APP_SECRET 이 필요합니다")
        self.cfg = cfg

    def search(self, query: Query, image: Image.Image | None, limit: int) -> list[CandidateData]:
        kw = query.query_en or query.text_ko
        params = {
            "app_key": self.cfg.ali_app_key,
            "timestamp": str(int(time.time() * 1000)),
            "sign_method": "sha256",
            "method": "aliexpress.affiliate.product.query",
            "keywords": kw,
            "page_size": str(min(limit, 50)),
            "target_currency": "USD",
            "target_language": "KO",
            "ship_to_country": "KR",
            "tracking_id": self.cfg.ali_tracking_id,
            "fields": "product_id,product_title,target_sale_price,product_main_image_url,promotion_link",
        }
        params["sign"] = sign(params, self.cfg.ali_app_secret)
        try:
            r = requests.post(ENDPOINT, data=params, timeout=self.cfg.http_timeout)
            r.raise_for_status()
            body = r.json()
        except (requests.RequestException, ValueError) as e:
            raise ProviderError(f"aliexpress request failed: {e}") from e

        if "error_response" in body:
            raise ProviderError(f"aliexpress error: {body['error_response'].get('msg')}")
        res = (body.get("aliexpress_affiliate_product_query_response") or {}).get("resp_result") or {}
        products = (((res.get("result") or {}).get("products") or {}).get("product")) or []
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
