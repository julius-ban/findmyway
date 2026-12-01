"""순수 파이썬 pHash (DCT 기반 64비트). Pillow 외 의존성 없음."""
from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image

_N = 32  # DCT 입력 크기
_K = 8   # 저주파 8×8 사용


@lru_cache(maxsize=1)
def _cos_table() -> list[list[float]]:
    # table[k][n] = cos(pi * (2n+1) k / (2N))
    return [[math.cos(math.pi * (2 * n + 1) * k / (2 * _N)) for n in range(_N)] for k in range(_K)]


def phash(img: Image.Image) -> int:
    g = img.convert("L").resize((_N, _N), Image.Resampling.LANCZOS)
    px = list(getattr(g, "get_flattened_data", g.getdata)())
    rows = [px[y * _N:(y + 1) * _N] for y in range(_N)]
    c = _cos_table()
    # 가로 DCT: 각 행에서 k<8 개 계수
    tmp = [[sum(rows[y][n] * c[k][n] for n in range(_N)) for k in range(_K)] for y in range(_N)]
    # 세로 DCT
    coef = [[sum(tmp[y][u] * c[v][y] for y in range(_N)) for u in range(_K)] for v in range(_K)]
    flat = [coef[v][u] for v in range(_K) for u in range(_K)]
    # DC 성분(첫 값)은 밝기 평균이라 중앙값 계산에서 뺀다.
    med = sorted(flat[1:])[len(flat[1:]) // 2]
    bits = 0
    for i, v in enumerate(flat):
        if v > med:
            bits |= 1 << i
    return bits


def to_hex(h: int) -> str:
    return f"{h:016x}"


def from_hex(s: str) -> int:
    return int(s, 16)


def hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def similarity(a: int, b: int) -> float:
    """해밍 거리를 0..1 로. 서로 무관한 이미지(거리 32 근처)는 0 으로 수렴한다."""
    d = hamming(a, b)
    return max(0.0, 1.0 - d / 32.0)
