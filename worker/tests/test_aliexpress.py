from __future__ import annotations

import hashlib
import hmac

import pytest
from PIL import Image

from findmyway.config import Config
from findmyway.providers import aliexpress as ali
from findmyway.providers.base import ProviderError
from findmyway.translate import Query


def test_sign_is_sorted_hmac_sha256_uppercase():
    p = {"b": "2", "a": "1", "method": "m"}
    want = hmac.new(b"sec", b"a1b2methodm", hashlib.sha256).hexdigest().upper()
    assert ali.sign(p, "sec") == want


def test_parse_products_for_both_methods_and_skips_bad_rows():
    row = {"product_id": 1, "product_title": "수납박스", "target_sale_price": "8.50",
           "product_main_image_url": "https://x/i.jpg", "promotion_link": "https://s.click/x"}
    for key in ("aliexpress_affiliate_image_search_response", "aliexpress_affiliate_product_query_response"):
        body = {key: {"resp_result": {"result": {"products": {"product": [row, {"product_id": 2}]}}}}}
        got = ali.parse_products(body)
        assert len(got) == 1 and got[0].item_id == "1" and got[0].price == 8.5 and got[0].currency == "USD"
        assert got[0].affiliate_url == "https://s.click/x"


def test_parse_error_response_raises():
    with pytest.raises(ProviderError):
        ali.parse_products({"error_response": {"msg": "Invalid app key"}})


def test_encode_image_downsizes():
    data = ali.encode_image(Image.new("RGB", (3000, 1500), "white"))
    import io
    assert max(Image.open(io.BytesIO(data)).size) <= ali.IMAGE_MAX_SIDE


def test_image_search_falls_back_to_keywords(monkeypatch):
    p = ali.AliExpressProvider(Config(ali_app_key="k", ali_app_secret="s", ali_image_search=True))
    calls = []
    monkeypatch.setattr(p, "search_by_image", lambda img, n: (_ for _ in ()).throw(ProviderError("boom")))
    monkeypatch.setattr(p, "search_by_keyword", lambda q, n: calls.append("kw") or ["ok"])
    q = Query(title_ko="수납박스", keywords_ko=["수납박스"])
    assert p.search(q, Image.new("RGB", (10, 10)), 5) == ["ok"] and calls == ["kw"]
    # 이미지가 없으면 바로 키워드 검색
    monkeypatch.setattr(p, "search_by_image", lambda *a: pytest.fail("이미지 없는데 호출됨"))
    assert p.search(q, None, 5) == ["ok"]


def test_image_search_is_off_by_default(monkeypatch):
    p = ali.AliExpressProvider(Config(ali_app_key="k", ali_app_secret="s"))
    monkeypatch.setattr(p, "search_by_image", lambda *a: pytest.fail("권한 없는데 이미지 검색 호출됨"))
    monkeypatch.setattr(p, "search_by_keyword", lambda q, n: ["kw"])
    q = Query(title_ko="수납박스", keywords_ko=["수납박스"])
    assert p.search(q, Image.new("RGB", (10, 10)), 5) == ["kw"]
