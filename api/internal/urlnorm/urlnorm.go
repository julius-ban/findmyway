// Package urlnorm 은 쿠팡·네이버 상품 URL을 캐시 키로 쓸 수 있게 정규화한다
// (설계서: 추적 파라미터 제거 후 키로 사용, 결과 24시간 재사용).
package urlnorm

import (
	"errors"
	"net/url"
	"regexp"
	"strings"
)

var ErrUnsupported = errors.New("지원하지 않는 쇼핑몰 주소입니다 (MVP는 쿠팡·네이버만 지원)")

var urlRe = regexp.MustCompile(`https?://[^\s<>"'）)]+`)

// ExtractURL 은 공유 텍스트("[쿠팡] 상품명 https://link.coupang.com/a/abc")에서 첫 URL을 뽑는다.
func ExtractURL(text string) string {
	return strings.TrimRight(urlRe.FindString(text), ".,;")
}

// Result 는 정규화 결과.
type Result struct {
	Platform string // coupang | naver
	URL      string // 정규화된 URL
	Short    bool   // 단축 링크라서 워커가 리다이렉트를 따라가야 한다
}

// Normalize 는 지원 호스트의 URL만 받아 추적 파라미터를 지운다.
func Normalize(raw string) (Result, error) {
	raw = ExtractURL(raw)
	if raw == "" {
		return Result{}, ErrUnsupported
	}
	u, err := url.Parse(raw)
	if err != nil || u.Host == "" {
		return Result{}, ErrUnsupported
	}
	host := strings.ToLower(u.Hostname())

	switch {
	case host == "link.coupang.com" || host == "naver.me":
		// 단축 링크는 목적지를 모르므로 그대로 둔다 (쿼리 제거).
		p := "coupang"
		if host == "naver.me" {
			p = "naver"
		}
		return Result{Platform: p, URL: "https://" + host + u.EscapedPath(), Short: true}, nil

	case host == "coupang.com" || strings.HasSuffix(host, ".coupang.com"):
		path := u.EscapedPath()
		if !strings.Contains(path, "/products/") {
			return Result{}, ErrUnsupported
		}
		q := url.Values{}
		for _, k := range []string{"itemId", "vendorItemId"} { // 옵션을 구분하는 파라미터만 유지
			if v := u.Query().Get(k); v != "" {
				q.Set(k, v)
			}
		}
		out := "https://www.coupang.com" + path
		if len(q) > 0 {
			out += "?" + q.Encode()
		}
		return Result{Platform: "coupang", URL: out}, nil

	case host == "naver.com" || strings.HasSuffix(host, ".naver.com"):
		// smartstore / brand / shopping(catalog·products)
		path := u.EscapedPath()
		if !strings.Contains(path, "/products/") && !strings.Contains(path, "/catalog/") {
			return Result{}, ErrUnsupported
		}
		h := host
		if h == "m.smartstore.naver.com" {
			h = "smartstore.naver.com"
		}
		return Result{Platform: "naver", URL: "https://" + h + path}, nil
	}
	return Result{}, ErrUnsupported
}

var (
	bracketTag = regexp.MustCompile(`\[[^\]]{0,20}\]`)
	spaces     = regexp.MustCompile(`\s+`)
)

// ExtractTitle 은 공유 문구에서 URL 과 "[쿠팡]" 같은 꼬리표를 걷어낸 상품명을 돌려준다.
// 페이지를 읽지 못해도 사용자가 상품명을 다시 쓰지 않게 하려는 것이다. 쓸 만한 글자가 없으면 "".
func ExtractTitle(text string) string {
	t := urlRe.ReplaceAllString(text, " ")
	t = bracketTag.ReplaceAllString(t, " ")
	t = strings.TrimSpace(spaces.ReplaceAllString(t, " "))
	if len([]rune(t)) < 4 {
		return ""
	}
	if r := []rune(t); len(r) > 120 {
		t = string(r[:120])
	}
	return t
}
