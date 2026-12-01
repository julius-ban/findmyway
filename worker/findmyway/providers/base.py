"""후보 수집 소스 인터페이스. 후보 수집은 외부 이미지·키워드 검색에 맡긴다 (직접 크롤링 인덱스는 MVP 범위 밖)."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from PIL import Image

from ..translate import Query


@dataclass
class CandidateData:
    platform: str          # aliexpress | 1688 | taobao
    item_id: str
    title_zh: str = ""
    title_ko: str = ""
    price: float = 0.0
    currency: str = "CNY"  # CNY | USD
    shipping: float | None = None       # 현지 배송비, None=모름
    intl_shipping: float | None = None  # 국제 배송비, None=모름
    ship_days: int | None = None
    weight_kg: float | None = None
    image_url: str | None = None
    affiliate_url: str | None = None
    # 공급자가 이미지를 이미 가지고 있으면 다시 내려받지 않는다.
    image: Image.Image | None = field(default=None, repr=False, compare=False)

    @property
    def title(self) -> str:
        return self.title_ko or self.title_zh


class ProviderError(Exception):
    pass


class Provider(ABC):
    name: str

    @abstractmethod
    def search(self, query: Query, image: Image.Image | None, limit: int) -> list[CandidateData]:
        """플랫폼당 상위 N개를 돌려준다."""
