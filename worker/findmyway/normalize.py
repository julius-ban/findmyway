"""1단계: 입력 정규화 (설계서 "매칭 파이프라인" 1단계).

- 링크: 상품 페이지에서 대표 이미지·상품명·가격·배송비를 추출한다. 실패하면 스크린샷 경로로 안내한다.
- 스크린샷: OCR 로 상품명·가격을 읽고, 상품 영역만 잘라낸다.
"""
from __future__ import annotations

import io
import json
import re
import unicodedata
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlparse

import requests
from PIL import Image, ImageChops

from . import category as cat
from .config import Config

MAX_IMAGE_BYTES = 5 * 1024 * 1024


class InputError(Exception):
    """사용자에게 그대로 보여줄 수 있는 입력 실패."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class SourceInfo:
    platform: str  # coupang | naver | screenshot
    url: str | None
    title: str
    price_krw: int
    shipping_krw: int
    image_url: str | None
    image: Image.Image | None
    category: str


# ---------------------------------------------------------------- 링크

def normalize_final_url(url: str) -> tuple[str, str]:
    """리다이렉트를 따라간 최종 주소를 API 와 같은 규칙으로 정규화한다. (platform, url)"""
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if host == "coupang.com" or host.endswith(".coupang.com"):
        q = parse_qs(u.query)
        keep = [f"{k}={q[k][0]}" for k in ("itemId", "vendorItemId") if k in q]
        return "coupang", f"https://www.coupang.com{u.path}" + ("?" + "&".join(keep) if keep else "")
    if host == "naver.com" or host.endswith(".naver.com"):
        h = "smartstore.naver.com" if host == "m.smartstore.naver.com" else host
        return "naver", f"https://{h}{u.path}"
    raise InputError("unsupported_url", "지원하지 않는 쇼핑몰 주소입니다 (MVP는 쿠팡·네이버만 지원)")


def _digits(text: str | int | float | None) -> int | None:
    if text is None:
        return None
    s = re.sub(r"[^\d.]", "", str(text))
    if not s or s == ".":
        return None
    try:
        return int(round(float(s)))
    except ValueError:
        return None


class _Meta(HTMLParser):
    """og:*·product:*·JSON-LD 만 모은다. 쇼핑몰별 DOM 구조에 의존하지 않는다."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.ldjson: list[str] = []
        self._in_ld = False
        self._buf: list[str] = []
        self._in_title = False
        self.title_tag = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            key = a.get("property") or a.get("name")
            if key and a.get("content") is not None:
                self.meta.setdefault(key.lower(), a["content"])
        elif tag == "script" and (a.get("type") or "").lower() == "application/ld+json":
            self._in_ld, self._buf = True, []
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "script" and self._in_ld:
            self.ldjson.append("".join(self._buf))
            self._in_ld = False
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_ld:
            self._buf.append(data)
        elif self._in_title:
            self.title_tag += data


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def _first_offer(prod: dict) -> dict | None:
    off = prod.get("offers")
    if isinstance(off, list):
        off = off[0] if off else None
    return off if isinstance(off, dict) else None


def parse_product_html(html: str) -> dict:
    """HTML 에서 title/price/shipping/image 를 뽑는다. 못 찾은 값은 None."""
    p = _Meta()
    p.feed(html)
    out: dict = {"title": None, "price": None, "shipping": None, "image": None}

    for raw in p.ldjson:
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        for n in _walk(data):
            t = n.get("@type")
            if t == "Product" or (isinstance(t, list) and "Product" in t):
                out["title"] = out["title"] or n.get("name")
                img = n.get("image")
                if isinstance(img, list):
                    img = img[0] if img else None
                out["image"] = out["image"] or img
                offer = _first_offer(n)
                if offer:
                    out["price"] = out["price"] or _digits(offer.get("price") or offer.get("lowPrice"))
                    sd = offer.get("shippingDetails")
                    if isinstance(sd, list):
                        sd = sd[0] if sd else None
                    if isinstance(sd, dict):
                        rate = sd.get("shippingRate")
                        if isinstance(rate, dict) and rate.get("value") is not None:
                            out["shipping"] = _digits(rate["value"])

    m = p.meta
    out["title"] = out["title"] or m.get("og:title") or m.get("twitter:title") or p.title_tag.strip() or None
    out["image"] = out["image"] or m.get("og:image") or m.get("twitter:image")
    if out["price"] is None:
        for k in ("product:price:amount", "og:price:amount", "product:sale_price:amount", "twitter:data1"):
            if k in m and _digits(m[k]):
                out["price"] = _digits(m[k])
                break
    if out["shipping"] is None and re.search(r"무료\s*배송", html):
        out["shipping"] = 0
    return out


def clean_title(title: str) -> str:
    """사이트 이름 꼬리표·대괄호 홍보 문구를 정리한다."""
    t = re.sub(r"\s*[|\-–]\s*(쿠팡!?|COUPANG|네이버.*|NAVER.*|[^|]*스마트스토어)\s*$", "", title, flags=re.I)
    t = re.sub(r"\[[^\]]{0,20}\]", " ", t)  # [무료배송] 같은 홍보 문구
    return re.sub(r"\s+", " ", t).strip()


def fetch_image(url: str, cfg: Config, session: requests.Session | None = None) -> Image.Image | None:
    s = session or requests
    try:
        r = s.get(url, timeout=cfg.http_timeout, headers={"User-Agent": cfg.user_agent}, stream=True)
        r.raise_for_status()
        data = r.raw.read(MAX_IMAGE_BYTES + 1, decode_content=True)
        if len(data) > MAX_IMAGE_BYTES:
            return None
        img = Image.open(io.BytesIO(data))
        img.load()
        return img.convert("RGB")
    except Exception:
        return None


def from_link(url: str, cfg: Config) -> SourceInfo:
    sess = requests.Session()
    sess.headers.update({"User-Agent": cfg.user_agent, "Accept-Language": "ko-KR,ko;q=0.9"})
    try:
        r = sess.get(url, timeout=cfg.http_timeout, allow_redirects=True)
    except requests.RequestException:
        raise InputError("input_parse_failed", "상품 페이지를 열지 못했어요. 상품 화면을 캡처해서 스크린샷으로 올려 주세요.")
    if r.status_code != 200:
        raise InputError("input_parse_failed", "상품 정보를 가져오지 못했어요. 상품 화면을 캡처해서 스크린샷으로 올려 주세요.")

    platform, final = normalize_final_url(r.url)
    info = parse_product_html(r.text)
    title, price = info["title"], info["price"]
    if not title or not price:
        raise InputError(
            "input_parse_failed",
            "상품명이나 가격을 읽지 못했어요. 상품 화면을 캡처해서 스크린샷으로 올려 주세요.",
        )
    title = clean_title(title)
    image_url = info["image"]
    if image_url and image_url.startswith("//"):
        image_url = "https:" + image_url
    image = fetch_image(image_url, cfg, sess) if image_url else None
    if image is not None:
        image = autocrop(image)
    return SourceInfo(
        platform=platform, url=final, title=title, price_krw=price,
        shipping_krw=info["shipping"] or 0, image_url=image_url, image=image,
        category=cat.classify(title),
    )


def from_manual(url: str, title: str, price_krw: int) -> SourceInfo:
    """링크를 못 읽어 사용자가 상품명·가격만 보충한 경우. 같은 페이지를 다시 요청하지 않는다."""
    host = (urlparse(url).hostname or "").lower()
    if host == "link.coupang.com" or host.endswith("coupang.com"):
        platform = "coupang"
    elif host == "naver.me" or host.endswith("naver.com"):
        platform = "naver"
    else:
        raise InputError("unsupported_url", "지원하지 않는 쇼핑몰 주소입니다 (MVP는 쿠팡·네이버만 지원)")
    title = clean_title(title)
    return SourceInfo(
        platform=platform, url=url, title=title, price_krw=price_krw, shipping_krw=0,
        image_url=None, image=None, category=cat.classify(title),
    )


# ---------------------------------------------------------------- 스크린샷

_price_re = re.compile(r"(\d{1,3}(?:,\d{3})+|\d{3,})\s*원")
# OCR 은 "원"을 "2!" 같은 글자로 잘못 읽는 일이 잦다. 쉼표 숫자는 "원"이 없어도 가격 후보로 본다
# (단, "리뷰 1,234개"·"87%" 같은 수량·비율 뒤에 붙은 것은 제외).
_price_loose_re = re.compile(r"(?<![\d,])(\d{1,3}(?:,\d{3})+)(?!\s*(?:개|건|명|점|%|회))")


def parse_price(text: str) -> int | None:
    """텍스트에서 '32,900원' 형태의 가격을 찾는다. '원'이 붙은 값을 우선하고, 없으면 쉼표 숫자로 추정한다."""
    m = _price_re.search(text) or _price_loose_re.search(text)
    return _digits(m.group(1)) if m else None


_noise = re.compile(r"(원|배송|%|할인|쿠폰|적립|리뷰|평점|구매|장바구니|도착|무료|\d+개)")


def guess_title(text: str) -> str | None:
    """OCR 텍스트에서 상품명 후보 줄을 고른다: 한글이 많고 길며, 가격·배송 문구가 아닌 줄."""
    best, best_len = None, 0
    for line in text.splitlines():
        line = line.strip()
        ko = len(re.findall(r"[가-힣]", line))
        if ko >= 4 and not _noise.search(line) and len(line) > best_len:
            best, best_len = line, len(line)
    return best


def autocrop(img: Image.Image, tol: int = 12) -> Image.Image:
    """테두리의 균일한 색(상태바·여백)을 잘라낸다. 자동 크롭 고도화는 MVP 이후 단계."""
    rgb = img.convert("RGB")
    bg = Image.new("RGB", rgb.size, rgb.getpixel((0, 0)))
    diff = ImageChops.difference(rgb, bg).convert("L").point(lambda v: 255 if v > tol else 0)
    box = diff.getbbox()
    if not box:
        return rgb
    w, h = rgb.size
    # 너무 많이 잘리면(상품이 거의 안 남으면) 원본 유지
    if (box[2] - box[0]) * (box[3] - box[1]) < 0.15 * w * h:
        return rgb
    return rgb.crop(box)


def _ocr(img: Image.Image, cfg: Config) -> str:
    if cfg.ocr_provider != "tesseract":
        return ""
    try:
        import pytesseract  # type: ignore
    except ImportError:
        return ""
    # 기본 페이지 분할(psm 3)은 큰 상품 사진 때문에 글자 영역이 조각난다. 문단 단위(4·6)로 두 번 읽어 합친다.
    parts = []
    for psm in (4, 6):
        try:
            parts.append(pytesseract.image_to_string(img, lang="kor+eng", config=f"--psm {psm}"))
        except Exception:
            continue
    return unicodedata.normalize("NFKC", "\n".join(parts))  # 전각 "３０Ｌ" → "30L"


def from_screenshot(path: str, hint: str | None, cfg: Config) -> SourceInfo:
    try:
        img = Image.open(path)
        img.load()
        img = img.convert("RGB")
    except Exception:
        raise InputError("bad_image", "이미지를 열 수 없어요. 다른 스크린샷으로 시도해 주세요.")

    text = _ocr(img, cfg)
    hint = (hint or "").strip()
    price = parse_price(text) or parse_price(hint)
    title = guess_title(text)
    if hint:  # 사용자가 직접 적은 상품명이 있으면 우선한다
        h = _price_re.sub("", hint).strip(" ,-·")
        title = h or title
    if not title:
        raise InputError(
            "text_unreadable",
            "화면에서 상품명을 읽지 못했어요.",
        )
    if not price:
        raise InputError(
            "price_unreadable",
            "화면에서 가격을 읽지 못했어요.",
        )
    return SourceInfo(
        platform="screenshot", url=None, title=clean_title(title), price_krw=price, shipping_krw=0,
        image_url=None, image=autocrop(img), category=cat.classify(title),
    )
