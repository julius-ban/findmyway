"""카테고리 판정, 지원 제외 카테고리, 브랜드 필터.

카테고리 코드는 API 의 cost 패키지(api/internal/cost/rates.go)와 같아야 한다.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

GENERAL = "general"

# 순서가 우선순위다 (앞에서 먼저 맞으면 그 카테고리).
_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("kids", ("유아", "아동", "아기", "신생아", "베이비", "키즈", "어린이", "장난감", "완구")),
    ("shoes", ("운동화", "슬리퍼", "샌들", "부츠", "로퍼", "스니커즈", "구두", "실내화")),
    ("clothing", ("티셔츠", "후드", "맨투맨", "바지", "청바지", "원피스", "자켓", "재킷", "코트", "패딩",
                  "니트", "가디건", "양말", "레깅스", "셔츠", "블라우스", "스커트", "치마", "잠옷", "속옷", "모자")),
    ("furniture", ("책상", "의자", "선반", "수납장", "소파", "침대", "테이블", "행거", "서랍", "책장", "옷장", "거치대 책상")),
    ("electronics", ("충전기", "케이블", "이어폰", "헤드폰", "블루투스", "보조배터리", "스피커", "무선", "led", "조명", "전기",
                     "usb", "마우스", "키보드", "선풍기", "가습기", "전자")),
    ("kitchen", ("프라이팬", "냄비", "텀블러", "도마", "식기", "컵", "접시", "수저", "주방", "밀폐용기", "보틀", "그릇")),
    ("home", ("수납", "정리", "욕실", "청소", "걸이", "매트", "커튼", "쿠션", "이불", "베개", "바구니", "박스", "생활")),
]

# MVP 검색 대상에서 뺀다: 목록통관 배제 품목 (건강기능식품·의약품).
_UNSUPPORTED = ("건강기능식품", "영양제", "비타민", "프로바이오틱스", "유산균", "오메가3", "의약품", "약품", "처방", "콘택트렌즈")


def classify(title: str) -> str:
    t = title.lower()
    for cat, words in _RULES:
        if any(w in t for w in words):
            return cat
    return GENERAL


def is_unsupported(title: str) -> bool:
    t = title.lower()
    return any(w in t for w in _UNSUPPORTED)


@lru_cache(maxsize=1)
def _brands() -> tuple[str, ...]:
    path = Path(__file__).with_name("brands.txt")
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip().lower()
        if line and not line.startswith("#"):
            out.append(line)
    return tuple(out)


_latin = re.compile(r"[a-z]")


def brand_of(text: str) -> str | None:
    """브랜드 목록에 걸리면 그 이름을 돌려준다. 영문 브랜드는 단어 경계로 비교한다."""
    t = text.lower()
    for b in _brands():
        if _latin.search(b) and b.isascii():
            if re.search(rf"(?<![a-z0-9]){re.escape(b)}(?![a-z0-9])", t):
                return b
        elif b in t:
            return b
    return None
