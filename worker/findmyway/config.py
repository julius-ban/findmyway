"""환경 변수 설정."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Config:
    database_url: str = os.environ.get(
        "DATABASE_URL", "postgresql://findmyway:findmyway@localhost:5432/findmyway"
    )
    redis_url: str = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
    schema_path: str = os.environ.get("SCHEMA_PATH", "../db/schema.sql")
    queue_key: str = "fmw:jobs"
    concurrency: int = int(_f("WORKER_CONCURRENCY", 4))

    # 후보 소스. "mock"은 개발용 샘플 데이터 — 운영에서는 켜지 않는다.
    providers: tuple[str, ...] = tuple(
        p.strip() for p in os.environ.get("PROVIDERS", "mock").split(",") if p.strip()
    )

    # 입력 정규화
    http_timeout: float = _f("HTTP_TIMEOUT", 8.0)
    user_agent: str = os.environ.get(
        "FETCH_USER_AGENT",
        "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Mobile Safari/537.36",
    )
    ocr_provider: str = os.environ.get("OCR_PROVIDER", "none")  # none | tesseract

    # 재랭킹: S = w1·sim_img + w2·sim_text + w3·spec − w4·penalty (설계서 수식)
    # 가중치는 처음에 수동. 사용자 피드백이 1,000건쯤 쌓이면 로지스틱 회귀로 다시 맞춘다.
    w_img: float = _f("W_IMG", 0.50)
    w_text: float = _f("W_TEXT", 0.25)
    w_spec: float = _f("W_SPEC", 0.15)
    w_penalty: float = _f("W_PENALTY", 0.30)
    tier_high: float = _f("TIER_HIGH", 0.70)    # S ≥ → "같은 제품일 가능성 높음"
    tier_medium: float = _f("TIER_MEDIUM", 0.50)  # S ≥ → "비슷한 제품"; 미만은 "유사품"
    embedder: str = os.environ.get("EMBEDDER", "phash")  # phash | clip
    max_results: int = int(_f("MAX_RESULTS", 5))  # 최적 후보 1 + 다른 후보 4

    # 가격 타당성 검사용 대략 환율 (정확한 환율은 API 가 조회 시점에 다시 계산한다)
    approx_cny_krw: float = _f("APPROX_CNY_KRW", 195)
    approx_usd_krw: float = _f("APPROX_USD_KRW", 1400)

    # LLM 키워드 추출·번역 (없으면 규칙 기반)
    anthropic_api_key: str = os.environ.get("ANTHROPIC_API_KEY", "")
    llm_model: str = os.environ.get("LLM_MODEL", "claude-haiku-5-5")

    # AliExpress 제휴 API
    ali_app_key: str = os.environ.get("ALIEXPRESS_APP_KEY", "")
    ali_app_secret: str = os.environ.get("ALIEXPRESS_APP_SECRET", "")
    ali_tracking_id: str = os.environ.get("ALIEXPRESS_TRACKING_ID", "")
    # 공식 이미지 검색(affiliate.image.search)은 권한이 열린 뒤에만 켠다. 꺼져 있으면 키워드 검색만 쓴다.
    ali_image_search: bool = os.environ.get("ALIEXPRESS_IMAGE_SEARCH", "off").lower() in ("1", "true", "on", "yes")

    phash_cache_hamming: int = int(_f("PHASH_CACHE_HAMMING", 2))
    cache_ttl_hours: float = _f("CACHE_TTL_HOURS", 24)


def load() -> Config:
    return Config()
