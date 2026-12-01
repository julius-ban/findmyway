"""개발·데모용 가짜 후보 소스.

실제 플랫폼 API 키 없이 전체 흐름(검색 → 재랭킹 → 총비용 카드)을 돌려 보기 위한 것이다.
item_id 가 "mock-" 으로 시작하며 API 가 `demo: true` 로 표시하고, 화면에 "샘플 데이터" 띠가 붙는다.
운영 환경에서는 PROVIDERS 에 mock 을 넣지 않는다.
"""
from __future__ import annotations

import hashlib
import re

from PIL import Image, ImageChops, ImageFilter, ImageOps

from ..translate import Query
from .base import CandidateData, Provider

DEMO_PREFIX = "mock-"

# 원화 국내가 대비 해외 판매가 비율. 동일품은 크게 싸고, 변형품은 조금 덜 싸다.
_CNY_KRW = 195.0


def _id(title: str, idx: int) -> str:
    return DEMO_PREFIX + hashlib.sha1(f"{title}|{idx}".encode()).hexdigest()[:10]


def _bump_numbers(text: str, factor: float) -> str:
    """제목 속 첫 숫자(규격)를 바꿔 규격이 다른 변형품을 만든다."""
    return re.sub(r"\d+", lambda m: str(max(1, round(int(m.group(0)) * factor))), text, count=1)


class MockProvider(Provider):
    name = "mock"

    def search(self, query: Query, image: Image.Image | None, limit: int) -> list[CandidateData]:
        base_title = query.title_ko
        krw = query.price_krw or 20000

        def cny(ratio: float) -> float:
            return round(krw * ratio / _CNY_KRW, 2)

        variants: list[tuple[str, float, Image.Image | None, int | None]] = []
        if image is not None:
            w, h = image.size
            same = image.resize((max(8, int(w * 0.9)), max(8, int(h * 0.9)))).filter(ImageFilter.GaussianBlur(0.6))
            near = image.crop((int(w * 0.04), int(h * 0.04), int(w * 0.96), int(h * 0.96)))
            other1 = ImageOps.invert(image.convert("RGB")).transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            other2 = ImageChops.offset(ImageOps.invert(image.convert("RGB")), w // 3, h // 5)
        else:
            same = near = other1 = other2 = None  # type: ignore[assignment]

        variants = [
            (base_title, 0.34, same, 14),                                   # 동일품
            (_bump_numbers(base_title, 1.3), 0.38, near, 9),               # 규격이 다른 비슷한 상품
            (" ".join(base_title.split()[:2]) + " 세트", 0.30, other1, 21),  # 다른 상품
            (base_title + " 프리미엄", 1.35, same, 12),                      # 국내가보다 비쌈 → 가격 타당성 감점
            (base_title + " 샘플", 0.02, near, 30),                         # 국내가의 1/20 미만 → 감점
        ]
        out: list[CandidateData] = []
        for i, (title, ratio, img, days) in enumerate(variants[:limit]):
            item = _id(base_title, i)
            out.append(CandidateData(
                platform="aliexpress" if i % 2 == 0 else "1688",
                item_id=item,
                title_zh=f"[样品] {title}",
                title_ko=title,
                price=cny(ratio),
                currency="CNY",
                shipping=3.0,
                intl_shipping=None,  # 모름 → API 가 카테고리·무게별 기본값 사용
                ship_days=days,
                image_url=None,
                affiliate_url=f"https://example.com/demo-affiliate/{item}",
                image=img,
            ))
        return out
