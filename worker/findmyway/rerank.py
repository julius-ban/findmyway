"""3단계: 재랭킹과 동일품 판정 (설계서 "매칭 파이프라인" 3~4단계).

    S = w1·sim_img + w2·sim_text + w3·spec − w4·penalty_price
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from PIL import Image

from . import phash as ph
from .config import Config

TIER_HIGH, TIER_MEDIUM, TIER_LOOKALIKE = "high", "medium", "lookalike"


# ------------------------------------------------------------------ 이미지 임베딩

class Embedder:
    """이미지를 벡터로. sim() 은 0..1."""

    name = "base"

    def embed(self, img: Image.Image):
        raise NotImplementedError

    def sim(self, a, b) -> float:
        raise NotImplementedError


class PHashEmbedder(Embedder):
    """가벼운 기본값. 같은 사진을 리사이즈·재압축한 경우에 강하고, 판매자마다 다른 사진에는 약하다."""

    name = "phash"

    def embed(self, img: Image.Image) -> int:
        return ph.phash(img)

    def sim(self, a: int, b: int) -> float:
        return ph.similarity(a, b)


class ClipEmbedder(Embedder):
    """CLIP/SigLIP 계열 코사인 유사도. 선택 의존성(sentence-transformers) 필요 — 이 저장소에서는 실행 검증하지 못했다."""

    name = "clip"

    def __init__(self, model: str = "clip-ViT-B-32"):
        from sentence_transformers import SentenceTransformer  # type: ignore

        self._m = SentenceTransformer(model)

    def embed(self, img: Image.Image):
        return self._m.encode(img.convert("RGB"), normalize_embeddings=True)

    def sim(self, a, b) -> float:
        return max(0.0, float((a * b).sum()))


def build_embedder(cfg: Config) -> Embedder:
    if cfg.embedder == "clip":
        return ClipEmbedder()
    return PHashEmbedder()


# ------------------------------------------------------------------ 텍스트 유사도

_norm = re.compile(r"[^0-9a-z가-힣一-鿿]+")


def _bigrams(s: str) -> Counter:
    s = _norm.sub("", s.lower())
    return Counter(s[i:i + 2] for i in range(len(s) - 1)) if len(s) > 1 else Counter({s: 1} if s else {})


def text_sim(a: str, b: str) -> float:
    """문자 bigram 코사인. 다국어 임베딩이 붙기 전의 가벼운 기본값."""
    ca, cb = _bigrams(a), _bigrams(b)
    if not ca or not cb:
        return 0.0
    dot = sum(ca[k] * cb.get(k, 0) for k in ca)
    return dot / (math.sqrt(sum(v * v for v in ca.values())) * math.sqrt(sum(v * v for v in cb.values())))


# ------------------------------------------------------------------ 규격 일치

_dim = re.compile(r"(\d+(?:\.\d+)?)\s*(mm|cm|m|ml|l|리터|kg|g)\b", re.I)
_dim_x = re.compile(r"(\d+(?:\.\d+)?)\s*[x×*]\s*(\d+(?:\.\d+)?)(?:\s*[x×*]\s*(\d+(?:\.\d+)?))?\s*(mm|cm|m)?", re.I)
_UNIT_TO_BASE = {"mm": ("len", 0.1), "cm": ("len", 1.0), "m": ("len", 100.0),
                 "ml": ("vol", 1.0), "l": ("vol", 1000.0), "리터": ("vol", 1000.0),
                 "g": ("wt", 1.0), "kg": ("wt", 1000.0)}
_MATERIALS = ("면", "폴리에스터", "나일론", "스테인리스", "스틸", "실리콘", "원목", "플라스틱", "가죽", "유리", "세라믹", "알루미늄", "대나무", "고무")


def extract_specs(text: str) -> dict[str, list[float]]:
    """텍스트에서 치수(cm 환산)·용량(ml)·무게(g) 수치를 뽑는다."""
    t = text.lower()
    out: dict[str, list[float]] = {"len": [], "vol": [], "wt": []}
    for m in _dim.finditer(t):
        kind, mult = _UNIT_TO_BASE[m.group(2).lower()]
        out[kind].append(float(m.group(1)) * mult)
    for m in _dim_x.finditer(t):  # 30x40x20(cm) 형태
        unit = (m.group(4) or "cm").lower()
        mult = _UNIT_TO_BASE[unit][1]
        out["len"].extend(float(g) * mult for g in m.groups()[:3] if g)
    return {k: sorted(v) for k, v in out.items() if v}


def _close(a: float, b: float, tol: float = 0.05) -> bool:
    return abs(a - b) <= tol * max(a, b)


def spec_score(src_text: str, cand_text: str) -> tuple[float, bool]:
    """(점수 0..1, 치수 불일치 여부). 비교할 수치가 없으면 판단 불가로 0.5."""
    a, b = extract_specs(src_text), extract_specs(cand_text)
    kinds = [k for k in a if k in b]
    scores: list[float] = []
    mismatch = False
    for k in kinds:
        av, bv = a[k], b[k]
        hit = sum(1 for x in av if any(_close(x, y) for y in bv))
        frac = hit / len(av)
        scores.append(frac)
        if k == "len" and frac < 1.0:
            mismatch = True
    # 소재: 양쪽에 모두 나오는 소재가 있으면 가산, 서로 다른 소재만 나오면 감점
    ma = {m for m in _MATERIALS if m in src_text}
    mb = {m for m in _MATERIALS if m in cand_text}
    if ma and mb:
        scores.append(1.0 if ma & mb else 0.0)
    if not scores:
        return 0.5, False
    return sum(scores) / len(scores), mismatch


# ------------------------------------------------------------------ 가격 타당성

def price_penalty(src_price_krw: int, cand_goods_krw: float) -> float:
    """국내가보다 비싸거나 1/20 미만이면 1.0 (다른 등급 상품일 가능성)."""
    if cand_goods_krw > src_price_krw or cand_goods_krw < src_price_krw / 20:
        return 1.0
    return 0.0


# ------------------------------------------------------------------ 점수

@dataclass
class Scored:
    index: int  # 입력 후보 목록에서의 위치
    score: float
    tier: str
    sim_img: float
    sim_text: float
    spec_ok: float


# 원본 이미지가 없을 때(링크를 못 읽어 상품명·가격만 있는 경우)는 이미지 근거 없이 판정한다.
# 이미지 항목을 빼고 나머지 가중치로 다시 환산하되, 같은 사진을 확인하지 못했으니 보수적으로
# 깎고(NOIMG_SCALE), 최고 등급(high)은 주지 않는다.
NOIMG_SCALE = 0.8


def tier_of(score: float, cfg: Config) -> str:
    if score >= cfg.tier_high:
        return TIER_HIGH
    if score >= cfg.tier_medium:
        return TIER_MEDIUM
    return TIER_LOOKALIKE


def score_candidate(
    cfg: Config, *, category: str, src_title: str, src_price_krw: int, src_vec,
    cand_title: str, cand_goods_krw: float, cand_vec, embedder: Embedder, index: int,
) -> Scored:
    s_img = embedder.sim(src_vec, cand_vec) if (src_vec is not None and cand_vec is not None) else 0.0
    s_txt = text_sim(src_title, cand_title)
    spec, mismatch = spec_score(src_title, cand_title)
    pen = price_penalty(src_price_krw, cand_goods_krw)
    if category == "furniture" and mismatch:  # 가구는 치수 불일치를 강한 감점으로 둔다
        pen = 1.0
    if src_vec is None:
        base = (cfg.w_text * s_txt + cfg.w_spec * spec) / (cfg.w_text + cfg.w_spec)
        s = NOIMG_SCALE * base - cfg.w_penalty * pen
        tier = tier_of(s, cfg)
        if tier == TIER_HIGH:
            tier = TIER_MEDIUM
        return Scored(index, s, tier, 0.0, s_txt, spec)
    s = cfg.w_img * s_img + cfg.w_text * s_txt + cfg.w_spec * spec - cfg.w_penalty * pen
    return Scored(index, s, tier_of(s, cfg), s_img, s_txt, spec)
