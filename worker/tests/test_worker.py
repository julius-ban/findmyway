from __future__ import annotations

import io

import pytest
from PIL import Image, ImageDraw

from findmyway import category as cat
from findmyway import normalize, phash as ph, rerank, translate
from findmyway.config import Config
from findmyway.providers.mock import MockProvider

CFG = Config()


def _img(seed: int = 0) -> Image.Image:
    im = Image.new("RGB", (200, 200), (240, 240, 240))
    d = ImageDraw.Draw(im)
    d.ellipse((30 + seed * 7, 30, 150, 170 - seed * 5), fill=(200, 40 + seed * 20, 40))
    d.rectangle((90, 100 + seed * 3, 180, 190), fill=(30, 60, 180))
    return im


# ---------------------------------------------------------------- pHash

def test_phash_stable_under_resize_and_blur():
    a = _img()
    b = a.resize((120, 120))
    assert ph.hamming(ph.phash(a), ph.phash(b)) <= 4
    assert ph.similarity(ph.phash(a), ph.phash(b)) > 0.85


def test_phash_differs_for_other_image():
    assert ph.similarity(ph.phash(_img(0)), ph.phash(_img(5).transpose(Image.Transpose.FLIP_LEFT_RIGHT))) < 0.6


def test_phash_hex_roundtrip():
    h = ph.phash(_img())
    assert ph.from_hex(ph.to_hex(h)) == h and len(ph.to_hex(h)) == 16


# ---------------------------------------------------------------- 카테고리·브랜드

@pytest.mark.parametrize("title,want", [
    ("남성 후드 티셔츠 기모", "clothing"),
    ("접이식 수납박스 대형", "home"),
    ("원목 책상 120cm", "furniture"),
    ("고속 충전기 65W", "electronics"),
    ("유아 장난감 블록", "kids"),
    ("스테인리스 텀블러 500ml", "kitchen"),
    ("무언가", "general"),
])
def test_classify(title, want):
    assert cat.classify(title) == want


def test_unsupported_and_brand():
    assert cat.is_unsupported("종합 비타민 90정")
    assert not cat.is_unsupported("접이식 수납박스")
    assert cat.brand_of("나이키 에어맥스 운동화") == "나이키"
    assert cat.brand_of("NIKE Air Max") == "nike"
    assert cat.brand_of("dynamite storage box") is None  # 단어 경계: 'dyson' 같은 부분 일치 방지
    assert cat.brand_of("접이식 수납박스") is None


# ---------------------------------------------------------------- 규격·텍스트·가격

def test_spec_score_matches_and_mismatches():
    s, mm = rerank.spec_score("원목 책상 120x60cm", "원목 데스크 120×60cm")
    assert s >= 0.9 and not mm
    s2, mm2 = rerank.spec_score("원목 책상 120x60cm", "원목 책상 150x75cm")
    assert mm2 and s2 < 0.7
    assert rerank.spec_score("수납박스", "정리함") == (0.5, False)  # 비교할 수치 없음


def test_text_sim_ordering():
    a = "접이식 수납박스 대형 30L"
    assert rerank.text_sim(a, a) == pytest.approx(1.0)
    assert rerank.text_sim(a, "접이식 수납박스 대형") > rerank.text_sim(a, "스테인리스 텀블러")


def test_price_penalty_bounds():
    assert rerank.price_penalty(20000, 8000) == 0
    assert rerank.price_penalty(20000, 25000) == 1  # 국내가보다 비쌈
    assert rerank.price_penalty(20000, 900) == 1    # 1/20 미만


def test_furniture_dimension_mismatch_is_strongly_penalized():
    emb = rerank.PHashEmbedder()
    v = emb.embed(_img())
    kw = dict(src_title="원목 책상 120x60cm", src_price_krw=100000, src_vec=v, cand_goods_krw=40000,
              cand_vec=v, embedder=emb, index=0)
    ok = rerank.score_candidate(CFG, category="furniture", cand_title="원목 책상 120x60cm", **kw)
    bad = rerank.score_candidate(CFG, category="furniture", cand_title="원목 책상 180x90cm", **kw)
    assert ok.tier == rerank.TIER_HIGH
    assert ok.score - bad.score > 0.3


# ---------------------------------------------------------------- 링크 파싱

JSONLD = """<html><head><title>x</title>
<script type="application/ld+json">{"@context":"https://schema.org","@type":"Product",
"name":"[무료배송] 접이식 수납박스 대형 30L - 쿠팡!","image":["https://img.example/a.jpg"],
"offers":{"@type":"Offer","price":"32,900","priceCurrency":"KRW",
"shippingDetails":{"shippingRate":{"value":0}}}}</script></head><body></body></html>"""

OG = """<html><head><meta property="og:title" content="원목 책상 120cm | 네이버 스마트스토어">
<meta property="og:image" content="//img.example/b.jpg"><meta property="product:price:amount" content="89000">
</head><body>무료배송</body></html>"""


def test_parse_jsonld():
    p = normalize.parse_product_html(JSONLD)
    assert p["price"] == 32900 and p["shipping"] == 0
    assert p["image"] == "https://img.example/a.jpg"
    assert normalize.clean_title(p["title"]) == "접이식 수납박스 대형 30L"


def test_parse_og_fallback():
    p = normalize.parse_product_html(OG)
    assert p["price"] == 89000 and p["shipping"] == 0 and p["title"].startswith("원목 책상")
    assert normalize.clean_title(p["title"]) == "원목 책상 120cm"


def test_normalize_final_url():
    assert normalize.normalize_final_url("https://m.coupang.com/vm/products/9?itemId=1&utm=x") == (
        "coupang", "https://www.coupang.com/vm/products/9?itemId=1")
    assert normalize.normalize_final_url("https://m.smartstore.naver.com/s/products/7?a=b") == (
        "naver", "https://smartstore.naver.com/s/products/7")
    with pytest.raises(normalize.InputError):
        normalize.normalize_final_url("https://example.com/x")


# ---------------------------------------------------------------- 스크린샷

def test_price_and_title_guess():
    assert normalize.parse_price("접이식 수납박스\n32,900원\n무료배송") == 32900
    assert normalize.parse_price("가격 없음") is None
    text = "12% 할인\n접이식 수납박스 대형 30L\n32,900원\n내일 도착"
    assert normalize.guess_title(text) == "접이식 수납박스 대형 30L"


def test_screenshot_requires_hint_without_ocr(tmp_path):
    p = tmp_path / "s.png"
    _img().save(p)
    with pytest.raises(normalize.InputError) as e:
        normalize.from_screenshot(str(p), None, CFG)
    assert e.value.code == "text_unreadable"
    with pytest.raises(normalize.InputError) as e:
        normalize.from_screenshot(str(p), "접이식 수납박스", CFG)
    assert e.value.code == "price_unreadable"
    s = normalize.from_screenshot(str(p), "접이식 수납박스 대형 32,900원", CFG)
    assert (s.title, s.price_krw, s.platform, s.category) == ("접이식 수납박스 대형", 32900, "screenshot", "home")


def test_autocrop_removes_uniform_border():
    im = Image.new("RGB", (200, 200), (255, 255, 255))
    ImageDraw.Draw(im).rectangle((50, 50, 150, 150), fill=(10, 10, 10))
    assert normalize.autocrop(im).size == (101, 101)


# ---------------------------------------------------------------- 키워드·목업

def test_rule_keywords_strip_promo():
    kw = translate.rule_keywords("[무료배송] 접이식 수납박스 대형 특가 (1+1)")
    assert "접이식" in kw and "수납박스" in kw
    assert not any("무료" in k or "특가" in k for k in kw)


def test_mock_provider_end_to_end_ranking():
    """동일품(원본을 리사이즈한 이미지)이 1위·high, 다른 이미지는 낮은 등급이어야 한다."""
    src = _img()
    title = "접이식 수납박스 대형 30L"
    q = translate.Query(title_ko=title, keywords_ko=title.split(), price_krw=32900, category="home")
    cands = MockProvider().search(q, src, 5)
    assert len(cands) == 5 and all(c.item_id.startswith("mock-") for c in cands)

    emb = rerank.PHashEmbedder()
    sv = emb.embed(src)
    rates = {"CNY": 195.0, "USD": 1400.0}
    scored = sorted(
        (rerank.score_candidate(CFG, category="home", src_title=title, src_price_krw=32900, src_vec=sv,
                                cand_title=c.title, cand_goods_krw=c.price * rates[c.currency],
                                cand_vec=emb.embed(c.image), embedder=emb, index=i)
         for i, c in enumerate(cands)),
        key=lambda s: s.score, reverse=True,
    )
    assert scored[0].index == 0 and scored[0].tier == rerank.TIER_HIGH
    assert all(s.tier != rerank.TIER_HIGH for s in scored[1:])
    # 가격이 국내가보다 비싼 후보(3번), 1/20 미만인 후보(4번)는 이미지·규격이 같아도
    # 가격 타당성 감점(w4=0.3)을 받아 동일품 등급(high)에 오르지 못한다.
    by_idx = {s.index: s for s in scored}
    assert by_idx[3].tier != rerank.TIER_HIGH and by_idx[4].tier != rerank.TIER_HIGH
    assert by_idx[0].score - by_idx[3].score > 0.3


def test_no_source_image_never_reaches_high_tier():
    """링크를 못 읽어 이미지가 없으면 제목·규격 근거만으로 판정하고 high 는 주지 않는다."""
    emb = rerank.PHashEmbedder()
    kw = dict(category="home", src_price_krw=32900, src_vec=None, cand_goods_krw=11000, cand_vec=None, embedder=emb, index=0)
    same = rerank.score_candidate(CFG, src_title="접이식 수납박스 대형 30L", cand_title="접이식 수납박스 대형 30L", **kw)
    other = rerank.score_candidate(CFG, src_title="접이식 수납박스 대형 30L", cand_title="스테인리스 텀블러 500ml", **kw)
    assert same.tier == rerank.TIER_MEDIUM and same.sim_img == 0.0
    assert other.tier == rerank.TIER_LOOKALIKE
    # 가격 타당성 감점은 이미지가 없어도 적용된다
    pricey = rerank.score_candidate(CFG, src_title="접이식 수납박스 대형 30L", cand_title="접이식 수납박스 대형 30L",
                                    **{**kw, "cand_goods_krw": 90000})
    assert pricey.score < same.score - 0.25


def test_from_manual_keeps_url_and_skips_fetch():
    s = normalize.from_manual("https://link.coupang.com/a/abc", "[무료배송] 접이식 수납박스 대형 30L", 32900)
    assert (s.platform, s.title, s.price_krw, s.image, s.category) == ("coupang", "접이식 수납박스 대형 30L", 32900, None, "home")
    assert normalize.from_manual("https://naver.me/x", "원목 책상 120cm", 99000).platform == "naver"
    with pytest.raises(normalize.InputError):
        normalize.from_manual("https://example.com/x", "수납박스", 1000)


def test_parse_price_tolerates_ocr_noise_but_not_counts():
    assert normalize.parse_price("32,900 2I") == 32900          # "원"을 못 읽어도 쉼표 숫자는 가격
    assert normalize.parse_price("32,9002!") == 32900           # "원"이 숫자로 붙어 읽힌 경우
    assert normalize.parse_price("1,234,567원") == 1234567
    assert normalize.parse_price("리뷰 1,234개 · 평점 4.8") is None   # 수량은 가격이 아니다
    assert normalize.parse_price("할인 87% 15,900원") == 15900
    assert normalize.parse_price("29,900원 → 19,900원") == 29900     # '원' 붙은 첫 값(판매가 표기 순서)
