"""2단계 보조: 한국어 상품명 → 핵심 속성 키워드(소재·규격·형태)와 중국어·영어 검색어.

LLM(ANTHROPIC_API_KEY)이 있으면 LLM 으로, 없으면 규칙 기반으로 홍보 문구만 걷어낸다.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass

import requests

from .config import Config

log = logging.getLogger(__name__)


@dataclass
class Query:
    title_ko: str
    keywords_ko: list[str]
    query_zh: str | None = None
    query_en: str | None = None
    price_krw: int = 0       # 국내가 (가격 타당성·샘플 데이터용)
    category: str = "general"

    @property
    def text_ko(self) -> str:
        return " ".join(self.keywords_ko) or self.title_ko


_PROMO = re.compile(
    r"(무료\s*배송|당일\s*발송|특가|할인|이벤트|공식|정품|국내\s*배송|사은품|\d+\+\d+|증정|최저가|인기|추천|베스트|hot|new)",
    re.I,
)


def rule_keywords(title: str) -> list[str]:
    t = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", title)
    t = _PROMO.sub(" ", t)
    t = re.sub(r"[^\w\s가-힣.×xX*]", " ", t)
    words = [w for w in t.split() if len(w) >= 2 or w.isdigit()]
    return words[:8]


_SYSTEM = (
    "너는 쇼핑 검색어 변환기다. 한국어 상품명을 받아 JSON 한 개만 출력한다. "
    '형식: {"keywords_ko": [핵심 속성 키워드(소재, 규격, 형태)만, 홍보 문구·브랜드 제외, 최대 6개], '
    '"query_zh": "같은 상품을 1688/타오바오에서 찾기 위한 간체 중국어 검색어", '
    '"query_en": "AliExpress 검색용 영어 검색어"}'
)


def _llm(title: str, cfg: Config) -> dict | None:
    try:
        r = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": cfg.anthropic_api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": cfg.llm_model,
                "max_tokens": 300,
                "system": _SYSTEM,
                "messages": [{"role": "user", "content": title}],
            },
            timeout=10,
        )
        r.raise_for_status()
        text = "".join(b.get("text", "") for b in r.json().get("content", []))
        m = re.search(r"\{.*\}", text, re.S)
        return json.loads(m.group(0)) if m else None
    except Exception as e:  # LLM 실패는 검색을 막지 않는다
        log.warning("llm keyword extraction failed: %s", e)
        return None


def build_query(title: str, cfg: Config) -> Query:
    kw = rule_keywords(title)
    q = Query(title_ko=title, keywords_ko=kw)
    if cfg.anthropic_api_key:
        d = _llm(title, cfg)
        if d:
            ks = [str(k) for k in d.get("keywords_ko") or [] if str(k).strip()]
            q.keywords_ko = ks[:6] or kw
            q.query_zh = (d.get("query_zh") or None)
            q.query_en = (d.get("query_en") or None)
    return q
