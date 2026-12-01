from __future__ import annotations

import logging

from ..config import Config
from .base import CandidateData, Provider, ProviderError

log = logging.getLogger(__name__)

# 1688 오픈 플랫폼 이미지 검색(以图搜货)과 Google Lens 계열 상용 API 는 가입 조건·단가 확인 전이라
# MVP 코드에 넣지 않았다 (설계서 "후보 수집 소스 — 출시 전 검증 필요"). Provider 를 구현해 등록하면 된다.


def build_providers(cfg: Config) -> list[Provider]:
    from .aliexpress import AliExpressProvider
    from .mock import MockProvider

    out: list[Provider] = []
    for name in cfg.providers:
        try:
            if name == "aliexpress":
                out.append(AliExpressProvider(cfg))
            elif name == "mock":
                log.warning("PROVIDERS 에 mock 이 켜져 있습니다: 샘플 데이터이며 운영에서는 끄세요")
                out.append(MockProvider())
            else:
                log.error("알 수 없는 provider: %s", name)
        except ProviderError as e:
            log.error("provider %s 비활성화: %s", name, e)
    if not out:
        raise SystemExit("사용 가능한 후보 소스가 없습니다. PROVIDERS 와 API 키를 확인하세요.")
    return out


__all__ = ["CandidateData", "Provider", "ProviderError", "build_providers"]
