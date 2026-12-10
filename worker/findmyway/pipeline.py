"""매칭 파이프라인: 입력 정규화 → 후보 수집 → 재랭킹 → 동일품 판정 → 저장."""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor

import psycopg

from . import category as cat
from . import db, normalize, phash as ph, rerank, translate
from .config import Config
from .providers import CandidateData, Provider, ProviderError

log = logging.getLogger(__name__)

PER_PROVIDER_LIMIT = 30  # 설계서: 플랫폼당 상위 20~30개


class Pipeline:
    def __init__(self, cfg: Config, providers: list[Provider], embedder: rerank.Embedder):
        self.cfg, self.providers, self.embedder = cfg, providers, embedder

    # ---------------------------------------------------------------- 진입점

    def process(self, conn: psycopg.Connection, job_id: str) -> None:
        t0 = time.monotonic()
        job = db.get_job(conn, job_id)
        if job is None or not db.set_running(conn, job_id):
            return  # 없는 작업이거나 다른 워커가 이미 처리 중
        ms = lambda: int((time.monotonic() - t0) * 1000)  # noqa: E731
        try:
            source_id, code = self._run(conn, job)
            db.finish_job(conn, job_id, source_id, ms(), code)
            log.info("job %s done source=%s code=%s %dms", job_id, source_id, code, ms())
        except normalize.InputError as e:
            db.fail_job(conn, job_id, e.code, e.message, ms())
            log.info("job %s input error %s", job_id, e.code)
        except Exception:
            log.exception("job %s failed", job_id)
            db.fail_job(conn, job_id, "internal", "일시적인 오류가 생겼어요. 잠시 후 다시 시도해 주세요.", ms())

    # ---------------------------------------------------------------- 본체

    def _run(self, conn: psycopg.Connection, job: dict) -> tuple[int, str | None]:
        cfg = self.cfg

        # 1. 입력 정규화
        if job["input_type"] == "link":
            if job.get("input_price") and job.get("input_hint"):
                # 사용자가 상품명·가격을 보충한 재요청: 막힌 페이지를 다시 두드리지 않는다.
                src = normalize.from_manual(job["input_ref"], job["input_hint"], job["input_price"])
            else:
                try:
                    src = normalize.from_link(job["input_ref"], cfg)
                except normalize.InputError as e:
                    if e.code != "input_parse_failed":
                        raise
                    # 페이지를 못 읽어도 막다른 길이 아니다: 웹이 상품명을 채워 두고 가격만 묻는다.
                    raise normalize.InputError(
                        "price_needed", "상품 정보를 자동으로 읽지 못했어요. 가격만 알려 주시면 바로 찾아드릴게요."
                    )
        else:
            src = normalize.from_screenshot(job["input_ref"], job["input_hint"], cfg)

        if cat.is_unsupported(src.title):
            raise normalize.InputError("category_unsupported", "건강기능식품·의약품은 아직 지원하지 않아요.")

        src_hash = ph.phash(src.image) if src.image is not None else None
        source_id = db.upsert_source(conn, src, src_hash)

        # 브랜드 상품은 후보를 만들지 않는다 (상표·디자인권 침해 상품 연결 방지).
        if cat.brand_of(src.title):
            return source_id, "brand_excluded"

        # 이미 매칭한 상품이면 이미지 해시로 바로 재사용해 외부 API 호출을 줄인다.
        if src_hash is not None:
            cached = db.find_cached_by_phash(conn, src_hash, cfg.phash_cache_hamming, cfg.cache_ttl_hours, source_id)
            if cached and db.copy_matches(conn, cached, source_id) > 0:
                return source_id, None

        # 2. 후보 수집
        query = translate.build_query(src.title, cfg)
        query.price_krw, query.category = src.price_krw, src.category
        cands = self._collect(query, src.image)
        if not cands:
            return source_id, "no_candidates"

        # 3. 재랭킹
        scored = self._rerank(src, cands)

        # 4. 판정·저장 (상위 N개)
        for rank, sc in enumerate(scored[: cfg.max_results], start=1):
            cid = db.upsert_candidate(conn, cands[sc.index])
            db.insert_match(conn, source_id, cid, sc, rank)
        return source_id, None

    # ---------------------------------------------------------------- 후보 수집

    def _collect(self, query: translate.Query, image) -> list[CandidateData]:
        out: dict[tuple[str, str], CandidateData] = {}
        errors = 0
        for p in self.providers:
            try:
                for c in p.search(query, image, PER_PROVIDER_LIMIT):
                    if cat.brand_of(c.title) or cat.brand_of(c.title_zh):
                        continue  # 브랜드 상품은 후보에서 제외
                    out.setdefault((c.platform, c.item_id), c)
            except ProviderError as e:
                errors += 1
                log.warning("provider %s failed: %s", p.name, e)
            except Exception:
                errors += 1
                log.exception("provider %s crashed", p.name)
        if errors == len(self.providers) and not out:
            raise normalize.InputError("search_unavailable", "지금은 해외 상품을 찾을 수 없어요. 잠시 후 다시 시도해 주세요.")
        return list(out.values())

    # ---------------------------------------------------------------- 재랭킹

    def _rerank(self, src: normalize.SourceInfo, cands: list[CandidateData]) -> list[rerank.Scored]:
        cfg = self.cfg

        def load(c: CandidateData):
            if c.image is None and c.image_url:
                c.image = normalize.fetch_image(c.image_url, cfg)
            return c.image

        todo = [c for c in cands if c.image is None and c.image_url]
        if todo:
            with ThreadPoolExecutor(max_workers=8) as ex:
                list(ex.map(load, todo))

        src_vec = self.embedder.embed(src.image) if src.image is not None else None
        rates = {"CNY": cfg.approx_cny_krw, "USD": cfg.approx_usd_krw, "KRW": 1.0}

        scored = []
        for i, c in enumerate(cands):
            cvec = self.embedder.embed(c.image) if c.image is not None else None
            goods_krw = c.price * rates.get(c.currency, cfg.approx_cny_krw)
            scored.append(rerank.score_candidate(
                cfg, category=src.category, src_title=src.title, src_price_krw=src.price_krw,
                src_vec=src_vec, cand_title=c.title, cand_goods_krw=goods_krw, cand_vec=cvec,
                embedder=self.embedder, index=i,
            ))
        scored.sort(key=lambda s: s.score, reverse=True)
        return scored
