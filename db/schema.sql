-- 원가 찾기 서비스 MVP 스키마 (설계서 "데이터 모델과 API" 절)
-- 모든 문장은 idempotent: API·워커가 시작할 때 실행해도 안전하다.

CREATE TABLE IF NOT EXISTS source_product (
    id            BIGSERIAL PRIMARY KEY,
    platform      TEXT        NOT NULL,              -- coupang | naver | screenshot
    url           TEXT,                              -- 정규화된 URL (스크린샷이면 NULL)
    title         TEXT        NOT NULL,
    price_krw     INTEGER     NOT NULL,
    shipping_krw  INTEGER     NOT NULL DEFAULT 0,
    category      TEXT        NOT NULL DEFAULT 'general',
    image_url     TEXT,
    image_phash   TEXT,                              -- 64bit hex
    fetched_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS source_product_url_uq ON source_product (url) WHERE url IS NOT NULL;
CREATE INDEX IF NOT EXISTS source_product_phash_idx ON source_product (image_phash);

CREATE TABLE IF NOT EXISTS candidate (
    id            BIGSERIAL PRIMARY KEY,
    platform      TEXT        NOT NULL,              -- aliexpress | 1688 | taobao
    item_id       TEXT        NOT NULL,
    title_zh      TEXT        NOT NULL DEFAULT '',
    title_ko      TEXT        NOT NULL DEFAULT '',
    price         NUMERIC(12,2) NOT NULL,
    currency      TEXT        NOT NULL,              -- CNY | USD
    shipping      NUMERIC(12,2),                     -- 현지(중국 내) 배송비, NULL=알 수 없음(기본값 사용)
    intl_shipping NUMERIC(12,2),                     -- 국제 배송비, NULL=알 수 없음(기본값 사용)
    ship_days     INTEGER,
    weight_kg     NUMERIC(8,3),
    image_url     TEXT,
    affiliate_url TEXT,
    UNIQUE (platform, item_id)
);

CREATE TABLE IF NOT EXISTS match (
    id            BIGSERIAL PRIMARY KEY,
    source_id     BIGINT      NOT NULL REFERENCES source_product(id) ON DELETE CASCADE,
    candidate_id  BIGINT      NOT NULL REFERENCES candidate(id) ON DELETE CASCADE,
    score         REAL        NOT NULL,
    tier          TEXT        NOT NULL,              -- high | medium | lookalike
    sim_img       REAL        NOT NULL,
    sim_text      REAL        NOT NULL,
    spec_ok       REAL        NOT NULL,              -- 0..1 (0.5 = 판단 불가)
    rank          INTEGER     NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source_id, candidate_id)
);
CREATE INDEX IF NOT EXISTS match_source_idx ON match (source_id, rank);

CREATE TABLE IF NOT EXISTS cost_quote (
    match_id      BIGINT PRIMARY KEY REFERENCES match(id) ON DELETE CASCADE,
    fx_rate       REAL        NOT NULL,              -- CNY→KRW 또는 USD→KRW (후보 통화 기준)
    duty_est      INTEGER     NOT NULL,
    vat_est       INTEGER     NOT NULL,
    total_krw     INTEGER     NOT NULL,
    saving_krw    INTEGER     NOT NULL,
    badges        TEXT[]      NOT NULL DEFAULT '{}',
    quoted_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS feedback (
    id            BIGSERIAL PRIMARY KEY,
    match_id      BIGINT      NOT NULL REFERENCES match(id) ON DELETE CASCADE,
    user_hash     TEXT        NOT NULL,
    is_same       BOOLEAN     NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (match_id, user_hash)
);

CREATE TABLE IF NOT EXISTS search_job (
    id               UUID PRIMARY KEY,
    input_type       TEXT        NOT NULL,           -- link | image
    input_ref        TEXT        NOT NULL,           -- 정규화 URL 또는 업로드 파일 경로
    input_hint       TEXT,                           -- 스크린샷일 때 사용자가 적은 상품명(선택)
    status           TEXT        NOT NULL DEFAULT 'queued', -- queued|running|done|failed
    result_source_id BIGINT      REFERENCES source_product(id),
    error            TEXT,
    error_code       TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    latency_ms       INTEGER
);

CREATE TABLE IF NOT EXISTS click_log (
    id          BIGSERIAL PRIMARY KEY,
    match_id    BIGINT      NOT NULL REFERENCES match(id) ON DELETE CASCADE,
    target      TEXT        NOT NULL,               -- overseas | domestic
    user_hash   TEXT        NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 링크를 못 읽었을 때 사용자가 직접 적은 가격 (상품명은 input_hint)
ALTER TABLE search_job ADD COLUMN IF NOT EXISTS input_price INTEGER;
