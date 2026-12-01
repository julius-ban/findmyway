"""워커 진입점: Redis 큐에서 job_id 를 꺼내 파이프라인을 돌린다."""
from __future__ import annotations

import logging
import signal
import threading
import time

import redis

from . import db
from .config import Config, load
from .pipeline import Pipeline
from .providers import build_providers
from .rerank import build_embedder

log = logging.getLogger("worker")
STALE_AFTER_SECONDS = 120


def _loop(cfg: Config, pipe: Pipeline, stop: threading.Event, n: int) -> None:
    r = redis.Redis.from_url(cfg.redis_url, decode_responses=True)
    conn = db.connect(cfg)
    while not stop.is_set():
        try:
            item = r.brpop(cfg.queue_key, timeout=2)
            if not item:
                continue
            pipe.process(conn, item[1])
        except (redis.RedisError, OSError):
            log.exception("redis error; retrying")
            time.sleep(1)
        except Exception:
            log.exception("unexpected worker error")
            try:
                conn.close()
            except Exception:
                pass
            time.sleep(1)
            conn = db.connect(cfg)


def requeue_stale(cfg: Config) -> None:
    """큐 push 가 유실됐거나 워커가 죽어 멈춘 작업을 다시 넣는다."""
    r = redis.Redis.from_url(cfg.redis_url, decode_responses=True)
    with db.connect(cfg) as c:
        ids = db.stale_job_ids(c, STALE_AFTER_SECONDS)
    for i in ids:
        r.lpush(cfg.queue_key, i)
    if ids:
        log.info("requeued %d stale jobs", len(ids))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    cfg = load()
    for attempt in range(20):  # 컨테이너 기동 순서 대기
        try:
            db.migrate(cfg)
            break
        except Exception as e:
            log.warning("waiting for database: %s", e)
            time.sleep(1)
    else:
        raise SystemExit("database unavailable")

    providers = build_providers(cfg)
    embedder = build_embedder(cfg)
    log.info("providers=%s embedder=%s concurrency=%d", [p.name for p in providers], embedder.name, cfg.concurrency)
    pipe = Pipeline(cfg, providers, embedder)
    requeue_stale(cfg)

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    threads = [threading.Thread(target=_loop, args=(cfg, pipe, stop, i), daemon=True) for i in range(cfg.concurrency)]
    for t in threads:
        t.start()
    while not stop.is_set():
        stop.wait(1)
    for t in threads:
        t.join(timeout=5)


if __name__ == "__main__":
    main()
