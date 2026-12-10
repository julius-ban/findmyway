"""PostgreSQL 접근 (워커 쪽)."""
from __future__ import annotations

from pathlib import Path

import psycopg

from . import phash as ph
from .config import Config
from .providers.base import CandidateData

SCHEMA_LOCK = 7203001  # API 와 같은 advisory lock


def connect(cfg: Config) -> psycopg.Connection:
    return psycopg.connect(cfg.database_url, autocommit=True)


def migrate(cfg: Config) -> None:
    sql = Path(cfg.schema_path).read_text(encoding="utf-8")
    with connect(cfg) as c:
        c.execute("SELECT pg_advisory_lock(%s)", (SCHEMA_LOCK,))
        try:
            c.execute(sql)
        finally:
            c.execute("SELECT pg_advisory_unlock(%s)", (SCHEMA_LOCK,))


# ---- search_job

def get_job(c: psycopg.Connection, job_id: str) -> dict | None:
    row = c.execute(
        "SELECT id::text, input_type, input_ref, input_hint, input_price, status, created_at FROM search_job WHERE id=%s::uuid",
        (job_id,),
    ).fetchone()
    if not row:
        return None
    return dict(zip(("id", "input_type", "input_ref", "input_hint", "input_price", "status", "created_at"), row))


def set_running(c: psycopg.Connection, job_id: str) -> bool:
    """queued → running 을 원자적으로. 이미 다른 워커가 잡았으면 False."""
    cur = c.execute("UPDATE search_job SET status='running' WHERE id=%s::uuid AND status='queued'", (job_id,))
    return cur.rowcount == 1


def finish_job(c: psycopg.Connection, job_id: str, source_id: int, latency_ms: int, code: str | None = None) -> None:
    c.execute(
        "UPDATE search_job SET status='done', result_source_id=%s, latency_ms=%s, error_code=%s WHERE id=%s::uuid",
        (source_id, latency_ms, code, job_id),
    )


def fail_job(c: psycopg.Connection, job_id: str, code: str, message: str, latency_ms: int) -> None:
    c.execute(
        "UPDATE search_job SET status='failed', error_code=%s, error=%s, latency_ms=%s WHERE id=%s::uuid",
        (code, message, latency_ms, job_id),
    )


def stale_job_ids(c: psycopg.Connection, older_than_seconds: int) -> list[str]:
    """큐 유실·워커 중단으로 멈춘 작업. 재기동 시 다시 큐에 넣는다."""
    rows = c.execute(
        "UPDATE search_job SET status='queued' "
        "WHERE status IN ('queued','running') AND created_at < now() - make_interval(secs => %s) "
        "RETURNING id::text",
        (older_than_seconds,),
    ).fetchall()
    return [r[0] for r in rows]


# ---- source_product / 캐시

def upsert_source(c: psycopg.Connection, s, image_phash: int | None) -> int:
    """국내 상품을 저장한다. URL이 같으면 최신 값으로 갱신하고 이전 매칭은 지운다(재매칭)."""
    params = (
        s.platform, s.url, s.title, s.price_krw, s.shipping_krw, s.category, s.image_url,
        ph.to_hex(image_phash) if image_phash is not None else None,
    )
    if s.url:
        row = c.execute(
            """INSERT INTO source_product (platform,url,title,price_krw,shipping_krw,category,image_url,image_phash)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (url) WHERE url IS NOT NULL DO UPDATE SET
                 title=EXCLUDED.title, price_krw=EXCLUDED.price_krw, shipping_krw=EXCLUDED.shipping_krw,
                 category=EXCLUDED.category, image_url=EXCLUDED.image_url, image_phash=EXCLUDED.image_phash,
                 fetched_at=now()
               RETURNING id""",
            params,
        ).fetchone()
        c.execute("DELETE FROM match WHERE source_id=%s", (row[0],))
        return row[0]
    row = c.execute(
        """INSERT INTO source_product (platform,url,title,price_krw,shipping_krw,category,image_url,image_phash)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        params,
    ).fetchone()
    return row[0]


def find_cached_by_phash(c: psycopg.Connection, image_phash: int, max_hamming: int, ttl_hours: float, exclude_id: int) -> int | None:
    """이미 매칭된 상품을 이미지 해시로 찾는다 (해밍 거리 ≤ max_hamming, TTL 이내)."""
    row = c.execute(
        """SELECT sp.id FROM source_product sp
           WHERE sp.id <> %s AND sp.image_phash IS NOT NULL
             AND sp.fetched_at > now() - make_interval(secs => %s)
             AND bit_count(('x'||sp.image_phash)::bit(64) # ('x'||%s)::bit(64)) <= %s
             AND EXISTS (SELECT 1 FROM match m WHERE m.source_id = sp.id)
           ORDER BY bit_count(('x'||sp.image_phash)::bit(64) # ('x'||%s)::bit(64)), sp.fetched_at DESC
           LIMIT 1""",
        (exclude_id, ttl_hours * 3600, ph.to_hex(image_phash), max_hamming, ph.to_hex(image_phash)),
    ).fetchone()
    return row[0] if row else None


def copy_matches(c: psycopg.Connection, from_source: int, to_source: int) -> int:
    cur = c.execute(
        """INSERT INTO match (source_id,candidate_id,score,tier,sim_img,sim_text,spec_ok,rank)
           SELECT %s,candidate_id,score,tier,sim_img,sim_text,spec_ok,rank FROM match WHERE source_id=%s
           ON CONFLICT (source_id, candidate_id) DO NOTHING""",
        (to_source, from_source),
    )
    return cur.rowcount


# ---- candidate / match

def upsert_candidate(c: psycopg.Connection, d: CandidateData) -> int:
    row = c.execute(
        """INSERT INTO candidate (platform,item_id,title_zh,title_ko,price,currency,shipping,intl_shipping,
                                  ship_days,weight_kg,image_url,affiliate_url)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (platform,item_id) DO UPDATE SET
             title_zh=EXCLUDED.title_zh, title_ko=EXCLUDED.title_ko, price=EXCLUDED.price, currency=EXCLUDED.currency,
             shipping=EXCLUDED.shipping, intl_shipping=EXCLUDED.intl_shipping, ship_days=EXCLUDED.ship_days,
             weight_kg=EXCLUDED.weight_kg, image_url=EXCLUDED.image_url, affiliate_url=EXCLUDED.affiliate_url
           RETURNING id""",
        (d.platform, d.item_id, d.title_zh, d.title_ko, d.price, d.currency, d.shipping, d.intl_shipping,
         d.ship_days, d.weight_kg, d.image_url, d.affiliate_url),
    ).fetchone()
    return row[0]


def insert_match(c: psycopg.Connection, source_id: int, candidate_id: int, sc, rank: int) -> None:
    c.execute(
        """INSERT INTO match (source_id,candidate_id,score,tier,sim_img,sim_text,spec_ok,rank)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (source_id,candidate_id) DO UPDATE SET score=EXCLUDED.score, tier=EXCLUDED.tier,
             sim_img=EXCLUDED.sim_img, sim_text=EXCLUDED.sim_text, spec_ok=EXCLUDED.spec_ok, rank=EXCLUDED.rank""",
        (source_id, candidate_id, sc.score, sc.tier, sc.sim_img, sc.sim_text, sc.spec_ok, rank),
    )
